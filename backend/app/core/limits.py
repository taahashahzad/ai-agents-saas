"""Bound multipart requests before parsing, including chunked uploads."""
import re
from threading import BoundedSemaphore

from anyio import fail_after
from starlette.responses import JSONResponse

_UPLOAD_PATH = re.compile(r"^/api/v1/businesses/[^/]+/documents/?$")
_MULTIPART_OVERHEAD = 1024 * 1024  # headers/boundaries around the file


class _BoundedUpload:
    """Pass one bounded body to the multipart parser, leaving disconnect events intact."""

    async def _receive_bounded(self, scope, receive, send):
        chunks = bytearray()
        try:
            with fail_after(self.timeout):
                while True:
                    event = await receive()
                    if event["type"] == "http.disconnect":
                        return
                    body = event.get("body", b"")
                    if len(chunks) + len(body) > self.limit:
                        await JSONResponse({"error": {"code": "file_too_large",
                                                     "message": "File exceeds the upload size limit."}},
                                           status_code=413)(scope, receive, send)
                        return
                    chunks.extend(body)
                    if not event.get("more_body"):
                        break
        except TimeoutError:
            await JSONResponse({"error": {"code": "upload_timeout", "message": "The upload timed out."}},
                               status_code=408)(scope, receive, send)
            return

        async def bounded_receive():
            nonlocal chunks
            if chunks is None:
                return await receive()
            body, chunks = bytes(chunks), None
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, bounded_receive, send)


class VoiceUploadLimitMiddleware(_BoundedUpload):
    """Bound the complete multipart body before parsing, including chunked uploads."""

    timeout = 20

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
            await self._receive_bounded(scope, receive, send)
        finally:
            self.slots.release()


class UploadSizeLimitMiddleware(_BoundedUpload):
    """Limit document uploads before FastAPI spools multipart data to disk."""

    timeout = 90

    def __init__(self, app, max_bytes):
        self.app = app
        self.limit = max_bytes + _MULTIPART_OVERHEAD
        self.slots = BoundedSemaphore(4)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or not _UPLOAD_PATH.fullmatch(scope["path"]):
            await self.app(scope, receive, send)
            return
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and (len(length) > 16 or int(length) > self.limit):
            await JSONResponse({"error": {"code": "file_too_large", "message": "File exceeds the upload size limit."}},
                               status_code=413)(scope, receive, send)
            return
        if not self.slots.acquire(blocking=False):
            await JSONResponse({"error": {"code": "rate_limited", "message": "Uploads are busy. Try again shortly."}},
                               status_code=429)(scope, receive, send)
            return
        try:
            await self._receive_bounded(scope, receive, send)
        finally:
            self.slots.release()
