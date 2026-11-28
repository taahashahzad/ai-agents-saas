from typing import Callable

from fastapi import APIRouter, Depends, Request
from google.cloud.firestore import Client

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
)
from app.services import public_widget_service
from app.services.rag_service import RagService, RagServiceError

router = APIRouter(prefix="/public/widget", tags=["public-widget"])


def get_widget_rag_factory(settings: Settings = Depends(get_app_settings)):
    return lambda: get_optional_rag_service(settings)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/{deployment_id}/sessions", response_model=PublicWidgetSessionOut)
def initialize_widget_session(
    deployment_id: str,
    payload: PublicWidgetInitIn,
    request: Request,
    db: Client = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    return public_widget_service.initialize_session(
        db, deployment_id, payload, _client_ip(request), settings.widget_rate_limit_secret
    )


@router.post("/chat", response_model=PublicWidgetChatOut)
def chat_from_widget(
    payload: PublicWidgetChatIn,
    request: Request,
    db: Client = Depends(get_db),
    rag_factory: Callable[[], RagService | None] = Depends(get_widget_rag_factory),
    settings: Settings = Depends(get_app_settings),
):
    try:
        ctx, session = public_widget_service.validate_session(
            db, payload, _client_ip(request), settings.widget_rate_limit_secret
        )
        rag: RagService | None = rag_factory()
        return public_widget_service.send_message(
            db, payload, ctx, session, rag
        )
    except RagServiceError as exc:
        raise ServiceUnavailableError(
            "The website chatbot is temporarily unavailable.",
            code="widget_runtime_unavailable",
        ) from exc
