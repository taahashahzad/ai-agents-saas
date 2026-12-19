"""Reject obviously oversized uploads from the Content-Length header, before the body is parsed
(FastAPI parses multipart bodies before running dependencies). The exact size is enforced again
while reading the file. Chunked uploads without Content-Length are only caught by that second
check, so also set a body-size limit on your reverse proxy / load balancer in production."""
import re
from threading import BoundedSemaphore

from anyio import fail_after
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

_UPLOAD_PATH = re.compile(r"^/api/v1/businesses/[^/]+/documents/?$")
_MULTIPART_OVERHEAD = 1024 * 1024  # headers/boundaries around the file


class UploadSizeLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, max_bytes: int):
        super().__init__(app)
        self._limit = max_bytes + _MULTIPART_OVERHEAD
        self._max_mb = max_bytes / (1024 * 1024)

    async def dispatch(self, request, call_next):
        if request.method == "POST" and _UPLOAD_PATH.match(request.url.path):
            length = request.headers.get("content-length")
            if length and length.isdigit() and int(length) > self._limit:
                return JSONResponse(status_code=413, content={"error": {
                    "code": "file_too_large",
                    "message": f"The file exceeds the maximum size of {self._max_mb:g} MB."}})
        return await call_next(request)


class VoiceUploadLimitMiddleware:
    """Bound the complete multipart body before parsing, including chunked uploads."""

    def __init__(self, app, max_bytes, enabled):
        self.app = app
        self.limit = max_bytes + 16 * 1024
        self.enabled = enabled
        self.slots = BoundedSemaphore(8)

    async def __call__(self, scope, receive, send):
        if (scope["type"], scope.get("method"), scope.get("path", "").rstrip("/")) != (
            "http", "POST", "/api/v1/public/widget/voice/transcribe",
        ):
            await self.app(scope, receive, send)
            return
        if not self.enabled:
            await JSONResponse({"error": {"code": "widget_voice_disabled", "message": "Voice recording is disabled."}},
                               status_code=403)(scope, receive, send)
            return
        if not self.slots.acquire(blocking=False):
            await JSONResponse({"error": {"code": "rate_limited", "message": "Voice uploads are busy. Try again shortly."}},
                               status_code=429)(scope, receive, send)
            return
        try:
            await self._receive_recording(scope, receive, send)
        finally:
            self.slots.release()

    async def _receive_recording(self, scope, receive, send):
        chunks = bytearray()
        try:
            with fail_after(20):
                while True:
                    event = await receive()
                    if event["type"] == "http.disconnect":
                        return
                    body = event.get("body", b"")
                    if len(chunks) + len(body) > self.limit:
                        await JSONResponse({"error": {"code": "file_too_large",
                                                     "message": "This recording exceeds the upload size limit."}},
                                           status_code=413)(scope, receive, send)
                        return
                    chunks.extend(body)
                    if not event.get("more_body"):
                        break
        except TimeoutError:
            await JSONResponse({"error": {"code": "upload_timeout", "message": "The recording upload timed out."}},
                               status_code=408)(scope, receive, send)
            return

        async def bounded_receive():
            nonlocal chunks
            if chunks is None:
                return await receive()
            body, chunks = bytes(chunks), None
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, bounded_receive, send)
