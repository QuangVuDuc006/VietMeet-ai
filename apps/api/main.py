from fastapi import FastAPI

from apps.api.core.config import get_settings
from apps.api.routes.system import router as system_router

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
)
app.include_router(system_router)
