"""Section-by-section SRS draft generation.

Pure code around an LLM object that has
``generate(prompt, max_tokens, temperature) -> str`` (agent.llm.LLMClient
fits, and tests pass a fake). Database access lives in srs_inputs.py.

For each section recipe the generator gives the model the device's input
chunks (numbered, so it can cite them) and the engineer decisions, asks for
a JSON list of labelled statements, and runs the result through
srs_validator so a claim without evidence becomes a flagged proposal.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from schemas.srs import SectionDraft, Statement, StatementLabel
from services.srs_recipes import FIXED_TEXT, SectionRecipe, recipes_for_device
from services.srs_validator import validate_statements

# Input budget per section (characters). Lower it (env DOCGEN_SRS_MAX_CHARS) for providers
# with a small tokens-per-minute limit; chunks that do not fit are reported, not hidden.
MAX_INPUT_CHARS = int(os.environ.get("DOCGEN_SRS_MAX_CHARS", "60000"))
# Output budget per section. Lower it (env DOCGEN_SRS_MAX_TOKENS) on a small provider balance.
MAX_TOKENS = int(os.environ.get("DOCGEN_SRS_MAX_TOKENS", "8000"))
# Sampling temperature. 0 is best for exact extraction; some newer models want their default.
TEMPERATURE = float(os.environ.get("DOCGEN_SRS_TEMPERATURE", "0.0"))
ATTEMPTS = 2
# Prompt caching (Anthropic only): the rules, decisions and ALL input chunks go first and are
# identical for every section, so after the first section they are read from the cache at a
# fraction of the normal input price. Set DOCGEN_PROMPT_CACHE=0 to turn it off (for example if
# a gateway rejects cache_control). CACHE_MAX_CHARS caps the shared chunk block.
PROMPT_CACHE = os.environ.get("DOCGEN_PROMPT_CACHE", "1") != "0"
CACHE_MAX_CHARS = int(os.environ.get("DOCGEN_SRS_CACHE_MAX_CHARS", "80000"))
_CANONICAL_TYPE_ORDER = ("concept", "gui_input", "driver_input", "hardware_design")
RETRY_REASON_PREFIX = "model output could not be read"
# Every "input" sentence must carry a quote copied from a cited chunk (see srs_validator).
REQUIRE_QUOTES = os.environ.get("DOCGEN_SRS_REQUIRE_QUOTES", "1") != "0"


class TextGenerator(Protocol):
    def generate(self, prompt: str, max_tokens: int = ..., temperature: float = ...) -> str: ...


@dataclass(frozen=True)
class InputChunk:
    id: int
    input_type: str
    section_name: str | None
    text: str


def load_decisions_file(path) -> dict[str, str]:
    """Read {"decisions": {key: value}} written by the engineer's decisions."""
    from pathlib import Path

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in data["decisions"].items()}


def _format_chunks(chunks: list[InputChunk]) -> str:
    parts = []
    for c in chunks:
        where = f"{c.input_type} / {c.section_name}" if c.section_name else c.input_type
        parts.append(f"[C{c.id}] ({where})\n{c.text}")
    return "\n\n".join(parts)


_RULES = """Rules:
- Use only facts found in the INPUT CHUNKS or in the ENGINEER DECISIONS below. Never use outside knowledge about this device.
- Write short, testable sentences ("The software shall ..." or "Capability to ...").
- Return ONLY a JSON array. Each item: {"text": string, "label": "input" | "decision" | "general_rule" | "proposal", "chunk_ids": [integer], "decision_key": string or null, "quote": string or null}
- label "input": cite every chunk id the sentence relies on (the number after C, written as a plain integer such as 553, never C553). Every number in the sentence must appear in a cited chunk. Also give "quote": the exact words, copied letter for letter from one cited chunk (10 to 200 characters), that state the fact. A quote that is not in the chunk, or that is only a table header or a title, rejects the sentence.
- label "decision": when an engineer decision answers the point, cite its key and use its value. Engineer decisions override the chunks.
- label "general_rule": only for sentences that fit any device and contain no numbers. Ranges, default values, error messages and platform details (language, compiler, operating system, hardware) belong to one device: never label them general_rule and never invent them.
- label "proposal": for anything that seems needed but the inputs do not say. Never state it as a fact.
- Do not introduce names of buttons, widgets, pages, files, classes or software items that do not appear in the chunks. Do not state a software item class (Class A, B or C) unless a chunk does.
- Do not number the sentences. For tables write one sentence per row: "Column: value; Column: value".
- A table in the chunks that has a header but no data rows says nothing: do not write sentences from it.
- If the inputs say nothing useful for this section, return []."""


def build_prompt(
    recipe: SectionRecipe, chunks: list[InputChunk], decisions: dict[str, str]
) -> str:
    decision_lines = "\n".join(f"- {k}: {v}" for k, v in decisions.items()) or "(none)"
    return f"""You write one section of a Software Requirements Specification (SRS) for a medical device.

Section: {recipe.id} {recipe.title}
Form: {recipe.form}
Style: {recipe.guidance}

{_RULES}

ENGINEER DECISIONS:
{decision_lines}

INPUT CHUNKS:
{_format_chunks(chunks)}
"""


