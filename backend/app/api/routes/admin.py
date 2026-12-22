"""Platform endpoints. Each route inherits Firebase authorization and access audit."""
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from google.cloud.firestore import SERVER_TIMESTAMP, Client
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings as AppSettings
from app.core.errors import NotFoundError
from app.core.security import AuthenticatedUser
from app.dependencies.auth import require_platform_admin
from app.dependencies.db import get_db
from app.dependencies.settings import get_app_settings
from app.services.observability import pricing, reporting, store

logger = logging.getLogger(__name__)


def audit_admin(
    request: Request,
    response: Response,
    user: AuthenticatedUser = Depends(require_platform_admin),
    db: Client = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    route = request.scope["route"].path
    logger.info("platform_admin_access uid=%s method=%s route=%s", user.uid, request.method, route)
    try:
        db.collection("admin_audit_logs").document().set({
            "actor_uid": user.uid,
            "method": request.method,
            "route": route,
            "timestamp": SERVER_TIMESTAMP,
            "expires_at": datetime.now(timezone.utc) + timedelta(days=180),
        })
    except Exception as exc:
        logger.warning("platform_admin_audit_write_failed uid=%s route=%s error_type=%s",
                       user.uid, route, type(exc).__name__)


router = APIRouter(prefix="/admin", tags=["platform-admin"], dependencies=[Depends(audit_admin)])


@router.get("/access")
def admin_access():
    return {"authorized": True}

_RESOURCE_ID = r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,127}$"
ResourceId = Annotated[str, Path(pattern=_RESOURCE_ID)]
TraceId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
BusinessFilter = Annotated[str | None, Query(pattern=_RESOURCE_ID)]
Page = Annotated[int, Query(ge=1, le=1000)]
Limit = Annotated[int, Query(ge=1, le=100)]
Search = Annotated[str, Query(max_length=120)]
Cursor = Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")]
Sort = Literal["name", "created_at", "requests", "estimated_cost_usd", "total_tokens", "average_latency_ms", "last_activity"]


def date_window(start: date | None = None, end: date | None = None):
    return reporting.Window.build(start, end)


Window = Annotated[reporting.Window, Depends(date_window)]
Db = Annotated[Client, Depends(get_db)]


def _verify_business(db, business_id):
    if business_id:
        reporting.get_business(db, business_id)


@router.get("/overview")
def overview(db: Db, window: Window):
    report = reporting.series(db, window)
    business_names = {row["id"]: row["name"] for row in reporting.inventory(db, "businesses")}
    report.update({
        "business_counts": reporting.business_counts(db, window),
        "by_model": reporting.grouped(db, window, "model")[:12],
        "by_business": [{**row, "name": business_names.get(row["key"])}
                        for row in sorted(reporting.grouped(db, window, "business"),
                                          key=lambda row: -row["requests"])[:12]],
    })
    return report


@router.get("/businesses")
def businesses(db: Db, window: Window, page: Page = 1, limit: Limit = 20, search: Search = "",
               status: Literal["active", "archived"] | None = None, sort: Sort = "name"):
    return reporting.businesses(db, window, page, limit, search, status, sort)


@router.get("/business-options")
def business_options(db: Db, search: Search = ""):
    matches = [row for row in reporting.inventory(db, "businesses")
               if reporting._matches(search.casefold(), row["id"], row["name"])]
    return {"items": [{"id": row["id"], "name": row["name"]}
                      for row in sorted(matches, key=lambda row: (row["name"] or "").casefold())[:25]]}


@router.get("/businesses/{business_id}")
def business_detail(business_id: ResourceId, db: Db, page: Page = 1, limit: Limit = 25):
    return reporting.business_detail(db, business_id, page, limit)


@router.get("/businesses/{business_id}/analytics")
def business_analytics(business_id: ResourceId, db: Db, window: Window):
    return reporting.business_analytics(db, business_id, window)


@router.get("/usage")
def usage(db: Db, window: Window, business_id: BusinessFilter = None):
    _verify_business(db, business_id)
    return reporting.series(db, window, business_id)


@router.get("/usage/by-{scope}")
def usage_group(scope: Literal["business", "model", "agent", "operation"], db: Db, window: Window,
                business_id: BusinessFilter = None, page: Page = 1, limit: Limit = 25):
    _verify_business(db, business_id)
    rows = reporting.grouped(db, window, scope, business_id)
    if scope in {"business", "agent"}:
        names = {(row.get("business_id"), row["id"]): row["name"]
                 for row in reporting.inventory(db, "businesses" if scope == "business" else "agents")}
        rows = [{**row, "name": names.get((row.get("business_id"), row["key"]))} for row in rows]
    return reporting._page(rows, page, limit)


@router.get("/rag/overview")
def rag_overview(db: Db, window: Window, business_id: BusinessFilter = None):
    _verify_business(db, business_id)
    return reporting.rag_report(db, window, business_id)


