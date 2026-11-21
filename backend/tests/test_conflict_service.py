# This file is pure ASCII on purpose: non-ASCII characters are \u escapes.
# \u00b0 = degree sign, \u00ba = masculine ordinal (as in the source docs),
# \u00d7 = multiplication sign.
from services.conflict_benchmark import ExtractedEntity
from services.conflict_service import (
    Fact,
    detect_conflicts,
    detect_same_file_conflicts,
    facts_from_entities,
    normalize_key,
    parse_value,
    split_specification,
)


def _spec(input_type: str, value: str) -> ExtractedEntity:
    return ExtractedEntity("Specification", value, input_type)


def test_units_are_converted():
    assert parse_value("8 W").signature == parse_value("8000 mW").signature
    assert parse_value("8 watts").signature == parse_value("8 W").signature
    assert parse_value("1 min").signature == parse_value("60 s").signature


def test_k_suffix_and_khz():
    assert parse_value("1-1K").signature[1:] == ("1", "1000")
    assert parse_value("1 Hz to 1 KHz").signature[1:] == ("1", "1000")


def test_persian_digits_and_percent():
    # "5% to 100%" written with Persian digits, Arabic percent sign and Persian "to"
    persian = "\u06f5\u066a \u062a\u0627 \u06f1\u06f0\u06f0\u066a"
    assert parse_value(persian).signature == parse_value("5% to 100%").signature


def test_negative_numbers_and_hyphen_range():
    assert "-10" in parse_value("-10 \u00b0C to +50 \u00b0C").signature
    assert parse_value("1-95 %").signature[1:] == ("1", "95")


def test_version_string_is_kept_whole():
    sig = parse_value("GUI version 7.0.0.7650").signature
    assert "v:7.0.0.7650" in sig and len(sig) == 2


def test_limit_in_alarm_row_wins():
    row = "priority High; limit 45\u00ba; indicator light Color: Red Flashing Frequency(Hz): 1.4-2.8"
    assert parse_value(row).signature[1:] == ("45",)


def test_long_text_without_digits_is_skipped():
    assert parse_value("A long free text value without any digits inside it at all") is None


def test_normalize_key():
    assert normalize_key("Duty Cycle (%)") == normalize_key("duty  cycle")
    assert normalize_key("Duty Cycle (%) Range") == "duty cycle"
    assert normalize_key("Duty Cycle (%) Default") == "duty cycle default"


def test_split_specification():
    assert split_specification("Duty Cycle: 5% to 100%") == ("Duty Cycle", "5% to 100%")
    assert split_specification("Power: 8 W") is None                 # generic one-word key
    assert split_specification("Duty Cycle") is None                 # bare label
    assert split_specification("Frequency: 1 Hz to 1 KHz")[0] == "Frequency"
    key, value = split_specification("Laser module over temperature (35\u00ba): priority High")
    assert key == "Laser module over temperature" and value.startswith("35\u00ba;")


def test_conflict_between_files():
    facts = [
        Fact("Duty Cycle", "5% to 100%", "gui"),
        Fact("Duty Cycle (%) Range", "1-95", "driver"),
    ]
    assert len(detect_conflicts(facts)) == 1


def test_subset_is_compatible_but_different_sets_conflict():
    facts = [
        Fact("Dose", "up to 100J/cm2", "concept"),
        Fact("Dose", "It ranges from 1 j/cm2 to 100j/cm2; more dose, more time", "gui"),
    ]
    assert detect_conflicts(facts) == []
    facts.append(Fact("Dose (J/) Range", "1-255", "driver"))
    assert len(detect_conflicts(facts)) == 1


def test_text_vs_numbers_is_not_comparable():
    facts = [
        Fact("Area", "Width\u00d7Length", "concept"),
        Fact("Area", "Ranges from 1 cm2 to 225 cm2", "gui"),
    ]
    assert detect_conflicts(facts) == []


def test_same_value_other_unit_is_not_a_conflict():
    facts = [Fact("Peak power", "8 W", "a"), Fact("Peak power", "8000 mW", "b")]
    assert detect_conflicts(facts) == []


def test_same_file_only_is_not_reported():
    facts = [Fact("Pulse frequency", "1 Hz", "a"), Fact("Pulse frequency", "5 Hz", "a")]
    assert detect_conflicts(facts) == []


def test_text_values_are_compared():
    facts = [Fact("Emission mode", "Continuous", "a"), Fact("Emission mode", "Pulsed", "b")]
    assert [c.key for c in detect_conflicts(facts)] == ["emission mode"]


