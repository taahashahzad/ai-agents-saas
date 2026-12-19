"""ASGI request tracing for the existing AI, widget, and indexing paths."""
import asyncio
import re
from time import perf_counter

from app.dependencies.db import get_db

from . import context, store

_root = r"/api/v1/"
_business = _root + r"businesses/[^/]+/"
_tracked = [
    ("POST", re.compile(_root + r"public/widget/chat/stream"), "widget_stream"),
    ("POST", re.compile(_root + r"public/widget/chat"), "widget_chat"),
    ("POST", re.compile(_root + r"public/widget/voice/transcribe"), "widget_voice_transcribe"),
    ("POST", re.compile(_root + r"public/widget/[^/]+/sessions"), "widget_session"),
    ("POST", re.compile(_root + r"public/whatsapp/webhook/[^/]+"), "whatsapp_webhook"),
    ("POST", re.compile(_business + r"agents/[^/]+/chat"), "agent_chat"),
    ("POST", re.compile(_business + r"rag/query"), "rag_query"),
    ("POST", re.compile(_business + r"documents(?:/[^/]+/(?:index|reindex|retry))?"), "document_index"),
    ("POST", re.compile(_business + r"knowledge(?:/[^/]+/index)?"), "knowledge_index"),
    ("PATCH", re.compile(_business + r"knowledge/[^/]+"), "knowledge_index"),
]


class TelemetryMiddleware:
    def __init__(self, app, settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not self.settings.telemetry_enabled:
            await self.app(scope, receive, send)
            return
        channel = next((channel for method, path, channel in _tracked
                        if method == scope["method"] and path.fullmatch(scope["path"].rstrip("/"))), None)
        path = scope["path"].rstrip("/")
        error_only = channel is None and path.startswith("/api/v1/") and not path.startswith("/api/v1/admin/")
        if channel is None and not error_only:
            await self.app(scope, receive, send)
            return

        trace = context.Trace(channel or "platform_api")
        token = context.current.set(trace)
        status = 0
        delivered = False
        response_started = None
        send_ms = 0.0

        async def observed_send(message):
            nonlocal status, delivered, response_started, send_ms
            start = perf_counter()
            if message["type"] == "http.response.start":
                response_started = start
                status = message["status"]
                trace.http_status = status
                if not error_only or status in (401, 403, 429) or status >= 500:
                    message = {**message, "headers": [*message.get("headers", ()), (b"x-request-id", trace.id.encode())]}
            await send(message)
            send_ms += context.millis(start)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                delivered = True

        try:
            await self.app(scope, receive, observed_send)
        except asyncio.CancelledError:
            trace.report_error("interrupted", "request", terminal=True)
            raise
        except Exception as exc:
            if trace.http_status is None:
                trace.http_status = 500
            trace.report_error(context.category(exc), "request", terminal=True)
            raise
        finally:
            try:
                if status >= 400 and not trace.failed:
                    fallback = {401: "authentication", 403: "authorization", 429: "rate_limit"}.get(
                        status, "request_rejected" if status < 500 else "execution_failed")
                    trace.report_error(fallback, "request", terminal=True)
                if not delivered and not trace.failed:
                    trace.report_error("interrupted", "response_delivery", terminal=True)
                trace.add_stage("response_delivery", response_started or perf_counter(),
                                error=None if delivered else "interrupted", duration=round(send_ms, 2))
                if not error_only or status == 0 or status in (401, 403, 429) or status >= 500:
                    db_factory = scope["app"].dependency_overrides.get(get_db, get_db)
                    store.dispatch(trace, context.millis(trace.started), self.settings, db_factory)
            finally:
                context.current.reset(token)
