"""Word (.docx) export of a generated SRS draft.

Pure code: no LLM, no database. The body keeps only statements that are not
proposals (see services/srs_validator.py). Everything that still needs an
engineer - proposals, statements flagged needs_review, sections without
usable output - is listed in Appendix A with the reason, so a draft is never
mistaken for an approved document.
"""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.shared import Pt, RGBColor
from schemas.srs import SectionDraft, Statement, StatementLabel

_FONT = "Arial"
_GRAY = RGBColor(0x6B, 0x72, 0x80)
_DRAFT_NOTICE = (
    "DRAFT - generated automatically from the device input files. "
    "This document is not approved: every item must be reviewed by an engineer."
)


def _run(paragraph, text: str, *, size: float | None = None,
         italic: bool = False, color: RGBColor | None = None):
    run = paragraph.add_run(text)
    run.font.name = _FONT
    run.italic = italic
    if size is not None:
        run.font.size = Pt(size)
    if color is not None:
        run.font.color.rgb = color
    return run


def _in_body(statement: Statement) -> bool:
    return statement.label is not StatementLabel.PROPOSAL


def _needs_attention(statement: Statement) -> bool:
    return statement.label is StatementLabel.PROPOSAL or statement.needs_review


def build_srs_docx(
    drafts: list[SectionDraft],
    device_name: str,
    output_path: Path,
    show_sources: bool = True,
) -> Path:
    """Write the draft to ``output_path`` and return the path."""
    doc = Document()

    doc.add_heading("Software Requirements", level=0)
    _run(doc.add_paragraph(), f"Device: {device_name}")
    _run(doc.add_paragraph(), _DRAFT_NOTICE, italic=True, color=_GRAY)

    attention = [
        (d, s) for d in drafts for s in d.statements if _needs_attention(s)
    ]
    statements = sum(len(d.statements) for d in drafts)
    needs_input = sum(1 for d in drafts if d.status == "needs_input")
    _run(
        doc.add_paragraph(),
        f"{len(drafts)} sections, {statements} statements, "
        f"{len(attention)} items waiting for engineer review, "
        f"{needs_input} sections need engineer input.",
        size=9,
        color=_GRAY,
    )

    for draft in drafts:
        doc.add_heading(f"{draft.section_id}. {draft.title}", level=1)
        body = [s for s in draft.statements if _in_body(s)]

        if draft.status == "needs_input" or not body:
            _run(
                doc.add_paragraph(),
                "Engineer input is required for this section (see Appendix A).",
                italic=True,
                color=_GRAY,
            )

        for statement in body:
            paragraph = doc.add_paragraph(style="List Bullet")
            _run(paragraph, statement.text)
            if show_sources and statement.chunk_ids:
                ids = ", ".join(f"C{i}" for i in statement.chunk_ids)
                _run(paragraph, f" [{ids}]", size=8, color=_GRAY)
            if statement.needs_review:
                _run(paragraph, " (review)", size=8, italic=True, color=_GRAY)

    doc.add_heading("Appendix A. Items waiting for engineer review", level=1)
    if not attention:
        _run(doc.add_paragraph(), "None.")
    else:
        table = doc.add_table(rows=1, cols=3)
        table.style = "Table Grid"
        for cell, title in zip(table.rows[0].cells, ("Section", "Statement", "Reason")):
            cell.text = ""
            _run(cell.paragraphs[0], title).bold = True
        for draft, statement in attention:
            cells = table.add_row().cells
            cells[0].text = draft.section_id
            cells[1].text = statement.text
            cells[2].text = statement.review_reason or statement.label.value

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path
