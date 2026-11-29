import uuid
from datetime import datetime

from core.database import Base
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column


class GeneratedDocument(Base):
    __tablename__ = "generated_documents"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    device_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("devices.id", ondelete="CASCADE"), nullable=False
    )
    reference_doc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reference_documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Explicit input binding (see db/migrations/versions/
    # 0012_generation_job_device_document.py): nullable at the DB level for
    # pre-migration rows, but required by GenerateRequest going forward - no
    # job created after this migration should have this unset.
    device_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("device_documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    device_document_hash: Mapped[str] = mapped_column(String(64), nullable=True)
    reference_doc_hash: Mapped[str] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), default="pending"
    )  # pending, processing, completed, failed, not_implemented
    progress_pct: Mapped[int] = mapped_column(Integer, default=0)
    current_section: Mapped[str] = mapped_column(String(255), nullable=True)
    result_sections: Mapped[dict] = mapped_column(JSONB, nullable=True)
    file_path: Mapped[str] = mapped_column(Text, nullable=True)
    generation_log: Mapped[str] = mapped_column(Text, nullable=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Which output this job produced: "srs", "sad" or "sdlc" (migration 0014).
    # NULL for jobs created by the older Reference-editing path.
    output_type: Mapped[str] = mapped_column(String(20), nullable=True)
    # Full section drafts of a generated SRS: a list of SectionDraft dicts
    # (statements with labels, evidence chunk ids and review flags).
    result_drafts: Mapped[list] = mapped_column(JSONB, nullable=True)
