import asyncio
import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI

from app.protection import (
    EVALUATIONS_PATH,
    EvaluationGuardMiddleware,
    ProtectionConfig,
    _client_key,
)


def make_scope(headers=None, client=("1.2.3.4", 1234), method="POST") -> dict:
    scope = {
        "type": "http",
        "method": method,
        "path": EVALUATIONS_PATH,
        "headers": headers or [],
    }
    if client is not ...:
        scope["client"] = client
    return scope


class Harness:
    """Drives the middleware directly with a scripted receive channel."""

    def __init__(self, receive_script=None, config=None, app_behavior=None) -> None:
        self.sent: list[dict] = []
        self.app_calls = 0
        self.app_bodies: list[bytes] = []
        self._script = list(receive_script or [{"type": "http.request", "body": b"{}", "more_body": False}])
        self._app_behavior = app_behavior

        async def inner(scope, receive, send):
            self.app_calls += 1
            message = await receive()
            self.app_bodies.append(message["body"])
            if self._app_behavior:
                await self._app_behavior()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        self.middleware = EvaluationGuardMiddleware(inner, config or ProtectionConfig())

    async def receive(self):
        if self._script:
            item = self._script.pop(0)
            if callable(item):
                return await item()
            return item
        await asyncio.sleep(3600)

    async def send(self, message):
        self.sent.append(message)

    def call(self, scope):
        return self.middleware(scope, self.receive, self.send)

    @property
    def status(self):
        return self.sent[0]["status"] if self.sent else None


def leftover_tasks() -> set:
    return {t for t in asyncio.all_tasks() if t is not asyncio.current_task()}


# ---------- 1. cancellation ----------

def test_cancel_during_body_read_releases_slot() -> None:
    async def scenario():
        async def never():
            await asyncio.sleep(3600)

        h = Harness(receive_script=[never])
        task = asyncio.create_task(h.call(make_scope()))
        await asyncio.sleep(0.05)
        assert h.middleware.concurrency.active == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert h.middleware.concurrency.active == 0
        assert h.app_calls == 0
        assert h.sent == []
        await asyncio.sleep(0)
        assert not leftover_tasks()

    asyncio.run(scenario())


def test_cancel_during_downstream_app_releases_slot() -> None:
    async def scenario():
        async def slow_app():
            await asyncio.sleep(3600)

        h = Harness(app_behavior=slow_app)
        task = asyncio.create_task(h.call(make_scope()))
        await asyncio.sleep(0.05)
        assert h.app_calls == 1 and h.middleware.concurrency.active == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert h.middleware.concurrency.active == 0
        await asyncio.sleep(0)
        assert not leftover_tasks()

    asyncio.run(scenario())


def test_downstream_exception_releases_slot() -> None:
    async def scenario():
        async def boom():
            raise RuntimeError("boom")

        h = Harness(app_behavior=boom)
        with pytest.raises(RuntimeError):
            await h.call(make_scope())
        assert h.middleware.concurrency.active == 0

    asyncio.run(scenario())


def test_cancel_with_real_sync_endpoint_releases_slot_and_leaves_no_tasks() -> None:
    """Through the full FastAPI stack with a sync (threadpool) endpoint.

    Known limitation, pinned here on purpose: cancellation is not shielded, so
    the slot is released as soon as the request task is cancelled even though
    the uninterruptible worker thread may still be finishing. Cancellation only
    comes from server shutdown/timeouts (uvicorn does not cancel on client
    disconnect), so the cap can be briefly exceeded only in those cases.
    """
    release = threading.Event()
    running = threading.Event()
    app = FastAPI()
    config = ProtectionConfig(max_concurrent=1, rate_limit_requests=1000)
    app.add_middleware(EvaluationGuardMiddleware, config=config)

    @app.post(EVALUATIONS_PATH)
    def slow() -> dict:
        running.set()
        release.wait(timeout=10)
        return {"ok": True}

    async def scenario():
        async def send(message):
            pass

        async def receive():
            return {"type": "http.request", "body": b"{}", "more_body": False}

        scope = {**make_scope(), "app": app, "query_string": b"", "http_version": "1.1",
                 "scheme": "http", "server": ("t", 80), "root_path": "",
                 "headers": [(b"content-type", b"application/json")]}
        task = asyncio.create_task(app(scope, receive, send))
        await asyncio.get_running_loop().run_in_executor(None, running.wait, 5)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        layer = app.middleware_stack
        while not isinstance(layer, EvaluationGuardMiddleware):
            layer = layer.app
        active = layer.concurrency.active
        release.set()
        await asyncio.sleep(0.1)
        return active, layer.concurrency.active

    try:
        during, after = asyncio.run(scenario())
    finally:
        release.set()
    assert during == 0 and after == 0  # never leaked, never negative


# ---------- 2. disconnects ----------

