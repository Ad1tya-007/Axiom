from fastapi import FastAPI

app = FastAPI(title="Axiom")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
