"""Runs the outputs a user selected for a device, one after another.

Only the SRS is implemented. SAD and SDLC jobs are created with the status
``not_implemented`` so the UI can show them honestly; they never contain
invented content.

The SRS is generated section by section. ``generate_section`` is synchronous
and every section is one blocking model call, so each call runs in a worker
thread: the API and the progress polling stay responsive while a slow local
model works.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.llm import GenerateFn, LLMClient
from config import settings
from core.database import AsyncSessionLocal
from models.device import Device
from models.document import GeneratedDocument
from schemas.srs import SectionDraft, Statement, StatementLabel
from services.srs_docx import build_srs_docx
from services.srs_generator import generate_section, summarize
from services.srs_inputs import load_input_chunks
from services.srs_recipes import SectionRecipe, recipes_for_device
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

OUTPUT_ORDER = ("srs", "sad", "sdlc")
IMPLEMENTED_OUTPUTS = {"srs"}
NOT_IMPLEMENTED = "not_implemented"

# Stop the job when the model itself keeps failing (network, quota, bad key).
# A section whose answer is merely unusable does not count: it becomes
# needs_input and the job goes on.
MAX_MODEL_ERRORS = 3

DbFactory = Callable[[], Any]


def normalize_outputs(outputs: Iterable[str]) -> list[str]:
    """Deduplicate and sort into generation order (SRS, then SAD, then SDLC)."""
    wanted = list(outputs)
    unknown = [o for o in wanted if o not in OUTPUT_ORDER]
    if unknown:
        raise ValueError(f"Unknown output type: {', '.join(unknown)}")
    return [o for o in OUTPUT_ORDER if o in set(wanted)]


async def create_output_jobs(
    db: AsyncSession, device_id: uuid.UUID, outputs: Iterable[str]
) -> list[GeneratedDocument]:
    """Create one job per selected output, in generation order."""
    names = normalize_outputs(outputs)
    if not names:
        raise ValueError("Select at least one output.")

    latest = await db.scalar(
        select(func.max(GeneratedDocument.version)).where(
            GeneratedDocument.device_id == device_id
        )
    )
    version = (latest or 0) + 1

    jobs: list[GeneratedDocument] = []
    for name in names:
        job = GeneratedDocument(
            id=uuid.uuid4(),
            device_id=device_id,
            output_type=name,
            status="pending" if name in IMPLEMENTED_OUTPUTS else NOT_IMPLEMENTED,
            progress_pct=0,
            version=version,
        )
        version += 1
        db.add(job)
        jobs.append(job)

    await db.commit()
    return jobs


async def run_outputs(
    job_ids: list[str],
    generate_fn: GenerateFn | None = None,
    db_factory: DbFactory = AsyncSessionLocal,
) -> None:
    """Run the pending jobs one by one. Jobs that are not implemented are skipped."""
    for job_id in job_ids:
        async with db_factory() as db:
            job = await db.get(GeneratedDocument, uuid.UUID(job_id))
            output_type = job.output_type if job is not None else None
        if output_type == "srs":
            await run_srs_job(job_id, generate_fn=generate_fn, db_factory=db_factory)


async def run_srs_job(
    job_id: str,
    generate_fn: GenerateFn | None = None,
    db_factory: DbFactory = AsyncSessionLocal,
) -> None:
    async with db_factory() as db:
        job = await db.get(GeneratedDocument, uuid.UUID(job_id))
        if job is None:
            return
        try:
            await _generate_srs(db, job, generate_fn)
        except Exception as exc:  # the job must always end in a final state
            logger.exception("SRS generation failed for job %s", job_id)
            await db.rollback()
            job = await db.get(GeneratedDocument, uuid.UUID(job_id))
            job.status = "failed"
            job.current_section = None
            job.error_message = str(exc)[:2000] or exc.__class__.__name__
            await db.commit()


def _needs_input_section(recipe: SectionRecipe, reason: str) -> SectionDraft:
    return SectionDraft(
        section_id=recipe.id,
        title=recipe.title,
        status="needs_input",
        statements=[
            Statement(
                text="No usable output for this section. Engineer input is required.",
                label=StatementLabel.PROPOSAL,
                needs_review=True,
                review_reason=reason[:300],
            )
        ],
    )


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "device"


async def _generate_srs(
    db: AsyncSession, job: GeneratedDocument, generate_fn: GenerateFn | None
) -> None:
    job.status = "processing"
    job.progress_pct = 0
    await db.commit()

    chunks = await load_input_chunks(db, job.device_id)
    if not chunks:
        raise ValueError(
            "This device has no typed input files with chunks. "
            "Upload its input files with a type first."
        )

    device = await db.get(Device, job.device_id)
    device_name = device.name if device is not None else str(job.device_id)

    llm = LLMClient(generate_fn=generate_fn)
    recipes = recipes_for_device({c.input_type for c in chunks})

    drafts: list[SectionDraft] = []
    model_errors = 0
    for index, recipe in enumerate(recipes):
        job.current_section = f"{recipe.id} {recipe.title}"[:255]
        job.progress_pct = int(100 * index / len(recipes))
        await db.commit()

        started = time.monotonic()
        try:
            draft = await asyncio.to_thread(generate_section, recipe, chunks, {}, llm)
        except Exception as exc:  # the model call itself failed
            model_errors += 1
            logger.warning("Model call failed for section %s: %s", recipe.id, exc)
            if model_errors >= MAX_MODEL_ERRORS:
                raise RuntimeError(
                    f"The model failed {model_errors} times, generation stopped. "
                    f"Last error: {exc}"
                ) from exc
            draft = _needs_input_section(recipe, f"model call failed: {exc}")
        logger.info(
            "SRS section %s finished in %.1fs (%s)",
            recipe.id,
            time.monotonic() - started,
            draft.status,
        )
        drafts.append(draft)

    output_dir = Path(settings.generated_docs_path)
    path = output_dir / f"SRS_{_safe_name(device_name)}_v{job.version}.docx"
    await asyncio.to_thread(build_srs_docx, drafts, device_name, path)

    job.result_drafts = [d.model_dump(mode="json") for d in drafts]
    job.result_sections = {
        f"{d.section_id}. {d.title}": "\n".join(
            s.text for s in d.statements if s.label is not StatementLabel.PROPOSAL
        )
        or "(needs engineer input)"
        for d in drafts
    }
    job.generation_log = json.dumps(summarize(drafts))
    job.file_path = str(path)
    job.status = "completed"
    job.progress_pct = 100
    job.current_section = None
    job.error_message = None
    job.completed_at = datetime.utcnow()
    await db.commit()
