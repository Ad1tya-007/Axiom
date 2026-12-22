from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.admin import router as admin_router
from app.api.auth import router as auth_router
from app.api.billing import router as billing_router
from app.api.errors import ApiError, api_error, validation_error
from app.api.evaluations import router as evaluations_router
from app.api.profiles import router as profiles_router
from app.api.runs import router as runs_router
from app.api.share import router as share_router
from app.auth.seed import ensure_seeded_admin
from app.core.config import get_settings
from app.core.cors import install_cors, provider_name
from app.persistence.session import database_is_up, get_sessionmaker


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await ensure_seeded_admin(get_sessionmaker())
    yield


app = FastAPI(title="Axiom", lifespan=lifespan)
install_cors(app)
app.add_exception_handler(ApiError, api_error)
app.add_exception_handler(RequestValidationError, validation_error)
app.include_router(auth_router)
app.include_router(billing_router)
app.include_router(admin_router)
app.include_router(profiles_router)
app.include_router(runs_router)
app.include_router(share_router)
app.include_router(evaluations_router)


@app.get("/health")
async def health() -> JSONResponse:
    settings = get_settings()
    up = await database_is_up()
    return JSONResponse(
        status_code=200 if up else 503,
        content={
            "status": "ok",
            "demoMode": settings.demo_mode,
            "database": "up" if up else "down",
            "provider": provider_name(settings),
        },
    )
