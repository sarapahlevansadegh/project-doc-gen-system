"""Tests for removing a single input file of a device."""
from __future__ import annotations

import pytest
from api.routes.device_files import delete_device_document
from fastapi import HTTPException
from models.device import Device
from models.device_document import DeviceDocument, DeviceDocumentSection
from models.document_chunk import DocumentChunk
from sqlalchemy import func, select


async def _document(db_session, device, storage_path, input_type="gui_input"):
    doc = DeviceDocument(
        device_id=device.id,
        filename="Input-GUI_VL8.docx",
        storage_path=str(storage_path),
        file_size=1,
        input_type=input_type,
    )
    db_session.add(doc)
    await db_session.flush()

    section = DeviceDocumentSection(
        document_id=doc.id,
        section_name="Home page",
        section_type="text",
        content="Start Treatment Button",
    )
    db_session.add(section)
    await db_session.flush()

    db_session.add(
        DocumentChunk(
            section_id=section.id,
            device_document_id=doc.id,
            chunk_text="Start Treatment Button",
            chunk_index=0,
        )
    )
    await db_session.flush()
    return doc


async def _count(db_session, model, column, value) -> int:
    return await db_session.scalar(
        select(func.count()).select_from(model).where(column == value)
    )


async def test_removes_one_file_with_its_sections_and_chunks(db_session, tmp_path):
    device = Device(name="VL8", model="VL8")
    db_session.add(device)
    await db_session.flush()

    stored = tmp_path / "a.docx"
    stored.write_text("x")
    first = await _document(db_session, device, stored)
    second = await _document(db_session, device, tmp_path / "b.docx")

    await delete_device_document(first.id, db=db_session, _=None)

    assert await _count(db_session, DeviceDocument, DeviceDocument.id, first.id) == 0
    assert await _count(db_session, DeviceDocumentSection, DeviceDocumentSection.document_id, first.id) == 0
    assert await _count(db_session, DocumentChunk, DocumentChunk.device_document_id, first.id) == 0
    assert not stored.exists()

    # The other file of the same device is untouched.
    assert await _count(db_session, DeviceDocument, DeviceDocument.id, second.id) == 1
    assert await _count(db_session, DocumentChunk, DocumentChunk.device_document_id, second.id) == 1


async def test_stored_file_is_kept_when_another_row_uses_it(db_session, tmp_path):
    device = Device(name="VL8", model="VL8")
    db_session.add(device)
    await db_session.flush()

    shared = tmp_path / "shared.docx"
    shared.write_text("x")
    first = await _document(db_session, device, shared)
    await _document(db_session, device, shared)

    await delete_device_document(first.id, db=db_session, _=None)

    assert shared.exists()


async def test_unknown_file_returns_404(db_session):
    import uuid

    with pytest.raises(HTTPException) as caught:
        await delete_device_document(uuid.uuid4(), db=db_session, _=None)

    assert caught.value.status_code == 404
