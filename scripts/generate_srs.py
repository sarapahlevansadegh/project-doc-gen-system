"""Generate an SRS draft (JSON) for one device from its typed input files.

From the repo root, with DATABASE_URL set:

    uv run --no-sync python scripts/generate_srs.py \
        --device-id <uuid> \
        --decisions backend/tests/fixtures/vl8_decisions.json \
        --out vl8_srs_draft.json

LLM choice (values come from the shell or from the repo's .env):
  * default: the project's LLMClient (DOCGEN_LLM_PROVIDER, DOCGEN_*_MODEL, keys in .env)
  * IteraCompute: LLM_PROVIDER=iteracompute with ITERACOMPUTE_API_KEY and ITERACOMPUTE_MODEL
    (optional DOCGEN_ITERACOMPUTE_BASE_URL)
  * any other OpenAI-compatible endpoint (most free LLM APIs): set
      DOCGEN_SRS_BASE_URL, DOCGEN_SRS_API_KEY, DOCGEN_SRS_MODEL
    and optionally DOCGEN_SRS_MIN_INTERVAL (seconds between calls) and
    DOCGEN_SRS_TIMEOUT (seconds to wait for one answer, default 180).
Other knobs: DOCGEN_SRS_MAX_TOKENS (output per section), DOCGEN_SRS_MAX_CHARS
(input per section).

To test a few sections cheaply, add --only 4,6 (section ids, comma separated).

Progress is saved after every section to <out>.partial.json. If a run stops (timeout, rate
limit, Ctrl+C), run the same command again and finished sections are reused, not paid for
twice. Use --fresh to ignore the saved progress. The partial file is deleted after a full run.
Token counts of each call are logged at INFO level (set LOG_LEVEL=INFO to see them).

Read-only on the database. The device must already have its input files
uploaded with a type (concept, gui_input, ...) and chunked.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv  # noqa: E402

# Make DOCGEN_* values from the repo's .env visible to os.environ (settings.py reads
# .env only for its own fields). Variables already set in the shell are kept.
load_dotenv(BACKEND.parent / ".env", override=False)

import models  # noqa: E402,F401  (registers every mapper)
from core.database import AsyncSessionLocal  # noqa: E402
from services.openai_compatible_llm import (  # noqa: E402
    OpenAICompatibleLLM,
    endpoint_from_env,
)
from schemas.srs import SectionDraft  # noqa: E402
from services.srs_generator import (  # noqa: E402
    generate_srs_from_chunks,
    load_decisions_file,
    summarize,
)
from services.srs_inputs import load_input_chunks  # noqa: E402


def build_llm():
    try:
        endpoint = endpoint_from_env()
    except ValueError as exc:
        raise SystemExit(str(exc))
    if endpoint is None:
        from agent.llm import LLMClient

        return LLMClient()
    return OpenAICompatibleLLM(
        **endpoint,
        min_interval=float(os.environ.get("DOCGEN_SRS_MIN_INTERVAL", "0")),
        timeout=float(os.environ.get("DOCGEN_SRS_TIMEOUT", "180")),
    )


def load_checkpoint(path: Path, device_id: uuid.UUID) -> dict[str, SectionDraft]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("device_id") != str(device_id):
            print(f"Ignoring {path}: it belongs to another device.")
            return {}
        drafts = [SectionDraft.model_validate(d) for d in data["sections"]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Ignoring unreadable {path}: {exc}")
        return {}
    return {d.section_id: d for d in drafts}


def save_checkpoint(path: Path, device_id: uuid.UUID, done: dict[str, SectionDraft]) -> None:
    payload = {"device_id": str(device_id),
               "sections": [d.model_dump(mode="json") for d in done.values()]}
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)   # atomic: a crash never leaves a half-written checkpoint


async def main(device_id: uuid.UUID, decisions_path: Path | None, out: Path,
               include_optional: bool, fresh: bool = False,
               only: set[str] | None = None) -> int:
    async with AsyncSessionLocal() as db:
        chunks = await load_input_chunks(db, device_id)
    if not chunks:
        print(f"No typed input chunks for device {device_id}. Check the UUID, the input "
              "types and that chunks were generated.")
        return 1

    by_type: dict[str, int] = {}
    for c in chunks:
        by_type[c.input_type] = by_type.get(c.input_type, 0) + 1
    print("Input chunks by type:", by_type)

    decisions = load_decisions_file(decisions_path) if decisions_path else {}
    llm = build_llm()
    print(f"LLM: {llm.provider} / {llm.model}; decisions: {len(decisions)}")

    checkpoint = out.with_name(out.name + ".partial.json")
    done = {} if fresh else load_checkpoint(checkpoint, device_id)
    if done:
        print(f"Resuming: {len(done)} saved section(s) found in {checkpoint}")

    def remember(draft: SectionDraft) -> None:
        done[draft.section_id] = draft
        save_checkpoint(checkpoint, device_id, done)
        print(f"  saved section {draft.section_id} ({draft.status})")

    drafts = generate_srs_from_chunks(
        chunks, llm, decisions, include_optional, done=dict(done), on_section=remember,
        only=only,
    )
    out.write_text(
        json.dumps([d.model_dump(mode="json") for d in drafts], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("Summary:", json.dumps(summarize(drafts), indent=2))
    checkpoint.unlink(missing_ok=True)
    print(f"Draft written to {out}")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--device-id", required=True, type=uuid.UUID)
    parser.add_argument("--decisions", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=Path("srs_draft.json"))
    parser.add_argument("--include-optional", action="store_true")
    parser.add_argument("--only", default=None,
                        help="comma separated section ids to generate, e.g. 4,6")
    parser.add_argument("--fresh", action="store_true",
                        help="ignore saved progress and generate every section again")
    args = parser.parse_args()
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "WARNING"))
    only = {x.strip() for x in args.only.split(",") if x.strip()} if args.only else None
    if only:
        from services.srs_recipes import SRS_RECIPES
        unknown = only - {r.id for r in SRS_RECIPES}
        if unknown:
            raise SystemExit(f"Unknown section id(s): {sorted(unknown)}. "
                             f"Valid: {[r.id for r in SRS_RECIPES]}")
    sys.exit(asyncio.run(main(args.device_id, args.decisions, args.out,
                              args.include_optional, args.fresh, only)))
