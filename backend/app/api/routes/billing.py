"""Polar billing. Only the verified account holder can initiate a checkout."""
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict
from standardwebhooks.webhooks import Webhook, WebhookVerificationError

from app.core.errors import BadRequestError, ForbiddenError, PayloadTooLargeError
from app.core.security import AuthenticatedUser
from app.dependencies.auth import get_current_user
from app.dependencies.db import get_db
from app.services import billing, quotas

router = APIRouter(prefix="/billing", tags=["billing"])


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["sandbox", "live"] = "sandbox"
    plan: Literal["starter", "pro", "business"]
    interval: Literal["month", "year"]
    currency: Literal["usd", "pkr"]


@router.get("/plans")
def plans():
    return billing.PLANS


@router.get("")
def status(response: Response, user: AuthenticatedUser = Depends(get_current_user), db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    enabled = billing.configured() and bool(billing.products())
    if billing.mode() == "live" and not enabled:
        billing.origin()
        raise BadRequestError("Configure live Polar products before using billing.")
    summary = billing.sync(db, user.uid) if enabled else {"plan": "free", "customer": False}
    pending = billing.collection(db, "checkouts").document(user.uid).get().to_dict() or {}
    if enabled and summary["plan"] == "free" and pending.get("checkout_id") and pending["until"] > billing.now():
        summary["pending"] = pending["key"]
    return {**summary, "mode": billing.mode(), "enforcing": billing.enforcing(),
            **quotas.report(db, user.uid), "plans": billing.PLANS,
            "available": list(billing.products()) if enabled else [], "verified": user.email_verified}


def verified(user):
    if not user.email_verified or not user.email:
        raise ForbiddenError("Verify your account email before using Polar.")


@router.post("/checkout")
def checkout(payload: Selection, response: Response, user: AuthenticatedUser = Depends(get_current_user),
             db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    verified(user)
    if payload.mode != billing.mode():
        raise BadRequestError("The billing environment changed. Refresh before checking out.")
    return billing.checkout(db, user, f"{payload.plan}_{payload.interval}_{payload.currency}")


@router.post("/portal")
def portal(response: Response, user: AuthenticatedUser = Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    verified(user)
    session = billing.polar("POST", "/customer-sessions/", {
        "external_customer_id": user.uid, "return_url": billing.origin(),
    })
    return billing.hosted_url(session.get("customer_portal_url"))


@router.post("/webhook")
async def webhook(request: Request, db=Depends(get_db)):
    billing.origin()
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 1024 * 1024:
            raise PayloadTooLargeError()
        raw.extend(chunk)
    secret = billing.setting("WEBHOOK_SECRET")
    try:
        event = Webhook(secret).verify(bytes(raw), dict(request.headers))
    except (WebhookVerificationError, ValueError, TypeError, UnicodeError, OverflowError):
        raise BadRequestError("Invalid Polar signature or payload.") from None
    if not isinstance(event, dict):
        raise BadRequestError("Invalid event.")
    if event.get("type") == "customer.state_changed":
        data = event.get("data")
        if not isinstance(data, dict):
            raise BadRequestError("Invalid customer state.")
        uid = data.get("external_id")
        if isinstance(uid, str) and uid and len(uid) <= 128 and "/" not in uid and uid not in {".", ".."}:
            await run_in_threadpool(billing.sync, db, uid)
    return {"received": True}
