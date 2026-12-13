from __future__ import annotations

from starlette.responses import JSONResponse

JOB_REQUEST_MAX_BYTES = 128 * 1024


class RequestLimitMiddleware:
    """Bound actual incoming bytes, including chunked bodies with no Content-Length.

    Bodies have fixed limits; buffering the bounded payload here
    prevents the multipart parser from spooling an arbitrarily large request to disk.
    """

    def __init__(self, app, max_upload_bytes: int, max_video_upload_bytes: int = 50 * 1024 * 1024):
        self.app = app
        self.max_upload_bytes = max_upload_bytes
        self.max_video_upload_bytes = max_video_upload_bytes
        self.video_inflight = False

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
            await self.app(scope, receive, send)
            return
        is_video = scope["path"] == "/api/uploads/video"
        if is_video and self.video_inflight:
            response = JSONResponse({"detail": "正在处理另一个参考视频，请稍后再上传"}, status_code=429)
            await response(scope, receive, send)
            return
        if is_video:
            self.video_inflight = True
        try:
            await self.limited_request(scope, receive, send)
        finally:
            if is_video:
                self.video_inflight = False

    async def limited_request(self, scope, receive, send):
        limit = request_limit(scope["path"], self.max_upload_bytes, self.max_video_upload_bytes)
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


def request_limit(path: str, image_bytes: int, video_bytes: int) -> int:
    if path == "/api/jobs":
        return JOB_REQUEST_MAX_BYTES
    if path == "/api/uploads":
        return image_bytes + 1024 * 1024
    if path == "/api/uploads/video":
        return video_bytes + 1024 * 1024
    return 16 * 1024
