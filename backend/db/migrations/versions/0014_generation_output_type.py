"""Add output_type and result_drafts to generated_documents (SRS / SAD / SDLC jobs).

Revision ID: 0014_generation_output_type
Revises: 0013_device_document_input_type
Create Date: 2026-11-14

A job can now produce one of the three outputs (srs, sad, sdlc).
``output_type`` records which one; it stays NULL for jobs created by the
older Reference-editing path. ``result_drafts`` keeps the structured SRS
draft (statements, labels, evidence chunk ids, review flags) so the Word
file and the UI summary can be rebuilt from it. Both columns are nullable.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0014_generation_output_type"
down_revision: Union[str, None] = "0013_device_document_input_type"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "generated_documents",
        sa.Column("output_type", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "generated_documents",
        sa.Column(
            "result_drafts",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("generated_documents", "result_drafts")
    op.drop_column("generated_documents", "output_type")
