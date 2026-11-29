"""Checks the label and evidence of generated SRS statements.

Pure code, no LLM. A statement that claims more than its evidence shows is
not dropped: it is downgraded to a proposal and flagged needs_review, so
unknown information is never presented as a fact. Two kinds of claim are
checked against the cited chunks: numbers, and names (button, widget, page
or class names such as "Power Slider" or "Class B"). The document body
keeps only statements that are not proposals; proposals go to an appendix
until an engineer approves them.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from schemas.srs import Statement, StatementLabel
from services.conflict_service import extract_number_tokens


_TERM_PATTERNS = (
    re.compile(r"\b(?:[A-Z][a-z0-9]+){2,}\b"),                 # CamelCase
    re.compile(r"\b[A-Z][A-Za-z0-9/&-]*(?:\s+[A-Z][A-Za-z0-9/&-]*)+\b"),  # Title Case phrase
    re.compile(r"\b[A-Z]{4,}\b"),                              # STANDBY
    re.compile(r"\bClass\s+[ABC]\b"),                          # software item class
)


def _squash(text: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", text.lower())


_LEADING_WORDS = frozenset({
    "the", "a", "an", "this", "that", "these", "those", "each", "every", "all",
    "if", "when", "after", "before", "in", "on", "for", "to", "of", "and", "or",
})


def _strip_leading_words(phrase: str) -> str:
    """"The Duty Cycle" -> "Duty Cycle": a capital letter at sentence start is not a name."""
    words = phrase.split()
    while words and words[0].lower() in _LEADING_WORDS:
        words.pop(0)
    return " ".join(words) if len(words) >= 2 else ""


def _unsupported_terms(text: str, evidence: Iterable[str]) -> list[str]:
    haystack = _squash(" ".join(evidence))
    found: dict[str, str] = {}
    for i, pattern in enumerate(_TERM_PATTERNS):
        for m in pattern.finditer(text):
            term = _strip_leading_words(m.group(0)) if i == 1 else m.group(0)
            if term:
                found.setdefault(_squash(term), term)
    return sorted(t for key, t in found.items() if key and key not in haystack)


_STOP_WORDS = frozenset("""shall software device allow allows provide provides display displays include
includes support supports system user users page pages when with that this have been will must should
also each every their there from into during using used than then only such other same both more most
make makes made which where while does your upon about between within without least any all can may
one two three four five six seven eight nine ten the and for are not has its column value""".split())

MIN_QUOTE_CHARS = 12      # a shorter quote proves nothing, unless it carries the sentence's numbers
MIN_SHARED_WORDS = 2      # words the quote and the sentence must share


def _content_words(text: str) -> set[str]:
    """Meaningful words, cut to 5 letters so 'message' and 'messages' match."""
    return {
        w[:5] for w in re.findall(r"[a-z0-9]{4,}", text.lower()) if w not in _STOP_WORDS
    }


def _plain_numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text))


def _quote_in_chunk(quote: str, chunk: str) -> bool:
    """True when the quote is in the chunk, ignoring case, spacing and table bars.

    A table row can merge cells ("Threshold (EMG) Threshold(Pressure) | 150uv 90mmHg"),
    and a model then quotes "Threshold (EMG) | 150uv". So the words of the quote may also
    appear in order, close together: every word must be there, nothing out of order.
    """
    if _squash(quote) in _squash(chunk):
        return True
    want = re.findall(r"[a-z0-9]+", quote.lower())
    have = re.findall(r"[a-z0-9]+", chunk.lower())
    if len(want) < 2:
        return False
    window = len(want) * 2 + 2
    for start, word in enumerate(have):
        if word != want[0]:
            continue
        pos, last = 1, start
        for j in range(start + 1, min(len(have), start + window)):
            if have[j] == want[pos]:
                pos, last = pos + 1, j
                if pos == len(want):
                    return True
    return False


def _check_quote(statement: Statement, evidence: list[str]) -> str | None:
    """Reason the quote does not back the sentence, or None when it does.

    The quote must be copied from a cited chunk (so the model cannot cite a chunk it did
    not read) and must share words with the sentence (so it cannot cite an unrelated line,
    such as the header of an empty table). A table row such as "Trials | 5" is short, but
    when it carries every number of the sentence and one word of its name, that is proof.
    """
    quote = (statement.quote or "").strip()
    if not quote:
        return "no supporting quote from the cited chunks"
    if not any(_quote_in_chunk(quote, e) for e in evidence):
        return "supporting quote not found in the cited chunks"
    numbers = _plain_numbers(statement.text)
    carries_numbers = bool(numbers) and numbers <= _plain_numbers(quote)
    if len(_squash(quote)) < MIN_QUOTE_CHARS and not carries_numbers:
        return "supporting quote is too short to prove anything"
    shared = len(_content_words(quote) & _content_words(statement.text))
    wanted = 1 if carries_numbers else min(MIN_SHARED_WORDS, len(_content_words(statement.text)))
    if shared < wanted:
        return "supporting quote does not match the sentence"
    return None


_DEVICE_VALUE = re.compile(r"\bdefault(?:s|ed)?\b", re.IGNORECASE)


def _flag(statement: Statement, reason: str) -> Statement:
    return statement.model_copy(update={
        "label": StatementLabel.PROPOSAL,
        "needs_review": True,
        "review_reason": reason,
    })


def _unsupported_numbers(text: str, evidence: Iterable[str]) -> list[str]:
    allowed: set[str] = set()
    for item in evidence:
        allowed |= extract_number_tokens(item)
    return sorted(extract_number_tokens(text) - allowed)


def validate_statement(
    statement: Statement,
    chunks: Mapping[int, str],
    decisions: Mapping[str, str] | None = None,
    require_quote: bool = False,
) -> Statement:
    decisions = decisions or {}
    if not statement.text.strip():
        return _flag(statement, "empty statement")

    if statement.label is StatementLabel.INPUT:
        if not statement.chunk_ids:
            return _flag(statement, "claimed from input but cites no chunk")
        unknown = [c for c in statement.chunk_ids if c not in chunks]
        if unknown:
            return _flag(statement, f"cites unknown chunk ids {unknown}")
        if require_quote:
            why = _check_quote(statement, [chunks[c] for c in statement.chunk_ids])
            if why:
                return _flag(statement, why)
        bad = _unsupported_numbers(
            statement.text, (chunks[c] for c in statement.chunk_ids)
        )
        if bad:
            return _flag(statement, f"numbers not found in cited chunks: {', '.join(bad)}")
        names = _unsupported_terms(statement.text, (chunks[c] for c in statement.chunk_ids))
        if names:
            return _flag(statement, f"names not found in cited chunks: {', '.join(names)}")
        return statement

    if statement.label is StatementLabel.DECISION:
        value = decisions.get(statement.decision_key or "")
        if value is None:
            return _flag(statement, "cites an engineer decision that does not exist")
        bad = _unsupported_numbers(statement.text, [value])
        if bad:
            return _flag(statement, f"numbers not in the decision: {', '.join(bad)}")
        names = _unsupported_terms(statement.text, [value])
        if names:
            return _flag(statement, f"names not in the decision: {', '.join(names)}")
        return statement

    if statement.label is StatementLabel.GENERAL_RULE:
        # Ranges, defaults and other values belong to one device. They come from an input
        # chunk or an engineer decision, never from a "rule that fits any device".
        if extract_number_tokens(statement.text) or _DEVICE_VALUE.search(statement.text):
            return _flag(
                statement,
                "a general rule cannot hold device values (numbers or defaults); "
                "cite an input chunk or an engineer decision",
            )
        return statement

    # PROPOSAL: always waits for an engineer.
    return statement.model_copy(update={
        "needs_review": True,
        "review_reason": statement.review_reason or "proposal, needs engineer approval",
    })


def validate_statements(
    statements: list[Statement],
    chunks: Mapping[int, str],
    decisions: Mapping[str, str] | None = None,
    require_quote: bool = False,
) -> list[Statement]:
    return [validate_statement(s, chunks, decisions, require_quote) for s in statements]
