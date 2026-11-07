from __future__ import annotations

from starlette.responses import JSONResponse


class RequestLimitMiddleware:
    """Bound actual incoming bytes, including chunked bodies with no Content-Length.

    Bodies are small (JSON or a <=10 MiB image); buffering the bounded payload here
    prevents the multipart parser from spooling an arbitrarily large request to disk.
    """

    def __init__(self, app, max_upload_bytes: int):
        self.app = app
        self.max_upload_bytes = max_upload_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
            await self.app(scope, receive, send)
            return
        limit = self.max_upload_bytes + 1024 * 1024 if scope["path"] == "/api/uploads" else 16 * 1024
        parts = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body = message.get("body", b"")
            size += len(body)
            if size > limit:
                response = JSONResponse({"detail": "请求内容过大，请缩小文件或描述"}, status_code=413)
                await response(scope, receive, send)
                return
            parts.append(body)
            if not message.get("more_body", False):
                break
        buffered = b"".join(parts)
        delivered = False

        async def buffered_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        await self.app(scope, buffered_receive, send)
