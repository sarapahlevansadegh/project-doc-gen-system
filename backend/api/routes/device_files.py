"""Remove a single input file from a device."""
from __future__ import annotations

import logging
import uuid
from pathlib import Path

from api.deps import get_db, require_role
from fastapi import APIRouter, Depends, HTTPException, Response
from models.device_document import DeviceDocument
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

device_files_router = APIRouter(prefix="/devices", tags=["devices"])


@device_files_router.delete(
    "/documents/{document_id}", status_code=204, response_class=Response
)
async def delete_device_document(
    document_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role("admin", "engineer")),
):
    """Delete one uploaded file of a device.

    Its sections and chunks are removed by the database (ON DELETE CASCADE).
    Generation jobs that used the file keep their result; the link to the
    file is cleared (ON DELETE SET NULL).
    """
    row = (
        await db.execute(
            select(DeviceDocument.id, DeviceDocument.storage_path).where(
                DeviceDocument.id == document_id
            )
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Device document not found")

    storage_path = row.storage_path

    await db.execute(delete(DeviceDocument).where(DeviceDocument.id == document_id))
    await db.commit()

    # Remove the stored file too, unless another row still points at it.
    still_used = await db.scalar(
        select(func.count())
        .select_from(DeviceDocument)
        .where(DeviceDocument.storage_path == storage_path)
    )
    if not still_used:
        try:
            path = Path(storage_path)
            if path.is_file():
                path.unlink()
        except OSError:
            logger.warning("Could not remove stored file %s", storage_path)

    return Response(status_code=204)
