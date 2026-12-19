from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Response
from google.cloud.firestore import Client, Query

from app.core import transactions
from app.core.errors import ConflictError, NotFoundError
from app.core.permissions import Permission
from app.dependencies.business import require_permission
from app.dependencies.db import get_db
from app.schemas.booking import BookingSettings, ClinicSlotUpdate
from app.schemas.business import BusinessType
from app.schemas.website_deployment import (
    DeploymentStatus,
    WebsiteDeploymentCreate,
    WebsiteDeploymentOut,
    WebsiteDeploymentStatusUpdate,
    WebsiteDeploymentUpdate,
)
from app.schemas.restaurant import RestaurantSettings
from app.services import request_management as requests
from app.services import restaurant_actions, scheduled_bookings, website_deployment_service, widget_tools
from app.services.guards import require_active_business
from app.services.membership_service import BUSINESS_ID_RE, BusinessContext

router = APIRouter(
    prefix="/businesses/{business_id}/website-deployments",
    tags=["website-deployments"],
)
_MANAGE = require_permission(Permission.AGENTS_MANAGE)


@router.get("/operations/restaurant", response_model=RestaurantSettings)
def get_restaurant_operations(
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    if ctx.business.get("business_type") != "restaurant":
        raise ConflictError("Restaurant operations require a restaurant business.")
    return restaurant_actions.get_settings(db, ctx.business_id)


@router.put("/operations/restaurant", response_model=RestaurantSettings)
def save_restaurant_operations(
    payload: RestaurantSettings,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    require_active_business(ctx)
    if ctx.business.get("business_type") != "restaurant":
        raise ConflictError("Restaurant operations require a restaurant business.")
    restaurant_actions.settings_ref(db, ctx.business_id).set(payload.model_dump(mode="json"))
    return payload


def _require_category(ctx, category):
    if ctx.business.get("business_type") != category:
        raise ConflictError("These operations belong to a different business category.")


@router.get("/operations/{category}", response_model=BookingSettings)
def get_booking_operations(
    category: Literal["clinic"],
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    _require_category(ctx, category)
    return scheduled_bookings.get_settings(db, ctx.business_id, category)


@router.put("/operations/{category}", response_model=BookingSettings)
def save_booking_operations(
    category: Literal["clinic"],
    payload: BookingSettings,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    require_active_business(ctx)
    _require_category(ctx, category)
    scheduled_bookings.settings_ref(db, ctx.business_id, category).set(payload.model_dump(mode="json"))
    return payload


_DoctorId = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]


@router.get("/operations/clinic/doctors/{doctor_id}/schedule")
def get_doctor_schedule(
    doctor_id: _DoctorId,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    _require_category(ctx, "clinic")
    return scheduled_bookings.doctor_schedule(db, ctx.business_id, doctor_id)


@router.patch("/operations/clinic/doctors/{doctor_id}/schedule", status_code=204, response_class=Response)
def update_doctor_schedule(
    doctor_id: _DoctorId,
    payload: ClinicSlotUpdate,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    require_active_business(ctx)
    _require_category(ctx, "clinic")
    scheduled_bookings.set_doctor_slot(db, ctx.business_id, doctor_id, payload)
    return Response(status_code=204)


@router.get("/operations/{category}/actions")
def list_operations_actions(
    category: BusinessType,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    _require_category(ctx, category)
    collection = db.collection("businesses").document(ctx.business_id).collection("website_actions")
    return [
        {
            **{key: record[key] for key in ("id", "kind", "details", "status", "created_at")},
            "channel": record.get("channel", "website"), "revision": record.get("revision", 0),
            "history": record.get("history", []), "transitions": requests.transitions(record),
        }
        for snapshot in collection.order_by("created_at", direction=Query.DESCENDING).stream()
        if (record := snapshot.to_dict()) and record.get("business_id") == ctx.business_id
        and widget_tools.receipt_category(record) == category
    ]


@router.post("/operations/{category}/actions", status_code=204, response_class=Response)
def create_request(category: Literal["restaurant", "clinic"], payload: requests.Manual,
                   ctx: BusinessContext = Depends(_MANAGE), db: Client = Depends(get_db)):
    require_active_business(ctx)
    _require_category(ctx, category)
    requests.create(db, ctx, category, payload)
    return Response(status_code=204)


@router.patch("/operations/{category}/actions/{action_id}", status_code=204, response_class=Response)
def update_request(category: Literal["restaurant", "clinic"], action_id: str, payload: requests.Change,
                   ctx: BusinessContext = Depends(_MANAGE), db: Client = Depends(get_db)):
    require_active_business(ctx)
    _require_category(ctx, category)
    if not BUSINESS_ID_RE.fullmatch(action_id):
        raise NotFoundError("Request not found.")
    requests.manage(db, ctx, category, action_id, payload)
    return Response(status_code=204)


@router.patch("/operations/clinic/actions/{action_id}/confirm", status_code=204, response_class=Response)
def confirm_clinic_action(
    action_id: str,
    revision: int | None = None,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    require_active_business(ctx)
    _require_category(ctx, "clinic")
    if not BUSINESS_ID_RE.fullmatch(action_id):
        raise NotFoundError("Clinic appointment request not found.")
    scheduled_bookings.confirm_appointment_request(db, ctx.business_id, action_id, revision, ctx.user.uid)
    return Response(status_code=204)


@router.delete("/operations/{category}/actions/{action_id}", status_code=204, response_class=Response)
def delete_operation_action(
    category: BusinessType,
    action_id: str,
    revision: int | None = None,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    require_active_business(ctx)
    _require_category(ctx, category)
    if not BUSINESS_ID_RE.fullmatch(action_id):
        raise NotFoundError("Website request not found.")
    ref = db.collection("businesses").document(ctx.business_id).collection("website_actions").document(action_id)

    def delete(transaction):
        record = ref.get(transaction=transaction).to_dict()
        if not record or record.get("business_id") != ctx.business_id or widget_tools.receipt_category(record) != category:
            raise NotFoundError("Website request not found.")
        if revision is not None and record.get("revision", 0) != revision:
            raise ConflictError("The request changed. Review it before deleting.")
        if record["status"] not in ("cancelled", "no_show"):
            capacity = requests.Capacity(transaction)
            capacity.release(db, ctx.business_id, record)
            capacity.flush()
        transaction.delete(ref)

    transactions.run_in_transaction(db, delete)
    return Response(status_code=204)


@router.post("", response_model=WebsiteDeploymentOut, status_code=201)
def create_deployment(
    payload: WebsiteDeploymentCreate,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    return website_deployment_service.create_deployment(db, ctx, payload)


@router.get("", response_model=list[WebsiteDeploymentOut])
def list_deployments(
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    return website_deployment_service.list_deployments(db, ctx)


@router.get("/{deployment_id}", response_model=WebsiteDeploymentOut)
def get_deployment(
    deployment_id: str,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    return website_deployment_service.get_deployment(db, ctx, deployment_id)


@router.patch("/{deployment_id}", response_model=WebsiteDeploymentOut)
def update_deployment(
    deployment_id: str,
    payload: WebsiteDeploymentUpdate,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    return website_deployment_service.update_deployment(db, ctx, deployment_id, payload)


@router.patch("/{deployment_id}/status", response_model=WebsiteDeploymentOut)
def update_deployment_status(
    deployment_id: str,
    payload: WebsiteDeploymentStatusUpdate,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    return website_deployment_service.set_deployment_status(
        db, ctx, deployment_id, payload.status
    )


@router.delete("/{deployment_id}", status_code=204, response_class=Response)
def delete_deployment(
    deployment_id: str,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    website_deployment_service.delete_deployment(db, ctx, deployment_id)
    return Response(status_code=204)
