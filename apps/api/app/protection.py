"""API abuse and resource protection for the evaluation endpoint.

Implemented as a pure ASGI middleware so that every check runs before FastAPI
or Pydantic see the request body:

1. per-client rate limiting (cheap, checked first),
2. declared Content-Length check,
3. global concurrency slot (so at most N request bodies are ever buffered),
4. streaming body read with a hard byte cap and a total read deadline.

State is per process. With several uvicorn workers the effective limits are
multiplied by the worker count.
"""

import asyncio
import ipaddress
import json
import logging
import os
import time
from collections import deque
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass
from typing import Any

from app.dataset_loader import MAX_CSV_BYTES

logger = logging.getLogger(__name__)

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]

EVALUATIONS_PATH = "/api/v1/evaluations"
EXECUTE_PATH = "/api/v1/analysis/execute"
PLAN_PATH = "/api/v1/analysis/plan"
PROFILE_PATH = "/api/v1/data/profile"

# Total CSV payload is capped at 20 MiB by the engine. JSON escaping (\n, ")
# can inflate it, and the query adds up to 100k characters, so allow headroom.
DEFAULT_MAX_BODY_BYTES = 32 * 1024 * 1024
DEFAULT_MAX_CONCURRENT = 3
DEFAULT_RATE_LIMIT_REQUESTS = 20
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0
DEFAULT_BODY_READ_TIMEOUT_SECONDS = 15.0
MAX_TRACKED_CLIENTS = 10_000

# Characters never outnumber bytes, so the byte limit is a safe upper bound
# for a character-based Pydantic max_length. The exact byte check stays in
# dataset_loader.
MAX_CSV_CHARS = MAX_CSV_BYTES


def _env_number(name: str, default: float, minimum: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


@dataclass(frozen=True)
class ProtectionConfig:
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    max_concurrent: int = DEFAULT_MAX_CONCURRENT
    rate_limit_requests: int = DEFAULT_RATE_LIMIT_REQUESTS
    rate_limit_window_seconds: float = DEFAULT_RATE_LIMIT_WINDOW_SECONDS
    body_read_timeout_seconds: float = DEFAULT_BODY_READ_TIMEOUT_SECONDS

    @classmethod
    def from_env(cls) -> "ProtectionConfig":
        return cls(
            max_body_bytes=int(
                _env_number("TWOANSWERS_MAX_BODY_BYTES", DEFAULT_MAX_BODY_BYTES, 1024)
            ),
            max_concurrent=int(
                _env_number("TWOANSWERS_MAX_CONCURRENT_EVALUATIONS", DEFAULT_MAX_CONCURRENT, 1)
            ),
            rate_limit_requests=int(
                _env_number("TWOANSWERS_RATE_LIMIT_REQUESTS", DEFAULT_RATE_LIMIT_REQUESTS, 1)
            ),
            rate_limit_window_seconds=_env_number(
                "TWOANSWERS_RATE_LIMIT_WINDOW_SECONDS", DEFAULT_RATE_LIMIT_WINDOW_SECONDS, 1
            ),
            body_read_timeout_seconds=_env_number(
                "TWOANSWERS_BODY_READ_TIMEOUT_SECONDS", DEFAULT_BODY_READ_TIMEOUT_SECONDS, 1
            ),
        )


    @classmethod
    def from_env_profile(cls) -> "ProtectionConfig":
        """The data-profile route runs on every upload change, so it has its own
        counters: it must never use up the rate limit that verification needs."""
        base = cls.from_env()
        return cls(
            max_body_bytes=base.max_body_bytes,
            max_concurrent=int(_env_number("TWOANSWERS_PROFILE_MAX_CONCURRENT", 2, 1)),
            rate_limit_requests=int(_env_number("TWOANSWERS_PROFILE_RATE_LIMIT_REQUESTS", 30, 1)),
            rate_limit_window_seconds=base.rate_limit_window_seconds,
            body_read_timeout_seconds=base.body_read_timeout_seconds,
        )

    @classmethod
    def from_env_ai(cls) -> "ProtectionConfig":
        """Limits for the LLM-backed planning route: tighter than evaluation
        because every call spends the provider's (free) quota. Public demos
        should lower these further; see docs/llm-providers.md."""
        base = cls.from_env()
        return cls(
            max_body_bytes=base.max_body_bytes,
            max_concurrent=int(_env_number("TWOANSWERS_AI_MAX_CONCURRENT", 1, 1)),
            rate_limit_requests=int(_env_number("TWOANSWERS_AI_RATE_LIMIT_REQUESTS", 20, 1)),
            rate_limit_window_seconds=_env_number("TWOANSWERS_AI_RATE_LIMIT_WINDOW_SECONDS", 3600, 1),
            body_read_timeout_seconds=base.body_read_timeout_seconds,
        )


class SlidingWindowRateLimiter:
    """In-memory sliding-window limiter keyed by client address."""

    def __init__(
        self,
        max_requests: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        max_clients: int = MAX_TRACKED_CLIENTS,
    ) -> None:
        self._max_requests = max_requests
        self._window = window_seconds
        self._clock = clock
        self._max_clients = max_clients
        self._hits: dict[str, deque[float]] = {}

    def check(self, client: str) -> float | None:
        """Record a request. Returns None if allowed, else seconds to wait."""
        now = self._clock()
        cutoff = now - self._window
        hits = self._hits.get(client)
        if hits is None:
            if len(self._hits) >= self._max_clients:
                self._prune(cutoff)
            hits = self._hits.setdefault(client, deque())
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= self._max_requests:
            return max(hits[0] + self._window - now, 0.0)
        hits.append(now)
        return None

    def _prune(self, cutoff: float) -> None:
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]:
            del self._hits[key]
        if len(self._hits) >= self._max_clients:
            # Still full of active clients: drop the oldest-inserted entry
            # so memory stays bounded.
            self._hits.pop(next(iter(self._hits)))


