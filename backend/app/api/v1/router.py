"""API v1 router: ``/health`` plus the integration endpoints (see docs/api.md)."""

from fastapi import APIRouter

from app.api.v1 import findings, investigations, jobs, organizations, sources
from app.core.config import settings

api_router = APIRouter()


@api_router.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok", "version": settings.app_version}


api_router.include_router(organizations.router)
api_router.include_router(investigations.router)
api_router.include_router(sources.router)
api_router.include_router(jobs.router)
api_router.include_router(findings.router)
