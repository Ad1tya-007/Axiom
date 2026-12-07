"""Poll for CREATED runs and plan them. One second between idle polls."""

from __future__ import annotations

import asyncio
import logging

from app.orchestration.coordinator import plan_once
from app.persistence.session import get_sessionmaker

logger = logging.getLogger("axiom.worker")
_POLL_SECONDS = 1


async def serve() -> None:
    maker = get_sessionmaker()
    while True:
        worked = False
        try:
            async with maker() as session:
                worked = await plan_once(session)
        except Exception:
            logger.exception("planning tick failed")
        if not worked:
            await asyncio.sleep(_POLL_SECONDS)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve())


if __name__ == "__main__":
    main()
