"""Browser calls from the local Next app."""

from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings


def install_cors(app: object) -> None:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_methods=["*"],
        allow_headers=["*"],
    )


def provider_name(settings: Settings) -> str:
    """The provider label for /health. It never includes a key."""

    if settings.demo_mode:
        return "demo"
    return f"{settings.llm_provider}+{settings.search_provider}"
