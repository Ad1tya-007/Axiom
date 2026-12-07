from fastapi import FastAPI

from app.core.config import get_settings

app = FastAPI(title="Axiom")


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {"status": "ok", "demoMode": get_settings().demo_mode, "database": "skipped"}
