from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.persistence.session import database_is_up

app = FastAPI(title="Axiom")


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
        },
    )
