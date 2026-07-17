from fastapi import FastAPI

from apps.api.core.config import get_settings
from apps.api.core.errors import register_exception_handlers
from apps.api.routes.meetings import router as meetings_router
from apps.api.routes.system import router as system_router

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
)
app.include_router(system_router)
app.include_router(meetings_router)
register_exception_handlers(app)
