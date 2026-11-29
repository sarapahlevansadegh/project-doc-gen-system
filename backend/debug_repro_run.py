"""Controlled reproduction run for the paragraph-duplication investigation.

Read-only with respect to existing data: calls generate_final_document()
directly (bypassing generation_service.create_job entirely), so this run
creates NO row in generated_documents and touches NO previous job. Output
goes to a separate directory, never /app/generated_docs, and the
reference/device files on disk are only ever read, never written.

This is for OBSERVING the error path, not for proving what happened in
job 259eb505-9c50-4e7a-801b-13cabf78e2e7 specifically - that job predates
this logging and its exact LLM call cannot be replayed.

Usage (inside the backend container):
    DOCGEN_DEBUG_DUPLICATION_LOG=1 python3 backend/debug_repro_run.py \
        <reference_doc_id> <device_document_id>

Fill in the two IDs from:
  - reference_doc_id: 0083a7ee-eddf-4406-9a7f-40dd2a52358c (confirmed)
  - device_document_id: from the query that finds what was most recently
    uploaded for this job's device_id as of its created_at (see chat).
"""
from __future__ import annotations

import asyncio
import logging
import sys
import uuid
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

from core.database import AsyncSessionLocal  # noqa: E402
from models.template import ReferenceDocument  # noqa: E402
from services.document_generator import generate_final_document  # noqa: E402

DEBUG_OUTPUT_DIR = Path("/tmp/debug_repro_output")


async def main(reference_doc_id: str, device_document_id: str) -> None:
    DEBUG_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    async with AsyncSessionLocal() as db:
        reference_doc = await db.get(ReferenceDocument, uuid.UUID(reference_doc_id))
        if reference_doc is None:
            print(f"Reference document {reference_doc_id} not found.", file=sys.stderr)
            return

        result = await generate_final_document(
            db,
            reference_doc,
            uuid.UUID(device_document_id),
            output_dir=DEBUG_OUTPUT_DIR,
        )
        # Explicitly NOT committing any job/document row - this run's only
        # side effect is the file at output_path below.
        await db.rollback()

    print()
    print(f"Trial output written to: {result['output_path']}")
    print("(this file is new; nothing in generated_documents was touched)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    asyncio.run(main(sys.argv[1], sys.argv[2]))
