import json
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.core.errors import BadRequestError, PayloadTooLargeError
from app.core.permissions import Permission
from app.dependencies.business import require_permission
from app.dependencies.db import get_db
from app.dependencies.rag import get_optional_rag_service
from app.dependencies.settings import get_app_settings
from app.services import whatsapp
from app.services.evolution_client import EvolutionClient, WEBHOOK_HEADER, configured

router = APIRouter(tags=["whatsapp"])
_MANAGE = require_permission(Permission.AGENTS_MANAGE)
_PATH = "/businesses/{business_id}/integrations/whatsapp"


class ConnectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")]


class ConnectionOut(BaseModel):
    configured: bool
    exists: bool
    agent_id: str | None
    connection_status: str
    connected_phone_number: str | None
    qr_code: str | None


def get_evolution_client(settings=Depends(get_app_settings)):
    return EvolutionClient(settings) if configured(settings) else None


def get_whatsapp_rag_factory(settings=Depends(get_app_settings)):
    return lambda: get_optional_rag_service(settings)


@router.get(_PATH, response_model=ConnectionOut)
def connection(response: Response, ctx=Depends(_MANAGE), db=Depends(get_db), client=Depends(get_evolution_client)):
    response.headers["Cache-Control"] = "no-store"
    return whatsapp.status(db, ctx, client)


@router.post(_PATH + "/connect", response_model=ConnectionOut)
def connect(payload: ConnectIn, response: Response, ctx=Depends(_MANAGE), db=Depends(get_db),
            settings=Depends(get_app_settings), client=Depends(get_evolution_client)):
    response.headers["Cache-Control"] = "no-store"
    return whatsapp.manage(db, ctx, client or EvolutionClient(settings), "connect", payload.agent_id)


@router.post(_PATH + "/disconnect", response_model=ConnectionOut)
def disconnect(response: Response, ctx=Depends(_MANAGE), db=Depends(get_db), settings=Depends(get_app_settings),
               client=Depends(get_evolution_client)):
    response.headers["Cache-Control"] = "no-store"
    return whatsapp.manage(db, ctx, client or EvolutionClient(settings), "disconnect")


@router.delete(_PATH, status_code=204)
def delete(ctx=Depends(_MANAGE), db=Depends(get_db), settings=Depends(get_app_settings), client=Depends(get_evolution_client)):
    whatsapp.manage(db, ctx, client or EvolutionClient(settings), "delete")
    return Response(status_code=204)


@router.post("/public/whatsapp/webhook/{instance}", status_code=204, include_in_schema=False)
async def webhook(instance: str, request: Request, db=Depends(get_db), settings=Depends(get_app_settings),
                  client=Depends(get_evolution_client), rag_factory=Depends(get_whatsapp_rag_factory),
                  secret: str | None = Header(default=None, alias=WEBHOOK_HEADER)):
    whatsapp.verify_webhook(settings.evolution_api_key, instance, secret)
    client = client or EvolutionClient(settings)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 256 * 1024:
            raise PayloadTooLargeError("WhatsApp webhook payload is too large.")
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise BadRequestError("Invalid WhatsApp webhook payload.") from exc
    if not isinstance(payload, dict):
        raise BadRequestError("Invalid WhatsApp webhook payload.")
    await run_in_threadpool(whatsapp.receive, db, client, instance, payload, rag_factory)
    return Response(status_code=204)
