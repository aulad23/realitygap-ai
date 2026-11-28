"""Request body size limits, enforced before the body is spooled by the framework.

* ``Content-Length`` above the limit is rejected immediately (413) without reading the body.
* Requests without ``Content-Length`` (chunked) are counted while streaming; as soon as the cap is
  exceeded the body is no longer consumed and a 413 is returned.

Limits are read from ``settings`` per request: PDF upload route gets
``max_upload_bytes * max_sources_per_investigation + upload_overhead_bytes``; every other route is
capped by ``max_request_bytes``.
"""

import json
import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings
from app.core.logging import request_id_ctx

_UPLOAD_PATH = re.compile(r"^/api/v1/investigations/[^/]+/files/?$")
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class _BodyTooLarge(Exception):
    pass


def request_limit_for(method: str, path: str) -> int:
    if method == "POST" and _UPLOAD_PATH.match(path):
        return (
            settings.max_upload_bytes * settings.max_sources_per_investigation
            + settings.upload_overhead_bytes
        )
    return settings.max_request_bytes


class RequestSizeLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in _BODY_METHODS:
            await self.app(scope, receive, send)
            return

        limit = request_limit_for(scope["method"], scope["path"])
        declared = _content_length(scope)
        if declared is not None and declared > limit:
            await self._reject(scope, receive, send, limit)
            return

        received = 0
        exceeded = False
        started = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if exceeded:
                return  # swallow whatever the app produced after the cap was hit
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLarge:
            pass
        except Exception:
            if not exceeded:
                raise
        if exceeded and not started:
            await self._reject(scope, receive, send, limit)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send, limit: int) -> None:
        body = json.dumps(
            {
                "error": {
                    "code": "too_large",
                    "message": f"Request body exceeds the limit of {limit} bytes",
                    "request_id": request_id_ctx.get(),
                }
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def _content_length(scope: Scope) -> int | None:
    for name, value in scope["headers"]:
        if name == b"content-length":
            try:
                parsed = int(value)
            except ValueError:
                return None
            return parsed if parsed >= 0 else None
    return None
