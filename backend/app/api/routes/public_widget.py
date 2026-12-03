import logging
from time import perf_counter
from typing import Callable

from anyio import CancelScope
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from google.cloud.firestore import Client
from starlette.concurrency import iterate_in_threadpool, run_in_threadpool

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError
from app.dependencies.db import get_db
from app.dependencies.rag import get_optional_rag_service
from app.dependencies.settings import get_app_settings
from app.schemas.public_widget import (
    PublicWidgetChatIn,
    PublicWidgetChatOut,
    PublicWidgetInitIn,
    PublicWidgetSessionOut,
    PublicWidgetStreamIn,
)
from app.services import public_widget_service, widget_stream
from app.services.rag_service import RagService, RagServiceError
from app.services.observability import context as telemetry

router = APIRouter(prefix="/public/widget", tags=["public-widget"])
logger = logging.getLogger(__name__)


def get_widget_rag_factory(settings: Settings = Depends(get_app_settings)):
    return lambda: get_optional_rag_service(settings)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/{deployment_id}/sessions", response_model=PublicWidgetSessionOut)
def initialize_widget_session(
    deployment_id: str,
    payload: PublicWidgetInitIn,
    request: Request,
    response: Response,
    db: Client = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    response.headers["Cache-Control"] = "no-store"
    telemetry.bind(db=db)
    with telemetry.stage("deployment_session_validation", "widget_session"):
        return public_widget_service.initialize_session(
            db, deployment_id, payload, _client_ip(request), settings.widget_rate_limit_secret
        )


def _validate_session(db, payload, request, settings):
    telemetry.bind(db=db)
    with telemetry.stage("deployment_session_validation", "widget_session"):
        ctx, session, agent = public_widget_service.validate_session(
            db, payload, _client_ip(request), settings.widget_rate_limit_secret
        )
    telemetry.bind(business_id=ctx.business_id, agent_id=agent.agent_id,
                   conversation_id=session["conversation_id"], deployment_id=session["deployment_id"])
    return ctx, session, agent


async def _stream_with_cleanup(turn):
    try:
        async for line in iterate_in_threadpool(turn):
            yield line
    finally:
        with CancelScope(shield=True):
            await run_in_threadpool(turn.close)


@router.post("/chat", response_model=PublicWidgetChatOut)
def chat_from_widget(
    payload: PublicWidgetChatIn,
    request: Request,
    db: Client = Depends(get_db),
    rag_factory: Callable[[], RagService | None] = Depends(get_widget_rag_factory),
    settings: Settings = Depends(get_app_settings),
):
    started = perf_counter()
    try:
        ctx, session, agent = _validate_session(db, payload, request, settings)
        rag: RagService | None = rag_factory()
        return public_widget_service.send_message(
            db, payload, ctx, session, rag, agent
        )
    except RagServiceError as exc:
        raise ServiceUnavailableError(
            "The website chatbot is temporarily unavailable.",
            code="widget_runtime_unavailable",
        ) from exc
    finally:
        logger.info("widget_json total_ms=%.1f", (perf_counter() - started) * 1000)


@router.post("/chat/stream")
def stream_widget_chat(
    payload: PublicWidgetStreamIn,
    request: Request,
    db: Client = Depends(get_db),
    rag_factory: Callable[[], RagService | None] = Depends(get_widget_rag_factory),
    settings: Settings = Depends(get_app_settings),
):
    started = perf_counter()
    ctx, session, agent = _validate_session(db, payload, request, settings)
    auth_ms = (perf_counter() - started) * 1000
    logger.info("widget_auth duration_ms=%.1f", auth_ms)
    return StreamingResponse(
        _stream_with_cleanup(widget_stream.stream_turn(db, payload, ctx, session, agent, rag_factory, started)),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no",
                 "Server-Timing": f"authorization;dur={auth_ms:.1f}"},
    )
