import json

import pytest
from schemas.srs import StatementLabel
from services.srs_generator import (
    InputChunk,
    build_prompt,
    generate_section,
    generate_srs_from_chunks,
    load_decisions_file,
    parse_statements,
    summarize,
)
from services.srs_recipes import SRS_RECIPES

RECIPE = {r.id: r for r in SRS_RECIPES}


class FakeLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def generate(self, prompt, max_tokens=0, temperature=0.0):
        self.prompts.append(prompt)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


CHUNKS = [
    InputChunk(7, "gui_input", "Home Page", "Duty Cycle: adjustable from 5% to 100% in 5% steps."),
    InputChunk(8, "driver_input", "Table 1", "Frequency (Hz) Range: 1-1K"),
    InputChunk(9, "concept", None, "Laser Class: IV Class"),
]


DUTY_QUOTE = "Duty Cycle: adjustable from 5% to 100% in 5% steps."
LASER_QUOTE = "Laser Class: IV Class"


def _json(*items):
    return json.dumps(list(items))


def test_parse_handles_fences_object_and_unknown_label():
    raw = '```json\n{"statements": [{"text": "A", "label": "weird", "chunk_ids": ["3"]}]}\n```'
    [s] = parse_statements(raw)
    assert s.label is StatementLabel.PROPOSAL and s.needs_review and s.chunk_ids == [3]


def test_parse_rejects_non_json():
    with pytest.raises(ValueError):
        parse_statements("not json")


def test_prompt_contains_chunks_and_decisions():
    p = build_prompt(RECIPE["3B"], CHUNKS[:1], {"duty_cycle_range": "5 to 100 percent"})
    assert "[C7] (gui_input / Home Page)" in p and "duty_cycle_range: 5 to 100 percent" in p


def test_fixed_text_section_does_not_call_the_model():
    llm = FakeLLM("[]")
    d = generate_section(RECIPE["14"], CHUNKS, {}, llm)
    assert d.statements[0].text == "No specific requirement is needed." and not llm.prompts


def test_section_without_matching_input_needs_input():
    d = generate_section(RECIPE["3A"], [CHUNKS[0]], {}, FakeLLM("[]"))   # no driver input
    assert d.status == "needs_input" and d.statements[0].needs_review


def test_supported_and_unsupported_statements():
    reply = _json(
        {"text": "Duty cycle shall be 5% to 100%.", "label": "input", "chunk_ids": [7],
         "quote": DUTY_QUOTE},
        {"text": "Duty cycle shall be 10% to 90%.", "label": "input", "chunk_ids": [7],
         "quote": DUTY_QUOTE},
    )
    d = generate_section(RECIPE["3B"], CHUNKS, {}, FakeLLM(reply))
    assert [s.needs_review for s in d.statements] == [False, True]
    assert d.statements[1].label is StatementLabel.PROPOSAL


def test_bad_json_is_retried_once_then_marked_needs_input():
    good = _json({"text": "Class IV laser.", "label": "input", "chunk_ids": [9], "quote": LASER_QUOTE})
    d = generate_section(RECIPE["1"], CHUNKS, {}, FakeLLM("oops", good))
    assert d.status == "generated"
    d2 = generate_section(RECIPE["1"], CHUNKS, {}, FakeLLM("oops"))
    assert d2.status == "needs_input"


def test_empty_reply_means_needs_input():
    assert generate_section(RECIPE["1"], CHUNKS, {}, FakeLLM("[]")).status == "needs_input"


def test_truncation_is_flagged_not_silent():
    big = [InputChunk(i, "gui_input", None, "x" * 60) for i in range(1, 6)]
    reply = _json({"text": "Something.", "label": "proposal"})
    d = generate_section(RECIPE["3B"], big, {}, FakeLLM(reply), max_chars=130)
    assert any(s.review_reason == "input truncated" for s in d.statements)


def test_decision_overrides_are_validated():
    reply = _json({"text": "Duty cycle shall be 5 to 100 percent.", "label": "decision",
                   "decision_key": "duty_cycle_range"})
    d = generate_section(RECIPE["4"], CHUNKS, {"duty_cycle_range": "5 to 100 percent"},
                         FakeLLM(reply))
    assert d.statements[0].label is StatementLabel.DECISION and not d.statements[0].needs_review