def _canonical_chunks(chunks: list[InputChunk], max_chars: int) -> list[InputChunk]:
    """All typed chunks in one fixed order, so the cached prefix is identical for every section."""
    order = {t: i for i, t in enumerate(_CANONICAL_TYPE_ORDER)}
    ordered = sorted(chunks, key=lambda c: (order.get(c.input_type, len(order)), c.id))
    out: list[InputChunk] = []
    used = 0
    for c in ordered:
        if used + len(c.text) > max_chars and out:
            break
        out.append(c)
        used += len(c.text)
    return out


def build_cached_prompt(
    recipe: SectionRecipe,
    chunks: list[InputChunk],
    decisions: dict[str, str],
    max_chars: int = CACHE_MAX_CHARS,
) -> tuple[str, str]:
    """Return (prefix, suffix). The prefix is the same for every section of one device
    (rules, decisions, all chunks); only the suffix names the section."""
    decision_lines = "\n".join(f"- {k}: {v}" for k, v in decisions.items()) or "(none)"
    prefix = f"""You write one section of a Software Requirements Specification (SRS) for a medical device. The section is named at the end of this message.

{_RULES}

ENGINEER DECISIONS:
{decision_lines}

INPUT CHUNKS:
{_format_chunks(_canonical_chunks(chunks, max_chars))}
"""
    types = ", ".join(recipe.input_types) or "(none)"
    suffix = f"""
Now write this section.
Section: {recipe.id} {recipe.title}
Form: {recipe.form}
Style: {recipe.guidance}
Use only chunks whose input type is one of: {types}. A statement that cites a chunk of another type is rejected.
Return ONLY the JSON array.
"""
    return prefix, suffix


_CHUNK_IDS = re.compile(r'("chunk_ids"\s*:\s*\[)([^\]]*)(\])')


def _plain_chunk_ids(text: str) -> str:
    """Turn [C553, C9] into [553, 9]: some models copy the C from the chunk label."""
    return _CHUNK_IDS.sub(
        lambda m: m.group(1) + re.sub(r"\bC(\d+)\b", r"\1", m.group(2)) + m.group(3), text
    )


def parse_statements(raw: str) -> list[Statement]:
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()  # reasoning models
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    text = _plain_chunk_ids(text)
    try:
        data = json.loads(text)
    except ValueError:
        # the model may add a sentence before or after the array
        start, end = text.find("["), text.rfind("]")
        if start == -1 or end <= start:
            raise
        data = json.loads(text[start : end + 1])
    if isinstance(data, dict):
        data = data.get("statements", [])
    if not isinstance(data, list):
        raise ValueError("expected a JSON array of statements")
    out: list[Statement] = []
    for item in data:
        label = item.get("label")
        valid = label in {m.value for m in StatementLabel}
        out.append(Statement(
            text=str(item.get("text", "")),
            label=StatementLabel(label) if valid else StatementLabel.PROPOSAL,
            chunk_ids=[int(c) for c in item.get("chunk_ids") or []],
            decision_key=item.get("decision_key"),
            quote=(str(item["quote"]) if item.get("quote") else None),
            needs_review=not valid,
            review_reason=None if valid else f"unknown label {label!r}",
        ))
    return out


def salvage_statements(raw: str) -> list[Statement]:
    """Statements that are complete in a reply cut off in the middle of the JSON array.

    A long section can reach the output limit. The finished items before the cut are still
    good, so they are kept instead of paying for the whole section again.
    """
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    start = text.find("[")
    if start == -1:
        return []
    text = _plain_chunk_ids(text)
    decoder = json.JSONDecoder()
    items: list[dict] = []
    pos = start + 1
    while True:
        while pos < len(text) and text[pos] in " \t\r\n,":
            pos += 1
        if pos >= len(text) or text[pos] != "{":
            break
        try:
            item, pos = decoder.raw_decode(text, pos)
        except ValueError:
            break
        if isinstance(item, dict):
            items.append(item)
    try:
        return parse_statements(json.dumps(items))
    except (ValueError, TypeError, AttributeError):
        return []


def _needs_input(recipe: SectionRecipe, reason: str) -> SectionDraft:
    return SectionDraft(
        section_id=recipe.id,
        title=recipe.title,
        status="needs_input",
        statements=[Statement(
            text="No usable input for this section. Engineer input is required.",
            label=StatementLabel.PROPOSAL,
            needs_review=True,
            review_reason=reason,
        )],
    )


def _is_table(text: str) -> bool:
    return sum(1 for line in text.splitlines() if line.lstrip().startswith("|")) >= 2


