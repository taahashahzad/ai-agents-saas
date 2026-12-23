import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.datastructures import MutableHeaders
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import admin, agents, businesses, conversations, documents, health, invitations, knowledge, members, public_widget, rag, users, website_deployments, whatsapp
from app.core.config import Settings, get_settings
from app.api.routes import billing
from app.core.errors import register_exception_handlers
from app.core.limits import UploadSizeLimitMiddleware, VoiceUploadLimitMiddleware
from app.services.observability.middleware import TelemetryMiddleware
from app.services.observability.context import warm_context_tokenizer


# At DEBUG these libraries log object keys, request URLs and request parameters (which can
# include file contents). Keep them quiet no matter what LOG_LEVEL is.
_QUIET_LIBRARIES = ("boto3", "botocore", "s3transfer", "urllib3", "httpx", "httpcore", "openai", "qdrant_client")


class ApiResponseHeaders:
    """Keep authenticated data out of caches, including streamed responses."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def add_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                if scope.get("path", "").startswith("/api/"):
                    headers["Cache-Control"] = "private, no-store"
            await send(message)
        await self.app(scope, receive, add_headers)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.basicConfig(level=level)
    for name in _QUIET_LIBRARIES:
        logging.getLogger(name).setLevel(max(level, logging.WARNING))

    @asynccontextmanager
    async def lifespan(_app):
        if settings.telemetry_enabled and settings.app_env != "test":
            warm_context_tokenizer(settings.openai_chat_model)
        yield

    app = FastAPI(
        title="AI Agent SaaS - Backend API",
        version="1.0.0",
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings

    # Added BEFORE CORS so CORS wraps it (413 responses still carry CORS headers).
    app.add_middleware(UploadSizeLimitMiddleware, max_bytes=settings.max_upload_bytes)
    app.add_middleware(VoiceUploadLimitMiddleware, max_bytes=settings.voice_max_bytes, enabled=settings.voice_input_enabled)
    app.add_middleware(TelemetryMiddleware, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,  # Bearer tokens are sent in a header, not cookies
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    app.add_middleware(ApiResponseHeaders)
    register_exception_handlers(app)

    app.include_router(health.router)
    app.include_router(billing.router, prefix="/api/v1")
    app.include_router(users.router, prefix="/api/v1")
    app.include_router(businesses.router, prefix="/api/v1")
    app.include_router(members.router, prefix="/api/v1")
    app.include_router(invitations.business_router, prefix="/api/v1")
    app.include_router(invitations.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1")
    app.include_router(knowledge.router, prefix="/api/v1")
    app.include_router(rag.router, prefix="/api/v1")
    app.include_router(agents.router, prefix="/api/v1")
    app.include_router(conversations.router, prefix="/api/v1")
    app.include_router(website_deployments.router, prefix="/api/v1")
    app.include_router(public_widget.router, prefix="/api/v1")
    app.include_router(whatsapp.router, prefix="/api/v1")
    app.include_router(admin.router, prefix="/api/v1")
    return app


app = create_app()
