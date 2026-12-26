"""Security headers for every API response.

The web app sets its own headers in ``next.config.mjs``, but a host that routes
``/api/*`` straight to this service (see ``vercel.json``) never applies them.
"""

from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

SECURITY_HEADERS = (
    ("x-content-type-options", "nosniff"),
    ("x-frame-options", "DENY"),
    ("referrer-policy", "same-origin"),
    # Framing only: a stricter policy would break the interactive docs.
    ("content-security-policy", "frame-ancestors 'none'"),
    # Responses echo parts of the uploaded data; nothing should keep a copy.
    ("cache-control", "no-store"),
)


class SecurityHeadersMiddleware:
    """Pure ASGI, so it also covers the rejections sent by the request guard.

    A header the application already set is left as it is."""

    def __init__(self, app: Callable[..., Awaitable[None]]) -> None:
        self.app = app

    async def __call__(self, scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers += [
                    (name.encode(), value.encode())
                    for name, value in SECURITY_HEADERS
                    if name.encode() not in present
                ]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)
