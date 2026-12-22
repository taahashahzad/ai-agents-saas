"""Business-scoped website chatbot deployment management."""
from datetime import datetime, timezone

from google.cloud.firestore import Client, FieldFilter

from app.services import quotas
from app.core.errors import NotFoundError
from app.schemas.website_deployment import (
    DeploymentStatus,
    WebsiteDeploymentCreate,
    WebsiteDeploymentOut,
    WebsiteDeploymentUpdate,
)
from app.services import agent_service
from app.schemas.business import SUPPORTED_BUSINESS_TYPES
from app.services.guards import require_active_business
from app.services.membership_service import BUSINESS_ID_RE, BusinessContext

DEPLOYMENTS = "website_deployments"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _collection(db: Client):
    return db.collection(DEPLOYMENTS)


def load_deployment(db: Client, business_id: str, deployment_id: str):
    if not BUSINESS_ID_RE.fullmatch(deployment_id):
        raise NotFoundError("Website deployment not found.", code="deployment_not_found")
    ref = _collection(db).document(deployment_id)
    snap = ref.get()
    data = snap.to_dict() if snap.exists else None
    if not data or data.get("business_id") != business_id:
        raise NotFoundError("Website deployment not found.", code="deployment_not_found")
    return ref, data


def list_deployments(db: Client, ctx: BusinessContext) -> list[WebsiteDeploymentOut]:
    items = [
        WebsiteDeploymentOut.model_validate(snap.to_dict())
        for snap in _collection(db)
        .where(filter=FieldFilter("business_id", "==", ctx.business_id))
        .stream()
        if (snap.to_dict() or {}).get("business_id") == ctx.business_id
    ]
    return sorted(items, key=lambda item: item.created_at, reverse=True)


def get_deployment(db: Client, ctx: BusinessContext, deployment_id: str) -> WebsiteDeploymentOut:
    _, data = load_deployment(db, ctx.business_id, deployment_id)
    return WebsiteDeploymentOut.model_validate(data)


def create_deployment(
    db: Client, ctx: BusinessContext, payload: WebsiteDeploymentCreate
) -> WebsiteDeploymentOut:
    require_active_business(ctx)
    agent_service.get_agent(db, ctx, payload.agent_id)
    now = _now()
    ref = _collection(db).document()
    data = {
        **payload.model_dump(mode="json"),
        "deployment_id": ref.id,
        "business_id": ctx.business_id,
        "status": DeploymentStatus.active.value,
        "created_at": now,
        "updated_at": now,
    }
    quotas.create(db, ctx, "websites", ref, data)
    return WebsiteDeploymentOut.model_validate(data)


def update_deployment(
    db: Client, ctx: BusinessContext, deployment_id: str, payload: WebsiteDeploymentUpdate
) -> WebsiteDeploymentOut:
    require_active_business(ctx)
    ref, data = load_deployment(db, ctx.business_id, deployment_id)
    changes = payload.model_dump(exclude_unset=True, mode="json")
    if "agent_id" in changes:
        agent_service.get_agent(db, ctx, changes["agent_id"])
    changes["updated_at"] = _now()
    ref.update(changes)
    return WebsiteDeploymentOut.model_validate({**data, **changes})


def set_deployment_status(
    db: Client, ctx: BusinessContext, deployment_id: str, status: DeploymentStatus
) -> WebsiteDeploymentOut:
    require_active_business(ctx)
    ref, data = load_deployment(db, ctx.business_id, deployment_id)
    changes = {"status": status.value, "updated_at": _now()}
    ref.update(changes)
    return WebsiteDeploymentOut.model_validate({**data, **changes})


def delete_deployment(db: Client, ctx: BusinessContext, deployment_id: str) -> None:
    require_active_business(ctx)
    ref, _ = load_deployment(db, ctx.business_id, deployment_id)
    ref.delete()


def delete_agent_deployments(db: Client, business_id: str, agent_id: str) -> None:
    refs = [
        snap.reference
        for snap in _collection(db)
        .where(filter=FieldFilter("business_id", "==", business_id))
        .where(filter=FieldFilter("agent_id", "==", agent_id))
        .stream()
    ]
    for offset in range(0, len(refs), 450):
        batch = db.batch()
        for ref in refs[offset:offset + 450]:
            batch.delete(ref)
        batch.commit()


def public_deployment(db: Client, deployment_id: str, transaction=None) -> dict:
    """Load fresh deployment, business and agent data for each authorization."""
    if not BUSINESS_ID_RE.fullmatch(deployment_id):
        raise NotFoundError("Website deployment not found.", code="deployment_not_found")
    ref = db.collection(DEPLOYMENTS).document(deployment_id)
    snap = ref.get(transaction=transaction)
    deployment = snap.to_dict() if snap.exists else None
    if not deployment or not BUSINESS_ID_RE.fullmatch(deployment.get("business_id", "")):
        raise NotFoundError("Website deployment not found.", code="deployment_not_found")
    business_id = deployment["business_id"]
    agent_id = deployment["agent_id"]
    if not BUSINESS_ID_RE.fullmatch(agent_id):
        raise NotFoundError("Agent not found.", code="agent_not_found")
    business_ref = db.collection("businesses").document(business_id)
    agent_ref = business_ref.collection("agents").document(agent_id)
    refs = [business_ref, agent_ref]
    snapshots = db.get_all(refs, transaction=transaction) if transaction else db.get_all(refs)
    records = {snapshot.reference.path: snapshot.to_dict() for snapshot in snapshots}
    business, agent = records.get(business_ref.path), records.get(agent_ref.path)
    if not business or business.get("business_type") not in SUPPORTED_BUSINESS_TYPES:
        raise NotFoundError("Website deployment not found.", code="deployment_not_found")
    if not agent or agent.get("business_id") != business_id or agent.get("agent_id") != agent_id:
        raise NotFoundError("Agent not found.", code="agent_not_found")
    return {
        "business_id": business_id,
        "business": business,
        "deployment": deployment,
        "agent": agent,
    }