@router.get("/rag/by-business")
def rag_by_business(db: Db, window: Window, business_id: BusinessFilter = None, page: Page = 1, limit: Limit = 25):
    _verify_business(db, business_id)
    return reporting._page([row for row in reporting.grouped(db, window, "business", business_id)
                            if row["retrievals"]], page, limit)


@router.get("/rag/requests")
def rag_requests(db: Db, window: Window, business_id: BusinessFilter = None,
                 limit: Limit = 25, cursor: Cursor = None):
    _verify_business(db, business_id)
    return reporting.request_page(db, window, business_id, limit, cursor, "has_rag")


@router.get("/agents")
def agents(db: Db, window: Window, business_id: BusinessFilter = None, page: Page = 1, limit: Limit = 20,
           search: Search = "", status: Literal["active", "inactive", "draft", "archived"] | None = None,
           sort: Sort = "requests"):
    return reporting.agent_table(db, window, business_id, page, limit, search, status, sort)


@router.get("/agents/{agent_id}/analytics")
def agent_analytics(agent_id: ResourceId, db: Db, window: Window,
                    business_id: Annotated[str, Query(pattern=_RESOURCE_ID)]):
    ref, _ = reporting.get_business(db, business_id)
    agent = ref.collection("agents").document(agent_id).get()
    if not agent.exists:
        raise NotFoundError("Agent not found.", code="admin_agent_missing")
    return {"agent": {"id": agent_id, "business_id": business_id, **reporting._agent(agent.to_dict())},
            **reporting.series(db, window, business_id, agent_id)}


@router.get("/requests")
def requests(db: Db, window: Window, business_id: BusinessFilter = None,
             limit: Limit = 25, cursor: Cursor = None, errors_only: bool = False):
    _verify_business(db, business_id)
    return reporting.request_page(db, window, business_id, limit, cursor, "has_errors" if errors_only else None)


@router.get("/requests/{request_id}")
def request_detail(request_id: TraceId, db: Db, business_id: BusinessFilter = None,
                   page: Page = 1, limit: Limit = 50):
    return reporting.request_detail(db, request_id, business_id, page, limit)


@router.get("/performance")
def performance(db: Db, window: Window, business_id: BusinessFilter = None):
    _verify_business(db, business_id)
    return reporting.series(db, window, business_id)


@router.get("/errors")
def errors(db: Db, window: Window, business_id: BusinessFilter = None):
    _verify_business(db, business_id)
    return reporting.errors(db, window, business_id)


class AlertThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    cost_usd: float | None = Field(default=None, gt=0, le=1_000_000)
    requests: int | None = Field(default=None, gt=0, le=1_000_000_000, strict=True)
    error_rate: float | None = Field(default=None, gt=0, le=1)
    latency_ms: float | None = Field(default=None, gt=0, le=120_000)
    tokens: int | None = Field(default=None, gt=0, le=10**15, strict=True)


def _thresholds(db):
    snap = db.collection(reporting.SETTINGS).document("alerts").get()
    return AlertThresholds.model_validate(snap.to_dict()["thresholds"]) if snap.exists else AlertThresholds()


@router.get("/alerts")
def alerts(db: Db, window: Window, business_id: BusinessFilter = None):
    _verify_business(db, business_id)
    limits = _thresholds(db).model_dump()
    totals = reporting.series(db, window, business_id)["totals"]
    values = {"cost_usd": totals["estimated_cost_usd"], "requests": totals["requests"],
              "error_rate": totals["error_rate"], "latency_ms": totals["p95_latency_ms"],
              "tokens": totals["total_tokens"]}
    return {"thresholds": limits, "alerts": [{"metric": metric, "value": values[metric], "threshold": threshold}
                                            for metric, threshold in limits.items()
                                            if threshold is not None and values[metric] is not None
                                            and values[metric] > threshold]}


@router.get("/settings")
def get_settings(db: Db, settings: AppSettings = Depends(get_app_settings)):
    try:
        rates = [{"provider": rate.provider, "model": rate.model, "effective": rate.effective,
                  **{name: str(getattr(rate, name)) if getattr(rate, name) is not None else None
                     for name in ("input", "cached", "output", "embedding")}} for rate in pricing.catalog()]
        pricing_available = True
    except (ValueError, TypeError, ArithmeticError):
        rates, pricing_available = [], False
    return {"retention_days": settings.telemetry_retention_days, "telemetry_enabled": settings.telemetry_enabled,
            "thresholds": _thresholds(db), "pricing": rates, "pricing_available": pricing_available,
            "reporting_timezone": "UTC", "writer": store.writer_health()}


@router.put("/settings/alerts")
def update_thresholds(payload: AlertThresholds, db: Db,
                      user: AuthenticatedUser = Depends(require_platform_admin)):
    db.collection(reporting.SETTINGS).document("alerts").set({
        "thresholds": payload.model_dump(), "updated_by": user.uid, "updated_at": SERVER_TIMESTAMP,
    })
    return {"thresholds": payload}


@router.get("/revenue")
def revenue(db: Client = Depends(get_db)):
    from app.services.quotas import revenue as summarize
    return summarize(db)
