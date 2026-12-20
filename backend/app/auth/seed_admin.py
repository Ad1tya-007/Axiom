"""CLI entrypoint: ``python -m app.auth.seed_admin``."""

from __future__ import annotations

import asyncio
import sys

from app.auth.seed import ensure_seeded_admin
from app.persistence.session import get_sessionmaker


async def _run() -> int:
    status = await ensure_seeded_admin(get_sessionmaker())
    if status == "skipped":
        print(
            "ADMIN_SEED_EMAIL and ADMIN_SEED_PASSWORD must both be set.",
            file=sys.stderr,
        )
        return 1
    print(f"admin_seed={status}")
    return 0


def main() -> int:
    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