def test_generate_srs_skips_driver_section_without_driver_input_and_summarizes():
    gui_only = [c for c in CHUNKS if c.input_type != "driver_input"]
    reply = _json({"text": "Class IV laser.", "label": "input", "chunk_ids": [9], "quote": LASER_QUOTE})
    drafts = generate_srs_from_chunks(gui_only, FakeLLM(reply))
    assert "3A" not in [d.section_id for d in drafts]
    s = summarize(drafts)
    assert s["sections"] == len(drafts) and s["statements"] > 0
    assert set(s) == {"sections", "sections_needing_input", "statements",
                      "by_label", "needs_review"}


def test_load_decisions_file(tmp_path):
    p = tmp_path / "d.json"
    p.write_text(json.dumps({"decisions": {"a": 1, "b": "two"}}), encoding="utf-8")
    assert load_decisions_file(p) == {"a": "1", "b": "two"}


# ---- prompt caching and resume ----

class CachingLLM(FakeLLM):
    def __init__(self, *replies):
        super().__init__(*replies)
        self.cached_calls = []

    def generate_cached(self, prefix, suffix, max_tokens=0, temperature=0.0):
        self.cached_calls.append((prefix, suffix))
        return self.replies[0]


def test_cached_prefix_is_identical_for_every_section():
    from services.srs_generator import build_cached_prompt
    p3b, s3b = build_cached_prompt(RECIPE["3B"], CHUNKS, {"k": "v"})
    p1, s1 = build_cached_prompt(RECIPE["1"], CHUNKS, {"k": "v"})
    assert p3b == p1 and s3b != s1
    assert "[C7]" in p3b and "[C8]" in p3b and "[C9]" in p3b   # all input types are in the prefix
    assert "3B" in s3b and "[C7]" not in s3b


def test_generate_section_uses_cached_path_when_available():
    reply = _json({"text": "Class IV laser.", "label": "input", "chunk_ids": [9], "quote": LASER_QUOTE})
    llm = CachingLLM(reply)
    d = generate_section(RECIPE["1"], CHUNKS, {}, llm)
    assert len(llm.cached_calls) == 1 and not llm.prompts
    assert d.status == "generated" and not d.statements[0].needs_review


def test_cached_path_still_rejects_chunks_of_other_types():
    # section 7 reads gui_input only; citing the concept chunk (id 9) must be flagged
    reply = _json({"text": "Class IV laser.", "label": "input", "chunk_ids": [9], "quote": LASER_QUOTE})
    d = generate_section(RECIPE["7"], CHUNKS, {}, CachingLLM(reply))
    assert d.statements[0].needs_review and "unknown chunk ids" in d.statements[0].review_reason


def test_cache_can_be_turned_off(monkeypatch):
    import services.srs_generator as g
    monkeypatch.setattr(g, "PROMPT_CACHE", False)
    reply = _json({"text": "Class IV laser.", "label": "input", "chunk_ids": [9], "quote": LASER_QUOTE})
    llm = CachingLLM(reply)
    generate_section(RECIPE["1"], CHUNKS, {}, llm)
    assert not llm.cached_calls and len(llm.prompts) == 1


def test_resume_reuses_finished_sections_and_reports_new_ones():
    from schemas.srs import SectionDraft, Statement
    reply = _json({"text": "Class IV laser.", "label": "input", "chunk_ids": [9], "quote": LASER_QUOTE})
    first = FakeLLM(reply)
    seen = []
    full = generate_srs_from_chunks(CHUNKS, first, on_section=seen.append)
    model_sections = [d.section_id for d in seen]
    assert len(seen) <= len(full)

    # pretend the run stopped after the first model-generated section
    done = {seen[0].section_id: seen[0]}
    second = FakeLLM(reply)
    seen2 = []
    again = generate_srs_from_chunks(CHUNKS, second, done=done, on_section=seen2.append)
    assert [d.section_id for d in again] == [d.section_id for d in full]
    assert seen[0].section_id not in [d.section_id for d in seen2]
    assert len(second.prompts) == len(first.prompts) - 1


def test_unreadable_section_is_retried_on_resume():
    from services.srs_generator import is_finished
    bad = generate_section(RECIPE["1"], CHUNKS, {}, FakeLLM("oops"))
    assert bad.status == "needs_input" and not is_finished(bad)
    empty = generate_section(RECIPE["1"], CHUNKS, {}, FakeLLM("[]"))
    assert empty.status == "needs_input" and is_finished(empty)


