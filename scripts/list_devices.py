"""List devices straight from the dev database (read-only, no login needed).

From the repo root, with DATABASE_URL set:

    uv run --no-sync python scripts/list_devices.py
    uv run --no-sync python scripts/list_devices.py --search VL8
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

import models  # noqa: E402,F401  (registers every mapper)
from core.database import AsyncSessionLocal  # noqa: E402
from sqlalchemy import text  # noqa: E402


async def main(search: str | None) -> int:
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("SELECT * FROM devices"))).mappings().all()

    shown = 0
    for row in rows:
        label = " | ".join(
            str(row[c]) for c in ("name", "model") if c in row and row[c]
        )
        if search and search.lower() not in label.lower():
            continue
        print(f"{row['id']}  {label}")
        shown += 1
    if not shown:
        print("No devices found.")
        return 1
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--search", default=None)
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.search)))
