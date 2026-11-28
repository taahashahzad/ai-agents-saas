from fastapi import APIRouter, Depends, Response
from google.cloud.firestore import Client

from app.core.permissions import Permission
from app.dependencies.business import require_permission
from app.dependencies.db import get_db
from app.schemas.website_deployment import (
    DeploymentStatus,
    WebsiteDeploymentCreate,
    WebsiteDeploymentOut,
    WebsiteDeploymentStatusUpdate,
    WebsiteDeploymentUpdate,
)
from app.services import website_deployment_service
from app.services.membership_service import BusinessContext

router = APIRouter(
    prefix="/businesses/{business_id}/website-deployments",
    tags=["website-deployments"],
)
_MANAGE = require_permission(Permission.AGENTS_MANAGE)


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
