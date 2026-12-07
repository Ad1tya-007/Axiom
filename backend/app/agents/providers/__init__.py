"""Select the demo provider only while demo mode is on."""

from __future__ import annotations

from app.agents.providers.base import ResearchProvider
from app.agents.providers.demo import DemoProvider
from app.core.config import Settings, get_settings


class DemoProviderNotSelected(Exception):
    """Demo mode is off, so the fixture provider is not used."""


def get_provider(settings: Settings | None = None) -> ResearchProvider:
    current = settings if settings is not None else get_settings()
    if not current.demo_mode:
        raise DemoProviderNotSelected("Demo provider is not used when demo mode is off.")
    return DemoProvider()
