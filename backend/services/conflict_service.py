"""Stage-2 conflict detection between the input files of one device.

Pure functions: no DB, no LLM. Pairing is by exact normalized key.

Specification entities in ontology_entities hold one free-text string
("Duty Cycle: Adjustable from 5% to 100% in 5% increments."), so a value
is compared by the set of numbers it contains (units converted, so
"8 W" equals "8000 mW"; "1K" is 1000; version strings are kept whole).
Short values without digits (e.g. "Continuous") are compared as text.
Anything else is skipped on purpose rather than guessed.

Two values are compatible when their number sets are equal or one is a
subset of the other ("up to 100" is compatible with "1 to 100").
detect_conflicts reports only disagreement between two different source
files. detect_same_file_conflicts is a separate function that reports
disagreement inside ONE source file, so cross-file reports stay unchanged.
This module never decides which value is right; callers mark the related
generated section as needs_review.

Known limit: keys must match after normalization. Facts stated under
different names (e.g. "Low Battery" vs "battery charge drops below 20%")
are not paired here; those are covered by engineer decisions.

This file is pure ASCII on purpose: every non-ASCII character is written
as a \\u escape so the file cannot be damaged by a wrong editor encoding.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations

from services.conflict_benchmark import ExtractedEntity

SPECIFICATION = "Specification"
UNKNOWN_SOURCE = "unknown"

# Same separators as document_diff_planner._specification_key.
_SPEC_KEY_SEPARATORS = (":", "=", "\u2013", "-")
_MIN_SPEC_KEY_WORDS = 2
# One-word keys are normally too generic ("Power"), except these parameters.
SINGLE_WORD_KEYS = frozenset({
    "frequency", "area", "dose", "wavelength", "threshold",
    "trials", "smoothing", "thickness",
})
_MAX_TEXT_LEN = 40

# Persian (U+06F0..U+06F9) and Arabic-Indic (U+0660..U+0669) digits -> 0-9.
_DIGITS = {
    **{0x06F0 + i: str(i) for i in range(10)},
    **{0x0660 + i: str(i) for i in range(10)},
}
# Arabic yeh -> Persian yeh, Arabic kaf -> Persian keheh,
# ZWNJ -> space, Arabic percent sign -> "%".
_CHAR_FIX = {0x064A: "\u06cc", 0x0643: "\u06a9", 0x200C: " ", 0x066A: "%"}

# Factor to the base unit (the dimension itself is not kept).
# \u00b0 = degree sign, \u00b5 / \u03bc = micro sign / Greek mu.
_UNIT_FACTORS = {
    "w": 1.0, "watt": 1.0, "watts": 1.0, "mw": 1e-3,
    "hz": 1.0, "khz": 1e3, "k": 1e3,
    "s": 1.0, "sec": 1.0, "ms": 1e-3, "min": 60.0,
    "v": 1.0, "mv": 1e-3, "uv": 1e-6, "\u00b5v": 1e-6, "\u03bcv": 1e-6,
    "%": 1.0, "\u00b0c": 1.0, "mmhg": 1.0,
    "cm2": 1.0, "j/cm2": 1.0,
}
_NUM = r"[-+]?\d+(?:\.\d+)?"
# \u00b2 = superscript two.
_UNIT_PAT = (
    r"(?:%|\u00b0\s?C|mmHg|kHz|Hz|mW|ms|min|mV|[\u00b5\u03bc]V|uV|sec|watts?|s|W|V|k|"
    r"J/cm[\u00b22]|cm[\u00b22])"
)
_TOKEN_RE = re.compile(
    r"(?P<ver>(?<![\w.])\d+(?:\.\d+){2,}(?!\w|\.\d))"
    r"|(?P<num>(?:(?<![\w.])[-+](?=\d))?\d+(?:\.\d+)?)"
    rf"(?:\s*(?P<unit>{_UNIT_PAT})(?![A-Za-z]))?",
    re.IGNORECASE,
)
_LIMIT_RE = re.compile(
    rf"\blimit\s+(?P<num>{_NUM})(?:\s*(?P<unit>{_UNIT_PAT})(?![A-Za-z]))?",
    re.IGNORECASE,
)
_KEY_PAREN_NUMBER_RE = re.compile(r"\(([^)]*\d[^)]*)\)\s*$")


@dataclass(frozen=True)
class Fact:
    key: str
    value: str
    source_file: str
    chunk_id: int | None = None
    raw: str = ""          # original entity value, used to link back to the DB


@dataclass(frozen=True)
class ParsedValue:
    kind: str              # "numbers" | "text"
    signature: tuple
    display: str


@dataclass
class Conflict:
    key: str
    facts: list[Fact] = field(default_factory=list)
    reason: str = ""

    @property
    def raw_values(self) -> tuple[str, ...]:
        return tuple(sorted({f.raw or f.value for f in self.facts}))


def _clean(text: str) -> str:
    return text.translate(_DIGITS).translate(_CHAR_FIX)


def normalize_key(text: str) -> str:
    t = _clean(text).lower()
    t = re.sub(r"\([^)]*\)", " ", t)          # drop unit/notes in parentheses
    t = re.sub(r"[^\w\s]|_", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"\s+range$", "", t)        # "X (unit) Range" is the plain "X"


def _canon_number(num: str, unit: str | None) -> str:
    value = float(num)
    if unit:
        u = re.sub(r"\s+", "", unit).lower().replace("\u00b2", "2")
        value *= _UNIT_FACTORS.get(u, 1.0)
    return f"{round(value, 9):.9g}"


def extract_number_tokens(text: str) -> set[str]:
    """Every number in the text as a canonical token (units converted)."""
    tokens: set[str] = set()
    for m in _TOKEN_RE.finditer(_clean(text)):
        if m.group("ver"):
            tokens.add("v:" + m.group("ver"))
        else:
            tokens.add(_canon_number(m.group("num"), m.group("unit")))
    return tokens


def parse_value(text: str) -> ParsedValue | None:
    t = _clean(text).strip()
    if not t:
        return None
    limit = _LIMIT_RE.search(t)
    if limit:                               # alarm rows: only the limit counts
        tokens = {_canon_number(limit.group("num"), limit.group("unit"))}
    else:
        tokens = extract_number_tokens(t)
    if tokens:
        return ParsedValue("numbers", ("numbers", *sorted(tokens)), t)
    if len(t) <= _MAX_TEXT_LEN:
        norm = normalize_key(t)
        if norm:
            return ParsedValue("text", ("text", norm), t)
    return None  # long text without digits: not safe to compare


def split_specification(
    value: str, min_key_words: int = _MIN_SPEC_KEY_WORDS
) -> tuple[str, str] | None:
    """Split "Key: some value" into (key, value); None if it is not a fact.

    A number inside trailing parentheses of the key, e.g.
    "Laser module over temperature (35 deg): ...", is moved into the value.
    """
    for sep in _SPEC_KEY_SEPARATORS:
        if sep in value:
            key, rest = value.split(sep, 1)
            key, rest = key.strip(), rest.strip()
            m = _KEY_PAREN_NUMBER_RE.search(key)
            if m:
                rest = f"{m.group(1)}; {rest}"
                key = key[: m.start()].strip()
            nk = normalize_key(key)
            if not rest or not nk:
                return None
            if len(nk.split()) < min_key_words and nk not in SINGLE_WORD_KEYS:
                return None
            return key, rest
    return None


def facts_from_entities(
    entities: Iterable[ExtractedEntity], min_key_words: int = _MIN_SPEC_KEY_WORDS
) -> list[Fact]:
    facts: list[Fact] = []
    for e in entities:
        if e.entity_type != SPECIFICATION:
            continue
        parts = split_specification(e.value, min_key_words)
        if parts is None:
            continue
        facts.append(
            Fact(
                key=parts[0],
                value=parts[1],
                source_file=e.input_type or UNKNOWN_SOURCE,
                raw=e.value,
            )
        )
    return facts


def _compatible(a: tuple, b: tuple) -> bool | None:
    """True: same/compatible, False: different, None: not comparable."""
    if a[0] != b[0]:
        return None
    if a == b:
        return True
    if a[0] == "numbers":
        sa, sb = set(a[1:]), set(b[1:])
        return sa <= sb or sb <= sa
    return False


def _files_disagree(sigs_a: set[tuple], sigs_b: set[tuple]) -> bool:
    results = [_compatible(x, y) for x in sigs_a for y in sigs_b]
    comparable = [r for r in results if r is not None]
    return bool(comparable) and not any(comparable)


def detect_conflicts(facts: list[Fact]) -> list[Conflict]:
    groups: dict[str, list[tuple[Fact, ParsedValue]]] = {}
    for f in facts:
        k = normalize_key(f.key)
        pv = parse_value(f.value)
        if k and pv:
            groups.setdefault(k, []).append((f, pv))

    conflicts: list[Conflict] = []
    for key in sorted(groups):
        by_file: dict[str, set[tuple]] = {}
        for f, pv in groups[key]:
            by_file.setdefault(f.source_file, set()).add(pv.signature)
        bad = [
            (a, b) for a, b in combinations(sorted(by_file), 2)
            if _files_disagree(by_file[a], by_file[b])
        ]
        if not bad:
            continue
        files = {x for pair in bad for x in pair}
        conflicts.append(Conflict(
            key=key,
            facts=[f for f, _ in groups[key] if f.source_file in files],
            reason="different values across: " + ", ".join(sorted(files)),
        ))
    return conflicts


def detect_same_file_conflicts(facts: list[Fact]) -> list[Conflict]:
    """Report keys whose values disagree inside ONE source file.

    Kept separate from detect_conflicts so cross-file reports stay unchanged.
    """
    groups: dict[tuple[str, str], list[tuple[Fact, ParsedValue]]] = {}
    for f in facts:
        k = normalize_key(f.key)
        pv = parse_value(f.value)
        if k and pv:
            groups.setdefault((f.source_file, k), []).append((f, pv))

    conflicts: list[Conflict] = []
    for (source, key), items in sorted(groups.items()):
        sigs = {pv.signature for _, pv in items}
        if len(sigs) < 2:
            continue
        if any(_compatible(a, b) is False for a, b in combinations(sorted(sigs), 2)):
            conflicts.append(Conflict(
                key=key,
                facts=[f for f, _ in items],
                reason=f"different values inside: {source}",
            ))
    return conflicts
