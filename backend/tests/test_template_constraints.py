"""Tests for the interpretation of template qualifiers and IEC 61360 content."""

import time

import pytest

from app.services.template_constraints import (
    describe_value_format,
    extract_constraints,
    normalize_cardinality,
    parse_allowed_range,
    parse_allowed_value,
    qualifier_family,
)
from app.utils.exact_numbers import exact_number, plain_number


def q(qualifier_type: str, value: str) -> dict:
    return {"type": qualifier_type, "value": value, "valueType": "xs:string", "kind": None}


@pytest.mark.parametrize(
    ("qualifier_type", "family"),
    [
        ("SMT/Cardinality", "cardinality"),
        ("Cardinality", "cardinality"),
        ("SMT/SMT/Cardinality", "cardinality"),
        ("Multiplicity", "multiplicity"),
        ("SMT/AllowedValue2", "allowedvalue"),
        ("SMT/ExampleValue/ECLASS", "examplevalue"),
        ("life cycle qual", "lifecyclequal"),
        ("FormChoices", "formchoices"),
        (None, ""),
    ],
)
def test_qualifier_family_normalizes_published_spellings(qualifier_type, family):
    assert qualifier_family(qualifier_type) == family


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("One", "[1]"),
        ("ZeroToOne", "[0..1]"),
        ("zeroToMany", "[0..*]"),
        ("OneToMany", "[1..*]"),
        ("0..1", "[0..1]"),
        ("[1..*]", "[1..*]"),
        ("1", "[1]"),
        ("", None),
        (None, None),
    ],
)
def test_normalize_cardinality(value, expected):
    assert normalize_cardinality(value) == expected


def test_allowed_value_enumeration_is_strict():
    result = extract_constraints([q("SMT/AllowedValue", "pass;fail")])

    assert [option["value"] for option in result["allowedValues"]] == ["pass", "fail"]
    assert result["allowedValuesStrict"] is True
    assert "pattern" not in result


def test_numbered_allowed_values_are_merged():
    result = extract_constraints(
        [
            q("SMT/AllowedValue1", "Purchaser"),
            q("SMT/AllowedValue2", "Consignee"),
            q("SMT/AllowedValue3", "ConsigneeOfCertificate"),
        ]
    )

    assert [option["value"] for option in result["allowedValues"]] == [
        "Purchaser",
        "Consignee",
        "ConsigneeOfCertificate",
    ]
    assert result["allowedValuesStrict"] is True


def test_allowed_value_regular_expression_becomes_pattern():
    choices, pattern = parse_allowed_value(r"[A-Z]{2}\d{4}")

    assert choices == []
    assert pattern == r"[A-Z]{2}\d{4}"
    assert parse_allowed_value("[unclosed") == ([], None)


def test_form_choices_and_enumeration_are_suggestions():
    result = extract_constraints(
        [q("FormChoices", "low;medium;high"), q("enumeration", "SIL 1, SIL 2")]
    )

    assert [option["value"] for option in result["allowedValues"]] == [
        "low",
        "medium",
        "high",
        "SIL 1",
        "SIL 2",
    ]
    assert result["allowedValuesStrict"] is False


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("[0,63]", {"min": "0", "max": "63"}),
        ("[0x00000000 , 0x1fffffff]", {"min": "0", "max": "536870911"}),
        ("0..100", {"min": "0", "max": "100"}),
        ("[0.5;2.5]", {"min": "0.5", "max": "2.5"}),
        (">= 1", {"min": "1", "max": None}),
        ("< 10", {"min": None, "max": "10"}),
        ("positive numbers", None),
    ],
)
def test_parse_allowed_range(value, expected):
    assert parse_allowed_range(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # A limit beyond what a number may be is left out, and the other kept.
        ("[1e-500, 1]", {"min": None, "max": "1"}),
        ("[0, 1e401]", {"min": "0", "max": None}),
        ("[inf, 5]", {"min": None, "max": "5"}),
        ("[1_0, 5]", {"min": None, "max": "5"}),
        # A decimal comma is read as the separator of two limits, as before.
        (">= 0,5", {"min": None, "max": "5"}),
        # A comma with nothing after it is a decimal point with no places.
        (">= 1,", {"min": "1", "max": None}),
        (">= 0.5", {"min": "0.5", "max": None}),
        # Read as it stands, and one character too long once it is written
        # out with its zero: validation and the browser could not read it.
        ("[-." + "1" * 4300 + ", 5]", {"min": None, "max": "5"}),
        ("[-5, -." + "1" * 4300 + "]", {"min": "-5", "max": None}),
        ("[-.0" + "1" * 4295 + "e-4, 5]", {"min": None, "max": "5"}),
        (">= -." + "1" * 4300, None),
        ("<-." + "1" * 4300, None),
        ("-." + "1" * 4300 + "..-." + "2" * 4300, None),
        # One character shorter, it is a limit.
        ("[." + "1" * 4300 + ", 5]", {"min": "0." + "1" * 4300, "max": "5"}),
        ("[-." + "1" * 4299 + ", 5]", {"min": "-0." + "1" * 4299, "max": "5"}),
    ],
)
def test_a_limit_that_cannot_be_read_is_left_out(value, expected):
    assert parse_allowed_range(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("> 5", {"min": "5", "max": None}),
        (">= 5", {"min": "5", "max": None}),
        (">5", {"min": "5", "max": None}),
        ("< 5", {"min": None, "max": "5"}),
        ("<= 5", {"min": None, "max": "5"}),
        ("<=-5", {"min": None, "max": "-5"}),
        ("[-0x10, 0x10]", {"min": "-16", "max": "16"}),
        ("[+0x10, +0xFF]", {"min": "16", "max": "255"}),
        ("[0X10, 0XFF]", {"min": "16", "max": "255"}),
        (">= -0xff", {"min": "-255", "max": None}),
        ("= 5", None),
        ("=> 5", None),
    ],
)
def test_one_sided_and_signed_hexadecimal_limits(value, expected):
    assert parse_allowed_range(value) == expected


