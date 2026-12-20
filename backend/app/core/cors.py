"""Browser calls from the local or deployed Next app."""

from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, load_settings


def install_cors(app: object, settings: Settings | None = None) -> None:
    resolved = settings if settings is not None else load_settings()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved.cors_origins),
        allow_origin_regex=resolved.cors_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


def provider_name(settings: Settings) -> str:
    """The provider label for /health. It never includes a key."""

    if settings.demo_mode:
        return "demo"
    return f"{settings.llm_provider}+{settings.search_provider}"
