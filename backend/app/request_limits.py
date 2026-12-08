"""Reject oversized API bodies before JSON parsing, including streamed requests."""
from starlette.datastructures import Headers
from starlette.responses import JSONResponse


class LimitApiBody:
    def __init__(self, app, max_bytes=8 * 1024 * 1024):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or not scope["path"].startswith("/api/")
                or scope["method"] not in {"POST", "PATCH", "PUT"}):
            await self.app(scope, receive, send)
            return
        content_length = Headers(scope=scope).get("content-length", "")
        if (content_length.isascii() and content_length.isdecimal()
                and (len(content_length) > 20 or int(content_length) > self.max_bytes)):
            await self.reject(scope, receive, send)
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > self.max_bytes:
                await self.reject(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)

    @staticmethod
    async def reject(scope, receive, send):
        response = JSONResponse({"error": {"code": "request_too_large", "message": "Request body is too large"}},
                                status_code=413, headers={"Cache-Control": "no-store"})
        await response(scope, receive, send)
