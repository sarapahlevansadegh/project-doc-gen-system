"""Tests for the SRS Word export."""
from __future__ import annotations

from docx import Document
from schemas.srs import SectionDraft, Statement, StatementLabel
from services.srs_docx import build_srs_docx


def _drafts() -> list[SectionDraft]:
    return [
        SectionDraft(
            section_id="1",
            title="Software purposes",
            statements=[
                Statement(text="Class IV laser.", label=StatementLabel.INPUT, chunk_ids=[9]),
                Statement(
                    text="Maybe add a footswitch.",
                    label=StatementLabel.PROPOSAL,
                    needs_review=True,
                    review_reason="not in inputs",
                ),
            ],
        ),
        SectionDraft(
            section_id="6",
            title="Software-driven error messages",
            status="needs_input",
            statements=[
                Statement(
                    text="No usable output for this section. Engineer input is required.",
                    label=StatementLabel.PROPOSAL,
                    needs_review=True,
                    review_reason="model call failed: timeout",
                )
            ],
        ),
    ]


def _paragraph_text(doc) -> str:
    return "\n".join(p.text for p in doc.paragraphs)


def _table_text(doc) -> str:
    return " ".join(c.text for row in doc.tables[0].rows for c in row.cells)


def test_body_keeps_facts_and_appendix_keeps_proposals(tmp_path):
    path = build_srs_docx(_drafts(), "VL8-demo", tmp_path / "srs.docx")
    doc = Document(str(path))

    body = _paragraph_text(doc)
    assert "Class IV laser." in body
    assert "[C9]" in body
    assert "Maybe add a footswitch." not in body

    table = _table_text(doc)
    assert "Maybe add a footswitch." in table
    assert "not in inputs" in table


def test_needs_input_section_shows_a_notice(tmp_path):
    doc = Document(str(build_srs_docx(_drafts(), "VL8-demo", tmp_path / "srs.docx")))

    assert "6. Software-driven error messages" in _paragraph_text(doc)
    assert "Engineer input is required for this section" in _paragraph_text(doc)
    assert "model call failed: timeout" in _table_text(doc)


def test_draft_notice_and_device_name_are_present(tmp_path):
    doc = Document(str(build_srs_docx(_drafts(), "VL8-demo", tmp_path / "srs.docx")))

    body = _paragraph_text(doc)
    assert "Device: VL8-demo" in body
    assert "not approved" in body


def test_appendix_says_none_when_nothing_needs_review(tmp_path):
    drafts = [
        SectionDraft(
            section_id="1",
            title="Software purposes",
            statements=[
                Statement(text="Class IV laser.", label=StatementLabel.INPUT, chunk_ids=[9])
            ],
        )
    ]
    doc = Document(str(build_srs_docx(drafts, "X", tmp_path / "srs.docx")))

    assert not doc.tables
    assert "None." in _paragraph_text(doc)


def test_output_folder_is_created(tmp_path):
    path = build_srs_docx(_drafts(), "X", tmp_path / "nested" / "dir" / "srs.docx")

    assert path.is_file()
