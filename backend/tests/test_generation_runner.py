"""Tests for services/generation_runner.py (fake model, real test database)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from config import settings
from models.device import Device
from models.device_document import DeviceDocument, DeviceDocumentSection
from models.document import GeneratedDocument
from models.document_chunk import DocumentChunk
from services import generation_runner as runner
from services.srs_recipes import recipes_for_device


class _SessionContext:
    """Lets run_outputs use the test's own session (rolled back after the test)."""

    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False


def _factory(session):
    return lambda: _SessionContext(session)


async def _device_with_concept_chunk(db_session):
    device = Device(name="VL8 demo", model="VL8")
    db_session.add(device)
    await db_session.flush()

    doc = DeviceDocument(
        device_id=device.id,
        filename="concept.docx",
        storage_path="concept.docx",
        file_size=1,
        input_type="concept",
    )
    db_session.add(doc)
    await db_session.flush()

    section = DeviceDocumentSection(
        document_id=doc.id,
        section_name="Specifications",
        section_type="text",
        content="Laser Class: IV Class",
    )
    db_session.add(section)
    await db_session.flush()

    chunk = DocumentChunk(
        section_id=section.id,
        device_document_id=doc.id,
        chunk_text="Laser Class: IV Class",
        chunk_index=0,
    )
    db_session.add(chunk)
    await db_session.flush()
    return device, chunk


def test_normalize_outputs_orders_and_deduplicates():
    assert runner.normalize_outputs(["sdlc", "srs", "srs"]) == ["srs", "sdlc"]


def test_normalize_outputs_rejects_unknown_type():
    with pytest.raises(ValueError):
        runner.normalize_outputs(["srs", "poster"])


async def test_create_jobs_rejects_empty_selection(db_session):
    device, _ = await _device_with_concept_chunk(db_session)

    with pytest.raises(ValueError):
        await runner.create_output_jobs(db_session, device.id, [])


async def test_jobs_are_created_in_generation_order(db_session):
    device, _ = await _device_with_concept_chunk(db_session)

    jobs = await runner.create_output_jobs(db_session, device.id, ["sdlc", "srs", "sad"])

    assert [j.output_type for j in jobs] == ["srs", "sad", "sdlc"]
    assert [j.status for j in jobs] == ["pending", "not_implemented", "not_implemented"]
    assert [j.version for j in jobs] == sorted(j.version for j in jobs)


async def test_srs_job_completes_and_other_outputs_stay_not_implemented(
    db_session, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "generated_docs_path", str(tmp_path))
    device, chunk = await _device_with_concept_chunk(db_session)
    jobs = await runner.create_output_jobs(db_session, device.id, ["srs", "sad"])

    reply = json.dumps(
        [{"text": "Class IV laser.", "label": "input", "chunk_ids": [chunk.id]}]
    )
    await runner.run_outputs(
        [str(jobs[0].id)],
        generate_fn=lambda prompt, max_tokens, temperature: reply,
        db_factory=_factory(db_session),
    )

    srs = await db_session.get(GeneratedDocument, jobs[0].id)
    await db_session.refresh(srs)
    assert srs.status == "completed"
    assert srs.progress_pct == 100
    assert Path(srs.file_path).is_file()
    assert len(srs.result_drafts) == len(recipes_for_device({"concept"}))
    assert srs.result_sections

    sad = await db_session.get(GeneratedDocument, jobs[1].id)
    assert sad.status == "not_implemented"
    assert sad.file_path is None


async def test_section_without_evidence_becomes_needs_input_not_a_failure(
    db_session, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "generated_docs_path", str(tmp_path))
    device, _ = await _device_with_concept_chunk(db_session)
    [job] = await runner.create_output_jobs(db_session, device.id, ["srs"])

    await runner.run_outputs(
        [str(job.id)],
        generate_fn=lambda prompt, max_tokens, temperature: "not json at all",
        db_factory=_factory(db_session),
    )

    await db_session.refresh(job)
    assert job.status == "completed"
    statuses = {d["status"] for d in job.result_drafts}
    assert "needs_input" in statuses


async def test_job_fails_when_the_model_keeps_erroring(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "generated_docs_path", str(tmp_path))
    device, _ = await _device_with_concept_chunk(db_session)
    [job] = await runner.create_output_jobs(db_session, device.id, ["srs"])

    def boom(prompt, max_tokens, temperature):
        raise RuntimeError("usage limit reached")

    await runner.run_outputs(
        [str(job.id)], generate_fn=boom, db_factory=_factory(db_session)
    )

    await db_session.refresh(job)
    assert job.status == "failed"
    assert "usage limit reached" in job.error_message
    assert job.file_path is None


async def test_device_without_chunks_fails_with_a_clear_message(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "generated_docs_path", str(tmp_path))
    device = Device(name="Empty", model="X")
    db_session.add(device)
    await db_session.flush()
    [job] = await runner.create_output_jobs(db_session, device.id, ["srs"])

    await runner.run_outputs(
        [str(job.id)],
        generate_fn=lambda prompt, max_tokens, temperature: "[]",
        db_factory=_factory(db_session),
    )

    await db_session.refresh(job)
    assert job.status == "failed"
    assert "no typed input files" in job.error_message