def _spellings():
    longest = {
        "9" * 4300,
        "0" * 4301 + "1",
        "1" + "0" * 3899 + "e400",
        "." + "1" * 4300,
        "0." + "1" * 4300,
        "0." + "1" * 4299,
        "1." + "0" * 4299 + "1",
        "." + "1" * 3900 + "e-400",
        ".0" + "1" * 4295 + "e-4",
        "12." + "3" * 4296 + "e-4",
        "1" * 2150 + "." + "1" * 2150,
        "1e400",
        "1e-400",
        "0x" + "f" * 3570,
        "0x" + "f" * 3571,
        "0",
        "5",
        "0.5",
        "0,5",
    }
    for text in sorted(longest):
        for sign in ("", "-", "+"):
            yield sign + text


@pytest.mark.parametrize(
    "shape", ["[{}, {}]", "{}..{}", "({};{})", ">= {}", "<{}"], ids=str
)
def test_every_limit_that_is_declared_can_be_read_again(shape):
    """
    A limit goes to validation and to the browser as text. One that they
    cannot read bounds nothing, so none may be declared.
    """
    declared = 0
    for text in _spellings():
        read = parse_allowed_range(shape.format(text, text))
        for limit in (read or {}).values():
            if limit is None:
                continue
            declared += 1
            again = exact_number(limit)
            assert again is not None, (shape, text[:20], len(text), len(limit))
            assert plain_number(again) == limit
    assert declared > 30


@pytest.mark.parametrize("length", [8664, 8665, 9000, 100_000])
def test_a_qualifier_longer_than_two_full_numbers_is_not_read(length):
    text = "[0," + " " * (length - 6) + "10]"
    assert len(text) == length

    started = time.perf_counter()
    read = parse_allowed_range(text)

    assert time.perf_counter() - started < 1
    assert read == ({"min": "0", "max": "10"} if length == 8664 else None)


@pytest.mark.parametrize("digits", [3000, 8660, 8661, 100_000])
def test_a_long_hexadecimal_limit_is_decided_at_once(digits):
    # 8664 characters is the longest qualifier that is read at all. A
    # hexadecimal limit of that length is more digits than a number may have.
    started = time.perf_counter()

    read = parse_allowed_range(">=0x" + "f" * digits)

    assert time.perf_counter() - started < 1
    if digits == 3000:
        assert read == {"min": str(16**3000 - 1), "max": None}
    else:
        assert read is None


def test_a_hexadecimal_limit_too_long_to_be_a_number_is_not_written_out(monkeypatch):
    from app.services import template_constraints

    written = []
    plain = template_constraints.plain_number
    monkeypatch.setattr(
        template_constraints,
        "plain_number",
        lambda number: written.append(number) or plain(number),
    )

    # 3572 hexadecimal digits are 4301 decimal ones. The limit is refused as
    # an integer, before it becomes a decimal and its digits are written.
    assert 16**3571 - 1 < 10**4300 <= 16**3572 - 1
    assert parse_allowed_range(">=0x" + "f" * 3572) is None
    assert parse_allowed_range("[0x" + "f" * 5000 + ", 0x" + "f" * 3572 + "]") is None
    assert written == []

    longest = parse_allowed_range(">=0x" + "f" * 3571)
    assert longest is not None and longest["max"] is None
    assert longest["min"] is not None and len(longest["min"]) == 4300
    assert int(longest["min"][:18]) == (16**3571 - 1) // 10**4282
    assert len(written) == 1


