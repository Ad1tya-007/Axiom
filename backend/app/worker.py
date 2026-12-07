"""Poll for planning, research, and one critic pass. One second between idle polls."""

from __future__ import annotations

import asyncio
import logging

from app.agents.critic import critique_pending
from app.agents.synthesizer import synthesize_pending
from app.orchestration.coordinator import approval_gate, plan_once
from app.orchestration.scheduler import research_pass
from app.persistence.session import get_sessionmaker

logger = logging.getLogger("axiom.worker")
_POLL_SECONDS = 1


async def serve() -> None:
    maker = get_sessionmaker()
    while True:
        worked = False
        try:
            async with maker() as session:
                worked = (
                    await plan_once(session)
                    or await research_pass(session)
                    or await critique_pending(session)
                    or await approval_gate(session)
                    or await synthesize_pending(session)
                )
        except Exception:
            logger.exception("worker tick failed")
        if not worked:
            await asyncio.sleep(_POLL_SECONDS)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve())


if __name__ == "__main__":
    main()