# ---------- quotes, chunk priority, truncated replies ----------

def test_parse_reads_the_quote():
    [s] = parse_statements(_json({"text": "A", "label": "input", "chunk_ids": [7], "quote": "q q"}))
    assert s.quote == "q q"


def test_input_sentence_without_a_quote_is_flagged_but_can_be_switched_off(monkeypatch):
    import services.srs_generator as g
    reply = _json({"text": "Class IV laser.", "label": "input", "chunk_ids": [9]})
    d = generate_section(RECIPE["1"], CHUNKS, {}, FakeLLM(reply))
    assert d.statements[0].needs_review and "quote" in d.statements[0].review_reason
    monkeypatch.setattr(g, "REQUIRE_QUOTES", False)
    d = generate_section(RECIPE["1"], CHUNKS, {}, FakeLLM(reply))
    assert not d.statements[0].needs_review


def test_invented_error_messages_citing_an_empty_table_are_flagged():
    header = "Error Messages\n| Description | Error Text | Audible Warning |\n| --- | --- | --- |"
    chunks = [InputChunk(30, "gui_input", "Error Messages", header)]
    reply = _json({
        "text": "The software shall display an error message if the auto-threshold "
                "procedure is initiated without a valid EMG signal.",
        "label": "input", "chunk_ids": [30],
        "quote": "| Description | Error Text | Audible Warning |",
    })
    d = generate_section(RECIPE["6"], chunks, {}, FakeLLM(reply))
    assert d.statements[0].needs_review
    assert d.statements[0].label is StatementLabel.PROPOSAL
    assert "does not match" in d.statements[0].review_reason


def test_tables_are_kept_first_when_the_inputs_do_not_fit():
    from services.srs_generator import _select_chunks
    table = "| Parameter | Range |\n| --- | --- |\n| Work Time | 1-20 s |"
    chunks = [
        InputChunk(1, "gui_input", "a", "x" * 60),
        InputChunk(2, "gui_input", "b", "y" * 60),
        InputChunk(3, "gui_input", "Parameters", table),
    ]
    selected, skipped = _select_chunks(RECIPE["7"], chunks, max_chars=130)
    assert [c.id for c in selected] == [1, 3] and skipped == 1   # table kept, reading order
    everything, none_skipped = _select_chunks(RECIPE["7"], chunks, max_chars=10_000)
    assert [c.id for c in everything] == [1, 2, 3] and none_skipped == 0


def test_a_reply_cut_off_in_the_middle_keeps_the_finished_sentences():
    from services.srs_generator import salvage_statements
    first = {"text": "Class IV laser.", "label": "input", "chunk_ids": [9], "quote": LASER_QUOTE}
    cut = json.dumps([first, first])[:-25]        # the second item is cut in half
    assert len(salvage_statements(cut)) == 1
    assert salvage_statements("no json here") == []

    d = generate_section(RECIPE["1"], CHUNKS, {}, FakeLLM(cut))
    assert d.status == "generated"
    assert not d.statements[0].needs_review
    assert d.statements[-1].review_reason == "output truncated"


def test_only_limits_the_run_to_the_chosen_sections():
    llm = FakeLLM(_json({"text": "Class IV laser.", "label": "input", "chunk_ids": [9],
                         "quote": LASER_QUOTE}))
    drafts = generate_srs_from_chunks(CHUNKS, llm, only={"1"})
    assert [d.section_id for d in drafts] == ["1"] and len(llm.prompts) == 1


def test_chunk_ids_written_with_the_c_prefix_are_accepted():
    from services.srs_generator import salvage_statements
    raw = ('```json\n[{"text": "Class IV laser.", "label": "input", "chunk_ids": [C9, C7], '
           '"decision_key": null, "quote": "' + LASER_QUOTE + '"}]\n```')
    [s] = parse_statements(raw)
    assert s.chunk_ids == [9, 7]
    item = ('{"text": "Class IV laser.", "label": "input", "chunk_ids": [C9], '
            '"decision_key": null, "quote": "' + LASER_QUOTE + '"}')
    cut = "[" + item + ", " + item[:40]                # second item is cut in half
    assert len(salvage_statements(cut)) == 1           # also when the reply is cut off
    d = generate_section(RECIPE["1"], CHUNKS, {}, FakeLLM(raw))
    assert d.status == "generated" and not d.statements[0].needs_review
