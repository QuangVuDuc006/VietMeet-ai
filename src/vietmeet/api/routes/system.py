from fastapi import APIRouter

from vietmeet.api.core.config import get_settings
from vietmeet.api.schemas.system import HealthResponse, RootResponse

router = APIRouter(tags=["system"])


@router.get("/", response_model=RootResponse)
def root() -> RootResponse:
    settings = get_settings()
    return RootResponse(name=settings.app_name, version=settings.app_version)


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")
