from schemas.srs import Statement, StatementLabel
from services.srs_validator import validate_statement, validate_statements

CHUNKS = {
    1: "Laser module over temperature: priority High; limit 45 °C; required action interruption.",
    2: "Peak power is up to 8 W for each of the 808 nm and 1064 nm diodes.",
}


def _s(text, label, **kw):
    return Statement(text=text, label=label, **kw)


def test_supported_input_statement_is_kept():
    s = _s("The software shall stop emission above 45 °C.", StatementLabel.INPUT, chunk_ids=[1])
    out = validate_statement(s, CHUNKS)
    assert out.label is StatementLabel.INPUT and not out.needs_review


def test_unit_conversion_counts_as_supported():
    s = _s("Output power is limited to 8000 mW.", StatementLabel.INPUT, chunk_ids=[2])
    assert validate_statement(s, CHUNKS).label is StatementLabel.INPUT


def test_number_not_in_cited_chunk_is_downgraded():
    s = _s("The software shall stop emission above 35 °C.", StatementLabel.INPUT, chunk_ids=[1])
    out = validate_statement(s, CHUNKS)
    assert out.label is StatementLabel.PROPOSAL and out.needs_review
    assert "35" in out.review_reason


def test_input_without_or_with_unknown_chunk_is_downgraded():
    assert validate_statement(_s("Text.", StatementLabel.INPUT), CHUNKS).needs_review
    out = validate_statement(_s("Text.", StatementLabel.INPUT, chunk_ids=[99]), CHUNKS)
    assert out.needs_review and "99" in out.review_reason


def test_decision_statement():
    decisions = {"low_battery_threshold": "15 percent"}
    ok = _s("Low battery warning appears at 15%.", StatementLabel.DECISION,
            decision_key="low_battery_threshold")
    assert validate_statement(ok, CHUNKS, decisions).label is StatementLabel.DECISION
    wrong = ok.model_copy(update={"text": "Low battery warning appears at 20%."})
    assert validate_statement(wrong, CHUNKS, decisions).label is StatementLabel.PROPOSAL
    missing = ok.model_copy(update={"decision_key": "nope"})
    assert validate_statement(missing, CHUNKS, decisions).needs_review


def test_general_rule_with_numbers_or_defaults_becomes_a_proposal():
    plain = _s("The software shall display a title on every page.", StatementLabel.GENERAL_RULE)
    assert not validate_statement(plain, CHUNKS).needs_review
    for text in ("The software shall boot in 10 seconds.",
                 "The software shall use auto-calculated threshold as the default."):
        out = validate_statement(_s(text, StatementLabel.GENERAL_RULE), CHUNKS)
        assert out.label is StatementLabel.PROPOSAL and out.needs_review


def test_quote_must_be_copied_from_a_cited_chunk_and_match_the_sentence():
    text = "Peak power is up to 8 W for each of the 808 nm and 1064 nm diodes."
    chunks = {2: text}

    def check(quote):
        s = _s("Peak power is up to 8 W for the 808 nm and 1064 nm diodes.",
               StatementLabel.INPUT, chunk_ids=[2]).model_copy(update={"quote": quote})
        return validate_statement(s, chunks, require_quote=True)

    assert not check("Peak power is up to 8 W for each of the 808 nm").needs_review
    assert not check("PEAK POWER is up to 8 W   for each of the 808 nm").needs_review
    assert "no supporting quote" in check(None).review_reason
    assert "too short" in check("8 W").review_reason
    assert "not found" in check("Peak power is up to 9 W for each of the").review_reason
    # without require_quote the old behaviour is kept
    assert not validate_statement(
        _s("Peak power is up to 8 W.", StatementLabel.INPUT, chunk_ids=[2]), chunks
    ).needs_review

def test_proposal_is_always_flagged_and_empty_text_too():
    p = _s("Add a second interlock.", StatementLabel.PROPOSAL)
    assert validate_statement(p, CHUNKS).needs_review
    assert validate_statement(_s("  ", StatementLabel.INPUT, chunk_ids=[1]), CHUNKS).needs_review


def test_validate_statements_keeps_order_and_count():
    items = [
        _s("A 45 °C.", StatementLabel.INPUT, chunk_ids=[1]),
        _s("B 7 W.", StatementLabel.INPUT, chunk_ids=[2]),
    ]
    out = validate_statements(items, CHUNKS)
    assert [o.text for o in out] == ["A 45 °C.", "B 7 W."]
    assert [o.needs_review for o in out] == [False, True]


def test_invented_names_are_downgraded():
    chunks = {5: "Wavelength selection: 808 nm or 1064 nm. Duty Cycle is adjustable."}
    for text in (
        "The software shall show a Wavelengths Tab Buttons control.",
        "The STANDBY button puts the device in standby.",
        "The wavelength selector is a Class B item.",
        "The control is a TabButtons widget.",
    ):
        out = validate_statement(_s(text, StatementLabel.INPUT, chunk_ids=[5]), chunks)
        assert out.label is StatementLabel.PROPOSAL and "names not found" in out.review_reason, text


def test_names_present_in_the_chunk_are_accepted():
    chunks = {5: "Wi-Fi status icon. Duty Cycle is adjustable. Splash Page shows the logo."}
    s = _s("The Duty Cycle control and the WiFi icon appear after the Splash Page.",
           StatementLabel.INPUT, chunk_ids=[5])
    assert validate_statement(s, chunks).label is StatementLabel.INPUT


def test_short_table_row_quotes_are_proof_when_they_carry_the_numbers():
    table = ("| No. | Parameter/Setting | Default Value/Setting |\n"
             "| 6 | Trials | 2-99 | 1 |\n"
             "| 3 | Threshold (EMG) Threshold(Pressure) | 150uv 90mmHg |")
    chunks = {5: table}

    def check(text, quote):
        s = _s(text, StatementLabel.INPUT, chunk_ids=[5]).model_copy(update={"quote": quote})
        return validate_statement(s, chunks, require_quote=True)

    assert not check("Parameter: Trials; Range: 2-99; Step: 1; Description: Number of trials.",
                     "Trials | 2-99 | 1").needs_review
    # a merged cell: the quote keeps its words in order, close together
    assert not check("Parameter: Threshold (EMG); Default Value: 150uv",
                     "Threshold (EMG) | 150uv").needs_review
    # a quote that carries other numbers than the sentence is not proof
    assert check("Parameter: Trials; Range: 2-99; Step: 1", "Trials | 5").needs_review
    # words scattered over the chunk do not make a quote
    assert "not found" in check("Parameter: Trials; Default Value: 90",
                                "Trials 90 Threshold").review_reason


def test_a_header_only_quote_still_fails_for_a_sentence_without_numbers():
    header = "Error Messages\n| Description | Error Text | Audible Warning |"
    s = _s("The software shall display an error message if the auto-threshold procedure "
           "is initiated without a valid EMG signal.", StatementLabel.INPUT, chunk_ids=[9])
    s = s.model_copy(update={"quote": "| Description | Error Text | Audible Warning |"})
    out = validate_statement(s, {9: header}, require_quote=True)
    assert out.needs_review and "does not match" in out.review_reason