@pytest.mark.parametrize(
    "text",
    [
        "[" + " " * 4000 + "1",
        "[" + " " * 8000 + "1",
        "." * 8600 + "(",
        "[" + "a .. " * 1700 + "(",
        "a.." * 2800 + "(",
        "," + "a" * 8600 + "(",
        "[" + "\t \n" * 2000 + ",",
    ],
    ids=["blanks", "more-blanks", "dots", "words-and-dots", "dotted", "tail", "mixed"],
)
def test_a_long_qualifier_is_decided_at_once(text):
    # As one pattern, four thousand blanks took a minute and dots a second.
    started = time.perf_counter()

    assert parse_allowed_range(text) is None

    assert time.perf_counter() - started < 2


@pytest.mark.parametrize(
    "text",
    ["(0, 63)", "(0;63]", "[0;63)", "(0..63)", "( 0 , 63 )", "(0, 63", "0, 63)", "[0, 63]"],
)
def test_round_and_square_brackets_open_and_close_a_range(text):
    assert parse_allowed_range(text) == {"min": "0", "max": "63"}


@pytest.mark.parametrize(
    "text",
    [
        "[" + "1" * 4300 + "x," + "1" * 4300 + "x]",
        "[" + "1" * 4300 + "e," + "1" * 2150 + "." + "1" * 2150 + "x]",
        "1" * 4301 + "x.." + "1" * 4301 + "x",
        "[0," + "1" * 4301 + "x]",
        "[" + "1" * 4301 + "x,1]",
        ">= " + "1" * 4301 + "x",
    ],
    ids=["letters", "open-exponent-and-places", "dotted", "one-end", "first-end", "comparison"],
)
def test_ends_that_are_not_numbers_are_decided_at_once(text):
    # Each end is read as a number. Read with a pattern that could split a
    # run of digits anywhere, each took a fifth of a second.
    started = time.perf_counter()

    for _ in range(20):
        constraint = parse_allowed_range(text)
        assert constraint in (None, {"min": "0", "max": None}, {"min": None, "max": "1"})

    assert time.perf_counter() - started < 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # 4290 hexadecimal digits are more decimal digits than a limit may have.
        ("[0, 0x" + "f" * 4290 + "]", {"min": "0", "max": None}),
        ("[0x" + "f" * 4290 + ", 0x" + "f" * 4290 + "]", None),
        ("[0, 0x" + "f" * 3000 + "]", {"min": "0", "max": str(16**3000 - 1)}),
        # A short text cannot stand for a long limit.
        ("[0, 1e4299]", {"min": "0", "max": None}),
        ("[0, 1e401]", {"min": "0", "max": None}),
        ("[0, 1e400]", {"min": "0", "max": "1" + "0" * 400}),
        (">= 1e4299", None),
        ("[" + "1" * 4300 + "," + "2" * 4300 + "]", {"min": "1" * 4300, "max": "2" * 4300}),
        ("[" + "1" * 4300 + "," + "2" * 4300 + "]" + " " * 0 + "x" * 80, None),
        ("1" * 8700, None),
        # The longest text that is read, and one character more.
        ("[1," + " " * (2 * 4300 + 64 - 5) + "2]", {"min": "1", "max": "2"}),
        ("[1," + " " * (2 * 4300 + 64 - 4) + "2]", None),
        ("[-" + "9" * 4300 + ",5]", {"min": "-" + "9" * 4300, "max": "5"}),
    ],
    ids=[
        "hex-over",
        "both-hex-over",
        "hex-within",
        "exponent-4299",
        "exponent-401",
        "exponent-400",
        "open-exponent",
        "longest",
        "too-long",
        "no-separator",
        "longest-text",
        "text-too-long",
        "longest-negative",
    ],
)
def test_a_limit_stays_within_the_length_a_number_may_have(value, expected):
    assert parse_allowed_range(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1..2,3", {"min": None, "max": "3"}),
        ("1...5", {"min": "1", "max": "0.5"}),
        ("[1,2", {"min": "1", "max": "2"}),
        ("1;2)", {"min": "1", "max": "2"}),
        ("[1,2,3]", None),
        ("[1;2,3]", None),
        ("[[1,2]", None),
        ("[1,2]]", None),
        ("[1,(2)]", None),
        ("[]", None),
        ("[", None),
        ("[ , ]", None),
        ("[\u00a01 ,\u20032 ]", {"min": "1", "max": "2"}),
    ],
)
def test_the_two_ends_are_found_as_before(value, expected):
    assert parse_allowed_range(value) == expected


