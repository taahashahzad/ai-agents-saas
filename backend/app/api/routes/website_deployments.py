from typing import Literal

from fastapi import APIRouter, Depends, Response
from google.cloud.firestore import Client, Query

from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.permissions import Permission
from app.dependencies.business import require_permission
from app.dependencies.db import get_db
from app.schemas.booking import BookingSettings
from app.schemas.business import BusinessType
from app.schemas.website_deployment import (
    DeploymentStatus,
    WebsiteDeploymentCreate,
    WebsiteDeploymentOut,
    WebsiteDeploymentStatusUpdate,
    WebsiteDeploymentUpdate,
)
from app.schemas.restaurant import RestaurantSettings
from app.services import restaurant_actions, scheduled_bookings, website_deployment_service, widget_tools
from app.services.guards import require_active_business
from app.services.membership_service import BusinessContext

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
    category: Literal["clinic", "school"],
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    _require_category(ctx, category)
    return scheduled_bookings.get_settings(db, ctx.business_id, category)


@router.put("/operations/{category}", response_model=BookingSettings)
def save_booking_operations(
    category: Literal["clinic", "school"],
    payload: BookingSettings,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    require_active_business(ctx)
    _require_category(ctx, category)
    if category == "clinic" and any(slot.capacity != 1 for slot in payload.slots):
        raise UnprocessableEntityError("A clinic provider can take one appointment per slot.")
    scheduled_bookings.settings_ref(db, ctx.business_id, category).set(payload.model_dump(mode="json"))
    return payload


@router.get("/operations/{category}/actions")
def list_operations_actions(
    category: BusinessType,
    ctx: BusinessContext = Depends(_MANAGE),
    db: Client = Depends(get_db),
):
    _require_category(ctx, category)
    collection = db.collection("businesses").document(ctx.business_id).collection("website_actions")
    return [
        {key: record[key] for key in ("id", "kind", "details", "status", "created_at")}
        for snapshot in collection.order_by("created_at", direction=Query.DESCENDING).limit(50).stream()
        if (record := snapshot.to_dict()) and record.get("business_id") == ctx.business_id
        and widget_tools.receipt_category(record) == category
    ]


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