def _select_chunks(
    recipe: SectionRecipe, chunks: list[InputChunk], max_chars: int
) -> tuple[list[InputChunk], int]:
    """Pick the chunks of the recipe's input types that fit the character budget.

    Everything fits in the normal case. When it does not, table chunks go first, because
    ranges, defaults and error messages live in tables and a cut from the end of the
    document used to drop exactly those. The kept chunks stay in reading order.
    """
    order = {t: i for i, t in enumerate(recipe.input_types)}
    relevant = sorted(
        (c for c in chunks if c.input_type in order),
        key=lambda c: (order[c.input_type], c.id),
    )
    if sum(len(c.text) for c in relevant) <= max_chars:
        return relevant, 0
    by_priority = sorted(relevant, key=lambda c: not _is_table(c.text))   # stable
    keep: set[int] = set()
    used = 0
    for c in by_priority:
        if used + len(c.text) > max_chars and keep:
            continue          # too big for what is left; a smaller chunk may still fit
        keep.add(c.id)
        used += len(c.text)
    selected = [c for c in relevant if c.id in keep]
    return selected, len(relevant) - len(selected)


def generate_section(
    recipe: SectionRecipe,
    chunks: list[InputChunk],
    decisions: dict[str, str],
    llm: TextGenerator,
    max_chars: int = MAX_INPUT_CHARS,
) -> SectionDraft:
    if recipe.mode == FIXED_TEXT:
        return SectionDraft(
            section_id=recipe.id,
            title=recipe.title,
            statements=[Statement(text=recipe.fixed_text or "",
                                  label=StatementLabel.GENERAL_RULE)],
        )

    selected, skipped = _select_chunks(recipe, chunks, max_chars)
    if not selected:
        return _needs_input(recipe, "no input chunks of the required types")

    cached = None
    if PROMPT_CACHE and callable(getattr(llm, "generate_cached", None)):
        cached = build_cached_prompt(recipe, chunks, decisions)
    prompt = "" if cached else build_prompt(recipe, selected, decisions)
    statements: list[Statement] | None = None
    last_error = ""
    for _ in range(ATTEMPTS):
        if cached:
            raw = llm.generate_cached(cached[0], cached[1], MAX_TOKENS, TEMPERATURE)
        else:
            raw = llm.generate(prompt, MAX_TOKENS, TEMPERATURE)
        try:
            statements = parse_statements(raw)
            break
        except (ValueError, TypeError, AttributeError) as exc:   # JSON or shape errors
            start = " ".join(raw.split())[:200]
            last_error = f"{exc}; reply began: {start!r}; reply length {len(raw)}"
    cut_off = False
    if statements is None:
        statements = salvage_statements(raw)
        if not statements:
            return _needs_input(recipe, f"model output could not be read: {last_error}")
        cut_off = True
    if not statements:
        return _needs_input(recipe, "the inputs say nothing for this section")

    statements = validate_statements(
        statements, {c.id: c.text for c in selected}, decisions, require_quote=REQUIRE_QUOTES
    )
    if cut_off:
        statements.append(Statement(
            text=f"The model reply was cut off; only {len(statements)} complete sentence(s) "
                 "were recovered. This section is incomplete.",
            label=StatementLabel.PROPOSAL,
            needs_review=True,
            review_reason="output truncated",
        ))
    if skipped:
        statements.append(Statement(
            text=f"{skipped} input chunk(s) did not fit and were not used. "
                 "This section may be incomplete.",
            label=StatementLabel.PROPOSAL,
            needs_review=True,
            review_reason="input truncated",
        ))
    return SectionDraft(section_id=recipe.id, title=recipe.title, statements=statements)


def is_finished(draft: SectionDraft) -> bool:
    """A saved section can be reused on resume unless the model reply was unreadable."""
    if draft.status != "needs_input":
        return True
    reasons = [s.review_reason or "" for s in draft.statements]
    return not any(r.startswith(RETRY_REASON_PREFIX) for r in reasons)


def generate_srs_from_chunks(
    chunks: list[InputChunk],
    llm: TextGenerator,
    decisions: dict[str, str] | None = None,
    include_optional: bool = False,
    max_chars: int = MAX_INPUT_CHARS,
    done: dict[str, SectionDraft] | None = None,
    on_section: Callable[[SectionDraft], None] | None = None,
    only: set[str] | None = None,
) -> list[SectionDraft]:
    """Generate every section in order.

    `done` holds sections saved by an earlier run; finished ones are reused and not sent to
    the model again. `on_section` is called after each newly generated section so the caller
    can save progress (a timeout later in the run then loses nothing). `only` limits the run
    to those section ids (for a cheap test of a few sections).
    """
    decisions = decisions or {}
    done = done or {}
    available = {c.input_type for c in chunks}
    drafts: list[SectionDraft] = []
    for r in recipes_for_device(available, include_optional):
        if only is not None and r.id not in only:
            continue
        saved = done.get(r.id)
        if saved is not None and is_finished(saved):
            drafts.append(saved)
            continue
        draft = generate_section(r, chunks, decisions, llm, max_chars)
        drafts.append(draft)
        if on_section is not None:
            on_section(draft)
    return drafts


def summarize(drafts: list[SectionDraft]) -> dict:
    labels: Counter[str] = Counter()
    review = 0
    for d in drafts:
        for s in d.statements:
            labels[s.label.value] += 1
            review += s.needs_review
    return {
        "sections": len(drafts),
        "sections_needing_input": sum(d.status == "needs_input" for d in drafts),
        "statements": sum(labels.values()),
        "by_label": dict(labels),
        "needs_review": review,
    }