def test_real_vl8_entities():
    """Strings copied from the VL8 dev database (--show-entities output)."""
    entities = [
        _spec("concept", "Duty Cycle: 0-100 %"),
        _spec("gui_input", "Duty Cycle: 5% to 100% in 5% increments"),
        _spec("driver_input", "Duty Cycle (%) Range: 1-95"),
        _spec("driver_input", "Duty Cycle (%) Default: 50%"),
        _spec("concept", "Frequency: 1Hz to 100KHz"),
        _spec("gui_input", "Frequency: 1 Hz to 1 KHz with the step of 1 for 1-10 Hz, 5 for 10-100 Hz and 50 for 100-1000 Hz"),
        _spec("driver_input", "Frequency (Hz) Range: 1-1K"),
        _spec("gui_input", "Area: Ranges from 1 cm2 to 225 cm2; by increasing the area of the treatment, the treatment time and total Energy to be delivered will be increased."),
        _spec("driver_input", "Area () Range: 1-100 cm2"),
        _spec("concept", "Area: Width\u00d7Length"),
        _spec("gui_input", "Dose: It ranges from 1 j/cm2 to 100j/cm2; by increasing the Dose, the treatment time and total Energy to be delivered will be increased."),
        _spec("driver_input", "Dose (J/) Range: 1-255"),
        _spec("concept", "Dose: up to 100J/cm2"),
        _spec("gui_input", "Laser module over temperature (35\u00ba): priority High; text to be shown Over temperature.; indicator light Color: Red; indicator sound Yes; required action Immediate Laser Emission Interruption."),
        _spec("driver_input", "Laser module over temperature: priority High; limit 45\u00ba; indicator light Color: Red Flashing Frequency(Hz): 1.4-2.8 Flashing Duty cycle(%): 20-60; required action Immediate Laser Emission Interruption."),
        _spec("gui_input", "The interlock is not connected: priority Medium; text to be shown The interlock is not connected.; indicator light Color: Yellow; indicator sound Yes; required action No Laser Emission."),
        _spec("driver_input", "The interlock is not connected: priority Low; limit Detecting Voltage Change; indicator light ConstantYellow; indicator sound Requirements shall be checked based on the Tables 3 and 4 of the IEC6060-1-8 (2020).; required action No Laser Emission."),
        _spec("driver_input", "Ambient temperature: -10 \u00b0C to +50 \u00b0C"),
        _spec("driver_input", "Ambient temperature: 10\u00b0C to +35 \u00b0C"),
    ]
    keys = {c.key for c in detect_conflicts(facts_from_entities(entities))}
    assert {"duty cycle", "frequency", "area", "dose",
            "laser module over temperature"} <= keys
    assert "the interlock is not connected" not in keys   # old false positive
    assert "ambient temperature" not in keys              # same file only


def test_end_to_end_raw_values():
    entities = [
        _spec("gui", "Laser over temperature: 35 \u00b0C"),
        _spec("driver", "Laser over temperature: 45 \u00b0C"),
        ExtractedEntity("Alarm", "Laser over temperature: 99 \u00b0C", "srs"),   # ignored
        _spec("gui", "Power: 8 W"),                                               # generic key
    ]
    out = detect_conflicts(facts_from_entities(entities))
    assert len(out) == 1
    assert out[0].raw_values == (
        "Laser over temperature: 35 \u00b0C",
        "Laser over temperature: 45 \u00b0C",
    )


def test_same_file_conflict_is_reported_separately():
    facts = [Fact("Pulse frequency", "1 Hz", "a"), Fact("Pulse frequency", "5 Hz", "a")]
    assert detect_conflicts(facts) == []                       # cross-file unchanged
    out = detect_same_file_conflicts(facts)
    assert [c.key for c in out] == ["pulse frequency"]
    assert out[0].reason == "different values inside: a"


def test_same_file_subset_is_not_a_conflict():
    facts = [Fact("Dose", "up to 100J/cm2", "a"), Fact("Dose", "1 to 100 J/cm2", "a")]
    assert detect_same_file_conflicts(facts) == []


def test_output_vs_input_by_input_type():
    entities = [
        _spec("gui_input", "Laser module over temperature (35\u00ba): priority High"),
        _spec("sad", "Laser module over temperature: limit 45\u00ba"),
    ]
    out = detect_conflicts(facts_from_entities(entities))
    assert [c.key for c in out] == ["laser module over temperature"]


def test_three_files_two_values():
    facts = [
        Fact("Duty Cycle", "5% to 100%", "gui"),
        Fact("Duty Cycle", "1-95", "driver"),
        Fact("Duty Cycle", "0-100 %", "concept"),
    ]
    out = detect_conflicts(facts)
    assert len(out) == 1 and len(out[0].facts) >= 2
