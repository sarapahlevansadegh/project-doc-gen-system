"""Document generation API routes."""
from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path
from typing import Literal

from api.deps import get_current_active_user, get_db, require_role
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from models.device import Device
from models.device_document import DeviceDocument
from models.document import GeneratedDocument
from models.template import ReferenceDocument
from pydantic import BaseModel, Field
from rag.retriever import get_active_reference
from schemas.srs import SectionDraft
from services import generation_runner, generation_service
from services.srs_generator import summarize
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

documents_router = APIRouter(prefix="/documents", tags=["documents"])

# Fire-and-forget generation tasks are not awaited by the request, so nothing
# else holds a strong reference to them. asyncio does NOT protect a pending
# Task from garbage collection on its own (see the "Save a reference to the
# result" warning in the asyncio.create_task docs) - without this set, a GC
# pass between create_task() and the task's first await could silently drop
# an in-flight generation job. Each task removes itself once done.
_background_tasks: set[asyncio.Task] = set()


class GenerateRequest(BaseModel):
    device_id: uuid.UUID
    reference_document_id: uuid.UUID | None = None
    device_document_id: uuid.UUID


class GenerateResponse(BaseModel):
    job_id: str
    status: str


class GenerateOutputsRequest(BaseModel):
    device_id: uuid.UUID
    outputs: list[Literal["srs", "sad", "sdlc"]] = Field(min_length=1)


class OutputJobOut(BaseModel):
    job_id: str
    output_type: str
    status: str


class GenerateOutputsResponse(BaseModel):
    jobs: list[OutputJobOut]


class SectionOut(BaseModel):
    name: str
    content: str


class DocumentStatusOut(BaseModel):
    job_id: str
    status: str
    progress: int
    current_section: str | None
    result: list[SectionOut] | None
    error_message: str | None
    output_type: str | None = None
    summary: dict | None = None


class DocumentHistoryOut(BaseModel):
    job_id: str
    version: int
    status: str
    created_at: str | None
    completed_at: str | None
    output_type: str | None = None


def _schedule(coro) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    task.add_done_callback(_log_generation_task_result)


@documents_router.post("/generate", response_model=GenerateResponse, status_code=202)
async def generate_document(
    payload: GenerateRequest,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("admin", "engineer")),
):
    device_exists = await db.scalar(
        select(Device.id).where(Device.id == payload.device_id)
    )
    if device_exists is None:
        raise HTTPException(status_code=404, detail="Device not found")

    device_document_owned = await db.scalar(
        select(DeviceDocument.id).where(
            DeviceDocument.id == payload.device_document_id,
            DeviceDocument.device_id == payload.device_id,
        )
    )
    if device_document_owned is None:
        raise HTTPException(status_code=404, detail="Device document not found")

    ref_id = payload.reference_document_id
    if ref_id is None:
        active = await get_active_reference(db)
        if active is None:
            raise HTTPException(
                status_code=404, detail="No active reference document found"
            )
        ref_id = active.id
    else:
        ref_exists = await db.scalar(
            select(ReferenceDocument.id).where(
                ReferenceDocument.id == ref_id
            )
        )
        if ref_exists is None:
            raise HTTPException(status_code=404, detail="Reference document not found")

    job = await generation_service.create_job(
        db, str(payload.device_id), str(ref_id), str(payload.device_document_id)
    )
    # run generation in the background using its OWN session (never the
    # request-scoped session, which is closed after we return 202)
    logger.info("Scheduling generation task for job_id=%s", job.id)
    _schedule(generation_service.run_generation(str(job.id)))
    logger.info("Task scheduled: job_id=%s", job.id)
    return GenerateResponse(job_id=str(job.id), status=job.status)


@documents_router.post(
    "/generate-outputs", response_model=GenerateOutputsResponse, status_code=202
)
async def generate_outputs(
    payload: GenerateOutputsRequest,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("admin", "engineer")),
):
    """Generate the selected outputs (SRS, SAD, SDLC) for a device, one by one.

    Only the SRS is implemented; SAD and SDLC jobs come back as
    ``not_implemented``. No reference document is involved.
    """
    device_exists = await db.scalar(
        select(Device.id).where(Device.id == payload.device_id)
    )
    if device_exists is None:
        raise HTTPException(status_code=404, detail="Device not found")

    typed_inputs = await db.scalar(
        select(func.count())
        .select_from(DeviceDocument)
        .where(
            DeviceDocument.device_id == payload.device_id,
            DeviceDocument.input_type.is_not(None),
        )
    )
    if not typed_inputs:
        raise HTTPException(
            status_code=409,
            detail=(
                "This device has no typed input files. "
                "Upload its input files with a type first."
            ),
        )

    jobs = await generation_runner.create_output_jobs(
        db, payload.device_id, payload.outputs
    )
    runnable = [str(j.id) for j in jobs if j.status == "pending"]
    if runnable:
        logger.info("Scheduling outputs %s for device %s", runnable, payload.device_id)
        _schedule(generation_runner.run_outputs(runnable))

    return GenerateOutputsResponse(
        jobs=[
            OutputJobOut(
                job_id=str(j.id), output_type=j.output_type or "", status=j.status
            )
            for j in jobs
        ]
    )


def _log_generation_task_result(task: asyncio.Task) -> None:
    try:
        task.result()
    except Exception:
        logger.exception("Background document generation task failed")


def _draft_summary(job: GeneratedDocument) -> dict | None:
    if not job.result_drafts:
        return None
    try:
        return summarize([SectionDraft(**d) for d in job.result_drafts])
    except Exception:
        logger.warning("Could not summarize drafts of job %s", job.id)
        return None


@documents_router.get("/{job_id}", response_model=DocumentStatusOut)
async def get_document_status(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_active_user),
):
    job = await generation_service.get_job(db, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    result = None
    if job.result_sections:
        result = [
            SectionOut(name=name, content=content)
            for name, content in job.result_sections.items()
        ]

    return DocumentStatusOut(
        job_id=str(job.id),
        status=job.status,
        progress=job.progress_pct,
        current_section=job.current_section,
        result=result,
        error_message=job.error_message,
        output_type=job.output_type,
        summary=_draft_summary(job),
    )


@documents_router.get("/{job_id}/download")
async def download_document(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_active_user),
):
    job = await generation_service.get_job(db, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.status != "completed":
        raise HTTPException(
            status_code=409,
            detail=f"Document is not ready for download (status: {job.status})",
        )

    if not job.file_path:
        raise HTTPException(status_code=404, detail="Document file not found")

    file_path = Path(job.file_path)
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Document file not found")

    return FileResponse(
        str(file_path),
        filename=file_path.name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@documents_router.get("/history/{device_id}", response_model=list[DocumentHistoryOut])
async def get_document_history(
    device_id: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_active_user),
):
    try:
        device_uuid = uuid.UUID(device_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid device ID")

    device_exists = await db.scalar(select(Device.id).where(Device.id == device_uuid))
    if device_exists is None:
        raise HTTPException(status_code=404, detail="Device not found")

    result = await db.execute(
        select(GeneratedDocument)
        .where(GeneratedDocument.device_id == device_uuid)
        .order_by(GeneratedDocument.version.desc())
    )
    jobs = result.scalars().all()

    return [
        DocumentHistoryOut(
            job_id=str(job.id),
            version=job.version,
            status=job.status,
            created_at=job.created_at.isoformat() if job.created_at else None,
            completed_at=job.completed_at.isoformat() if job.completed_at else None,
            output_type=job.output_type,
        )
        for job in jobs
    ]
