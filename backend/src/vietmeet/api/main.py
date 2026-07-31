from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from vietmeet.api.core.config import get_settings
from vietmeet.api.core.errors import register_exception_handlers
from vietmeet.api.core.request_limits import RequestBodyLimitMiddleware
from vietmeet.api.routes.jobs import router as jobs_router
from vietmeet.api.routes.meetings import router as meetings_router
from vietmeet.api.routes.system import router as system_router

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["localhost", "127.0.0.1", "api", "testserver"],
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_credentials=False,
    allow_methods=["DELETE", "GET", "PATCH", "POST", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "Content-Length"],
)
app.add_middleware(
    RequestBodyLimitMiddleware,
    max_body_bytes=settings.max_upload_size_bytes + (1024 * 1024),
)


@app.middleware("http")
async def reject_untrusted_browser_origins(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    origin = request.headers.get("origin")
    if origin is not None and origin.rstrip("/") not in settings.cors_allowed_origins:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store"},
            content={
                "error": {
                    "code": "origin_not_allowed",
                    "message": "The browser origin is not allowed.",
                }
            },
        )
    return await call_next(request)


app.include_router(system_router)
app.include_router(meetings_router)
app.include_router(jobs_router)
register_exception_handlers(app)