class ConcurrencyLimiter:
    """Non-blocking slot counter. Safe without locks on a single event loop."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._active = 0

    def try_acquire(self) -> bool:
        if self._active >= self._limit:
            return False
        self._active += 1
        return True

    def release(self) -> None:
        self._active = max(self._active - 1, 0)

    @property
    def active(self) -> int:
        return self._active


def _error_body(code: str, message: str, title: str) -> bytes:
    return json.dumps(
        {
            "status": "ERROR",
            "title": title,
            "summary": message,
            "detail": "The request was not evaluated.",
            "assertions": [],
            "counterexamples": {
                "columns": [],
                "rows": [],
                "truncated": False,
                "total_affected": 0,
            },
            "error": {"code": code, "message": message, "field": None},
        }
    ).encode()


async def _reject(
    send: Send,
    status: int,
    code: str,
    message: str,
    title: str,
    retry_after: float | None = None,
) -> None:
    body = _error_body(code, message, title)
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
        (b"connection", b"close"),
    ]
    if retry_after is not None:
        headers.append((b"retry-after", str(max(int(retry_after) + 1, 1)).encode()))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def _client_key(scope: Scope) -> str | None:
    """Return a normalized client IP, or None when there is no usable identity.

    scope["client"] is (host, port) from the socket, or from X-Forwarded-For
    when uvicorn runs with --proxy-headers. It can be None (unix sockets) or
    contain a non-IP string. Unidentified requests must not share one bucket,
    or one anonymous caller could throttle every other one.
    """
    client = scope.get("client")
    if not isinstance(client, (tuple, list)) or not client:
        return None
    host = client[0]
    if not isinstance(host, str) or not host or len(host) > 45:
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return str(address)


_INVALID = object()


def _declared_length(scope: Scope) -> Any:
    """Parse Content-Length strictly.

    Returns None if absent, an int if valid, or _INVALID for a malformed value,
    conflicting duplicates, or Content-Length combined with Transfer-Encoding
    (a request-smuggling signal).
    """
    values: set[bytes] = set()
    has_transfer_encoding = False
    for name, value in scope.get("headers", []):
        if name == b"content-length":
            values.add(value.strip())
        elif name == b"transfer-encoding":
            has_transfer_encoding = True
    if not values:
        return None
    if has_transfer_encoding or len(values) > 1:
        return _INVALID
    (value,) = values
    # bytes.isdigit() is ASCII-only and rejects signs, spaces and underscores,
    # which int() would otherwise accept.
    if not value or not value.isdigit():
        return _INVALID
    return int(value) if len(value) <= 18 else 1 << 62


class _BodyTooLarge(Exception):
    pass


class _BodyTimeout(Exception):
    pass


async def _read_body(receive: Receive, max_bytes: int, timeout: float) -> bytes | None:
    """Read the whole body, aborting as soon as max_bytes is exceeded.

    Returns None if the client disconnected.
    """
    deadline = time.monotonic() + timeout
    chunks: list[bytes] = []
    size = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _BodyTimeout()
        try:
            message = await asyncio.wait_for(receive(), timeout=remaining)
        except asyncio.TimeoutError as exc:
            raise _BodyTimeout() from exc
        if message["type"] == "http.disconnect":
            return None
        chunk = message.get("body", b"")
        size += len(chunk)
        if size > max_bytes:
            raise _BodyTooLarge()
        chunks.append(chunk)
        if not message.get("more_body", False):
            return b"".join(chunks)


class EvaluationGuardMiddleware:
    def __init__(
        self,
        app: Callable[..., Awaitable[None]],
        config: ProtectionConfig,
        paths: tuple[str, ...] = (EVALUATIONS_PATH,),
    ) -> None:
        self.app = app
        self.config = config
        # Routes sharing this instance share its rate-limit and concurrency state.
        self.paths = paths
        self.rate_limiter = SlidingWindowRateLimiter(
            config.rate_limit_requests, config.rate_limit_window_seconds
        )
        self.concurrency = ConcurrencyLimiter(config.max_concurrent)
        self._warned_unidentified = False

    def _warn_unidentified(self) -> None:
        if not self._warned_unidentified:
            self._warned_unidentified = True
            logger.warning(
                "Request without a usable client address; per-IP rate limiting "
                "is skipped for such requests. Check proxy header configuration."
            )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"].rstrip("/") not in self.paths
        ):
            await self.app(scope, receive, send)
            return

        # scope["client"] reflects X-Forwarded-For only when uvicorn runs with
        # --proxy-headers and a correct --forwarded-allow-ips.
        client = _client_key(scope)
        if client is None:
            # No attributable identity: skip per-IP limiting rather than pool
            # all such callers into one shared bucket. The global concurrency
            # cap and body limits still apply.
            self._warn_unidentified()
        else:
            retry_after = self.rate_limiter.check(client)
            if retry_after is not None:
                await _reject(
                    send, 429, "RATE_LIMITED",
                    "Too many evaluation requests. Try again shortly.",
                    "Rate limit exceeded", retry_after,
                )
                return

        max_bytes = self.config.max_body_bytes
        declared = _declared_length(scope)
        if declared is _INVALID:
            await _reject(
                send, 400, "INVALID_REQUEST",
                "The request has an invalid Content-Length header.",
                "Invalid request",
            )
            return
        if declared is not None and declared > max_bytes:
            await _reject(
                send, 413, "REQUEST_TOO_LARGE",
                "The request body exceeds the maximum allowed size.",
                "Request too large",
            )
            return

        if not self.concurrency.try_acquire():
            await _reject(
                send, 503, "SERVER_BUSY",
                "The service is at evaluation capacity. Try again shortly.",
                "Service busy", 1,
            )
            return

        try:
            try:
                body = await _read_body(
                    receive, max_bytes, self.config.body_read_timeout_seconds
                )
            except _BodyTooLarge:
                await _reject(
                    send, 413, "REQUEST_TOO_LARGE",
                    "The request body exceeds the maximum allowed size.",
                    "Request too large",
                )
                return
            except _BodyTimeout:
                await _reject(
                    send, 408, "REQUEST_TIMEOUT",
                    "The request body was not received in time.",
                    "Request timeout",
                )
                return
            if body is None:
                return

            delivered = False

            async def replay() -> Message:
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await receive()

            await self.app(scope, replay, send)
        finally:
            self.concurrency.release()