def test_examples_defaults_languages_and_groups():
    result = extract_constraints(
        [
            q("SMT/ExampleValue", "2.35"),
            q("ExampleValue", "ECLASS|IEC CDD|UNSPSC"),
            q("SMT/DefaultValue", "Medium"),
            q("SMT/InitialValue", "0"),
            q("SMT/RequiredLang", "en"),
            q("SMT/RequiredLang", "de, en"),
            q("SMT/EitherOr", "Location"),
            q("SMT/AllowedRange", "[1,64]"),
            q("AllowedIdShort", r"Policy[\d]{2,3}"),
            q("EditIdShort", "True"),
            q("SMT/AccessMode", "ReadOnly"),
            q("FormInfo", "Explain the field"),
            q("FormUrl", "https://example.org/spec"),
            q("Note", "see chapter 4"),
            q("LifeCycleQual", "SPEC"),
            q("unit", "per hour"),
            q("SMT/Cardinality", "ZeroToOne"),
        ]
    )

    assert result["exampleValues"] == ["2.35", "ECLASS", "IEC CDD", "UNSPSC"]
    assert result["defaultValue"] == "Medium"
    assert result["initialValue"] == "0"
    assert result["requiredLanguages"] == ["en", "de"]
    assert result["eitherOr"] == "Location"
    assert result["allowedRange"] == {"min": "1", "max": "64"}
    assert result["allowedIdShort"] == r"Policy[\d]{2,3}"
    assert result["editIdShort"] is True
    assert result["readOnly"] is True
    assert result["formInfo"] == "Explain the field"
    assert result["formUrl"] == "https://example.org/spec"
    assert result["notes"] == ["see chapter 4", "Life cycle: SPEC"]
    assert result["qualifierUnit"] == "per hour"
    assert "cardinality" not in result


def test_iec61360_value_list_becomes_non_strict_enumeration():
    result = extract_constraints(
        [],
        value_list=[
            {"value": "office", "valueId": "0173-1#07-AAS754#001"},
            {"value": "home", "valueId": "0173-1#07-AAS756#001"},
        ],
    )

    assert result["allowedValues"] == [
        {"value": "office", "label": None, "valueId": "0173-1#07-AAS754#001"},
        {"value": "home", "label": None, "valueId": "0173-1#07-AAS756#001"},
    ]
    assert result["allowedValuesStrict"] is False


def test_single_entry_value_list_is_an_example_not_an_enumeration():
    result = extract_constraints([], value_list=[{"value": "en", "valueId": None}])

    assert "allowedValues" not in result
    assert result["exampleValues"] == ["en"]


@pytest.mark.parametrize(
    ("value_format", "description", "max_length", "min_length"),
    [
        ("X..10", "up to 10 characters", 10, None),
        ("X10", "exactly 10 characters", 10, 10),
        ("NR1..7", "integer with up to 7 digits", None, None),
        ("NR2..2.1", "decimal number with up to 2 integer and 1 fractional digits", None, None),
        ("NR3..1.2E1", "number in exponent notation", None, None),
    ],
)
def test_describe_value_format(value_format, description, max_length, min_length):
    info = describe_value_format(value_format)

    assert info is not None
    assert info["description"] == description
    assert info["maxLength"] == max_length
    assert info["minLength"] == min_length


def test_value_format_is_exposed_with_length_bound():
    result = extract_constraints([], value_format="X..35")

    assert result["valueFormat"] == "X..35"
    assert result["valueFormatDescription"] == "up to 35 characters"
    assert result["maxLength"] == 35
    assert describe_value_format(None) is None


def test_parenthesised_enumeration_entries_are_not_a_pattern():
    result = extract_constraints([q("SMT/AllowedValue", "kg (kilogram);g (gram)")])

    assert [option["value"] for option in result["allowedValues"]] == [
        "kg (kilogram)",
        "g (gram)",
    ]
    assert result["allowedValuesStrict"] is True
    assert "pattern" not in result
    # A grouped alternation is still a regular expression.
    assert parse_allowed_value("(foo|bar)") == ([], "(foo|bar)")
    assert parse_allowed_value(r"[A-Z]+;\d+") == ([], r"[A-Z]+;\d+")
