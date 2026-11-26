"""Organization endpoints."""

from fastapi import APIRouter, status

from app import schemas
from app.api.v1.deps import ContextDep, SessionDep
from app.services import organization_service

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.get("/current", response_model=schemas.CurrentOrganization)
def get_current_organization(ctx: ContextDep) -> schemas.CurrentOrganization:
    return organization_service.current_organization(ctx)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=schemas.Organization)
def create_organization(
    body: schemas.OrganizationCreate, session: SessionDep, ctx: ContextDep
) -> schemas.Organization:
    return organization_service.create_organization(session, ctx, body)