def test_disconnect_during_body_read_cleans_up() -> None:
    async def scenario():
        h = Harness(receive_script=[
            {"type": "http.request", "body": b"abc", "more_body": True},
            {"type": "http.disconnect"},
        ])
        await h.call(make_scope())
        assert h.app_calls == 0
        assert h.sent == []  # nobody to respond to
        assert h.middleware.concurrency.active == 0
        await asyncio.sleep(0)
        assert not leftover_tasks()

    asyncio.run(scenario())


def test_disconnect_before_any_data() -> None:
    async def scenario():
        h = Harness(receive_script=[{"type": "http.disconnect"}])
        await h.call(make_scope())
        assert h.app_calls == 0 and h.middleware.concurrency.active == 0

    asyncio.run(scenario())


def test_chunked_body_is_reassembled_and_replayed() -> None:
    async def scenario():
        h = Harness(receive_script=[
            {"type": "http.request", "body": b"ab", "more_body": True},
            {"type": "http.request", "body": b"cd", "more_body": False},
        ])
        await h.call(make_scope())
        assert h.app_bodies == [b"abcd"]
        assert h.status == 200 and h.middleware.concurrency.active == 0

    asyncio.run(scenario())


# ---------- 3. client identity ----------

@pytest.mark.parametrize("client", [
    ..., None, (), [], ("",), (None, 1), (123, 1), ("not-an-ip", 1),
    ("a" * 100, 1), ("unix-socket-path", None), "1.2.3.4", ("1.2.3.4.5", 1),
])
def test_unidentified_clients_do_not_share_a_rate_limit_bucket(client) -> None:
    assert _client_key(make_scope(client=client)) is None

    async def scenario():
        h = Harness(config=ProtectionConfig(rate_limit_requests=1))
        for _ in range(3):
            h._script = [{"type": "http.request", "body": b"{}", "more_body": False}]
            await h.call(make_scope(client=client))
        # None throttled by a shared "unknown" bucket; global cap still applies.
        assert h.app_calls == 3
        assert 429 not in [m.get("status") for m in h.sent]

        # An identified client is still limited independently.
        h2 = Harness(config=ProtectionConfig(rate_limit_requests=1))
        statuses = []
        for _ in range(2):
            h2.sent.clear()
            h2._script = [{"type": "http.request", "body": b"{}", "more_body": False}]
            await h2.call(make_scope(client=("9.9.9.9", 1)))
            statuses.append(h2.status)
        assert statuses == [200, 429]

    asyncio.run(scenario())


def test_client_key_normalizes_addresses() -> None:
    assert _client_key(make_scope(client=("::ffff:1.2.3.4", 1))) == "1.2.3.4"
    assert _client_key(make_scope(client=("2001:0db8:0000:0000:0000:0000:0000:0001", 1))) == "2001:db8::1"
    assert _client_key(make_scope(client=["10.0.0.1", 99])) == "10.0.0.1"


def test_unidentified_warning_logged_once(caplog) -> None:
    async def scenario():
        h = Harness()
        for _ in range(3):
            h._script = [{"type": "http.request", "body": b"{}", "more_body": False}]
            await h.call(make_scope(client=None))

    with caplog.at_level("WARNING", logger="app.protection"):
        asyncio.run(scenario())
    assert len([r for r in caplog.records if "usable client address" in r.message]) == 1


# ---------- 4. Content-Length handling ----------

@pytest.mark.parametrize("value", [
    b"abc", b"-1", b"+5", b"1_0", b"", b"1 2", b"0x10", b"1.5", b"\xd9\xa1",  # arabic-indic digit
])
def test_malformed_content_length_rejected_with_400(value) -> None:
    async def scenario():
        h = Harness()
        await h.call(make_scope(headers=[(b"content-length", value)]))
        assert h.status == 400
        assert h.app_calls == 0
        assert h.middleware.concurrency.active == 0

    asyncio.run(scenario())


def test_conflicting_duplicate_content_length_rejected() -> None:
    async def scenario():
        h = Harness()
        await h.call(make_scope(headers=[(b"content-length", b"2"), (b"content-length", b"9999999999")]))
        assert h.status == 400 and h.app_calls == 0

    asyncio.run(scenario())


def test_identical_duplicate_content_length_accepted() -> None:
    async def scenario():
        h = Harness()
        await h.call(make_scope(headers=[(b"content-length", b"2"), (b"content-length", b"2")]))
        assert h.status == 200 and h.app_calls == 1

    asyncio.run(scenario())


def test_content_length_with_transfer_encoding_rejected() -> None:
    async def scenario():
        h = Harness()
        await h.call(make_scope(headers=[(b"content-length", b"2"), (b"transfer-encoding", b"chunked")]))
        assert h.status == 400 and h.app_calls == 0

    asyncio.run(scenario())


def test_huge_content_length_is_413_not_a_crash() -> None:
    async def scenario():
        h = Harness()
        await h.call(make_scope(headers=[(b"content-length", b"9" * 5000)]))
        assert h.status == 413 and h.app_calls == 0

    asyncio.run(scenario())


