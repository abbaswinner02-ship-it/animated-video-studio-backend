"""Minimal ASGI authentication middleware for the private MCP endpoint."""
from __future__ import annotations

import hmac
import json
from typing import Any


class BearerTokenMiddleware:
    """Require one fixed bearer token on every HTTP route except GET /health.

    The token is supplied only by the server's secret environment. This is
    intended for a private ChatGPT custom MCP connection, not a public plugin
    submission or a multi-user identity system. Use OAuth for public access.
    """

    def __init__(self, app: Any, token: str, health_path: str = "/health") -> None:
        if not token or not token.strip():
            raise ValueError("A non-empty STUDIO_API_TOKEN is required")
        self.app = app
        self.token = token.encode("utf-8")
        self.health_path = health_path

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        if scope.get("path") == self.health_path and scope.get("method") == "GET":
            await self.app(scope, receive, send)
            return

        values = [
            value for key, value in scope.get("headers", [])
            if key.lower() == b"authorization"
        ]
        valid = False
        if len(values) == 1:
            try:
                scheme, separator, supplied = values[0].decode("latin-1").partition(" ")
                valid = (
                    scheme.lower() == "bearer"
                    and separator == " "
                    and bool(supplied)
                    and hmac.compare_digest(supplied.encode("utf-8"), self.token)
                )
            except (UnicodeError, ValueError):
                valid = False

        if not valid:
            body = json.dumps({"error": "unauthorized"}, separators=(",", ":")).encode()
            headers = [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"www-authenticate", b"Bearer"),
                (b"cache-control", b"no-store"),
            ]
            await send({"type": "http.response.start", "status": 401, "headers": headers})
            await send({"type": "http.response.body", "body": body})
            return

        await self.app(scope, receive, send)