def test_content_length_at_limit_accepted_and_over_limit_rejected() -> None:
    async def scenario():
        config = ProtectionConfig(max_body_bytes=2048)
        ok = Harness(config=config)
        await ok.call(make_scope(headers=[(b"content-length", b"2048")]))
        assert ok.status == 200
        over = Harness(config=config)
        await over.call(make_scope(headers=[(b"content-length", b"2049")]))
        assert over.status == 413

    asyncio.run(scenario())


def test_understated_content_length_cannot_bypass_streaming_cap() -> None:
    async def scenario():
        config = ProtectionConfig(max_body_bytes=1024)
        h = Harness(config=config, receive_script=[
            {"type": "http.request", "body": b"x" * 800, "more_body": True},
            {"type": "http.request", "body": b"x" * 800, "more_body": False},
        ])
        await h.call(make_scope(headers=[(b"content-length", b"10")]))
        assert h.status == 413 and h.app_calls == 0
        assert h.middleware.concurrency.active == 0

    asyncio.run(scenario())


# ---------- 5. cleanup after rejection ----------

def test_rejections_send_one_complete_response_and_leave_no_tasks() -> None:
    async def scenario():
        cases = [
            ProtectionConfig(rate_limit_requests=1),   # second call -> 429
            ProtectionConfig(max_body_bytes=1024),     # content-length -> 413
            ProtectionConfig(max_concurrent=1),        # pre-filled -> 503
        ]
        # 429
        h = Harness(config=cases[0])
        await h.call(make_scope())
        h.sent.clear()
        await h.call(make_scope())
        # 413
        h2 = Harness(config=cases[1])
        await h2.call(make_scope(headers=[(b"content-length", b"5000")]))
        # 503
        h3 = Harness(config=cases[2])
        assert h3.middleware.concurrency.try_acquire()
        await h3.call(make_scope())
        for harness, status in ((h, 429), (h2, 413), (h3, 503)):
            kinds = [m["type"] for m in harness.sent]
            assert kinds == ["http.response.start", "http.response.body"]
            assert harness.status == status
            headers = dict(harness.sent[0]["headers"])
            assert headers[b"connection"] == b"close"
            assert int(headers[b"content-length"]) == len(harness.sent[1]["body"])
            # Only the first (allowed) call in the 429 scenario reached the app.
            assert harness.app_calls == (1 if harness is h else 0)
        await asyncio.sleep(0)
        assert not leftover_tasks()

    asyncio.run(scenario())


def test_non_evaluation_requests_pass_through_untouched() -> None:
    async def scenario():
        h = Harness(config=ProtectionConfig(rate_limit_requests=1, max_concurrent=1))
        scope = make_scope(method="GET")
        scope["path"] = "/health"
        for _ in range(3):
            h._script = [{"type": "http.request", "body": b"", "more_body": False}]
            await h.call(scope)
        assert h.app_calls == 3

    asyncio.run(scenario())


# ---------- real server: rejected-before-read behaviour over a socket ----------

def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _recv_all(sock: socket.socket) -> bytes:
    sock.settimeout(5)
    data = b""
    try:
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    except (socket.timeout, ConnectionResetError):
        pass
    return data


def test_real_server_rejects_unread_oversized_body_and_stays_healthy() -> None:
    app = FastAPI()
    app.add_middleware(EvaluationGuardMiddleware, config=ProtectionConfig(max_body_bytes=1024))

    @app.post(EVALUATIONS_PATH)
    async def evaluate() -> dict:
        return {"ok": True}

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started

        # Declares a huge body, sends only a little, never finishes it.
        with socket.create_connection(("127.0.0.1", port)) as sock:
            sock.sendall(
                b"POST /api/v1/evaluations HTTP/1.1\r\nHost: t\r\n"
                b"Content-Type: application/json\r\nContent-Length: 99999999\r\n\r\n"
                + b"x" * 100
            )
            response = _recv_all(sock)
        assert response.startswith(b"HTTP/1.1 413")
        assert b"REQUEST_TOO_LARGE" in response

        # Duplicate conflicting Content-Length never reaches the app.
        with socket.create_connection(("127.0.0.1", port)) as sock:
            sock.sendall(
                b"POST /api/v1/evaluations HTTP/1.1\r\nHost: t\r\n"
                b"Content-Length: 2\r\nContent-Length: 3\r\n\r\n{}"
            )
            response = _recv_all(sock)
        assert response.startswith(b"HTTP/1.1 400")

        # Server is unaffected afterwards.
        with socket.create_connection(("127.0.0.1", port)) as sock:
            sock.sendall(b"GET /health HTTP/1.1\r\nHost: t\r\nConnection: close\r\n\r\n")
            response = _recv_all(sock)
        assert response.startswith(b"HTTP/1.1 200")
    finally:
        server.should_exit = True
        thread.join(timeout=5)
