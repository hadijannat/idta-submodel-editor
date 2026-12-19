# SPDX-License-Identifier: MPL-2.0
"""Reading numbers exactly and within a length limit."""

import itertools
import os
import re
import subprocess
import sys
import time
from decimal import Decimal, localcontext
from pathlib import Path
from random import Random

import pytest

from app.utils import exact_numbers
from app.utils.exact_numbers import (
    MAX_DIGITS,
    MAX_EXPONENT,
    MAX_SAFE_INTEGER,
    exact_integer,
    exact_number,
    is_whole,
    json_integer,
    plain_number,
)
from app.utils.xsd_mapping import XSD_RANGE_CONSTRAINTS, get_integer_bounds


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("9007199254740993", Decimal("9007199254740993")),
        (9007199254740993, Decimal("9007199254740993")),
        ("18446744073709551615", Decimal(2**64 - 1)),
        (" 42 ", Decimal(42)),
        ("+7", Decimal(7)),
        ("-0", Decimal(0)),
        ("1e3", Decimal(1000)),
        ("1E-3", Decimal("0.001")),
        (".5", Decimal("0.5")),
        ("5.", Decimal(5)),
        (0.1, Decimal("0.1")),
        (1e22, Decimal(10) ** 22),
        (2.5, Decimal("2.5")),
        (Decimal("0.10"), Decimal("0.1")),
        (
            "0.1000000000000000055511151231257827",
            Decimal("0.1000000000000000055511151231257827"),
        ),
    ],
)
def test_a_number_is_read_without_rounding(value, expected):
    number = exact_number(value)

    assert number == expected
    assert isinstance(number, Decimal)


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        False,
        "",
        "   ",
        "abc",
        "0x10",
        "1,5",
        "1 000",
        "Infinity",
        "-Infinity",
        "inf",
        "NaN",
        "sNaN",
        float("inf"),
        float("-inf"),
        float("nan"),
        Decimal("Infinity"),
        Decimal("NaN"),
        Decimal("sNaN"),
        b"1",
        [1],
        {"value": 1},
    ],
)
def test_what_is_not_a_finite_number_is_none(value):
    assert exact_number(value) is None


@pytest.mark.parametrize(
    "text",
    [
        "1_000",
        "1e1_0",
        "\uff11\uff12\uff13",  # full-width digits
        "\u0661\u0662\u0663",  # Arabic-Indic digits
        "1e\u0664",
        "1e+\u0664\u0660\u0661",
        "0x10",
        "1e+",
        "--1",
        "1 2",
    ],
)
def test_only_the_digits_0_to_9_make_a_number(text):
    # Decimal and float read some of these. The browser reads none of them.
    assert exact_number(text) is None
    assert exact_integer(text) is None


def test_an_exponent_moves_the_point_by_a_bounded_number_of_places():
    assert exact_number(f"1e{MAX_EXPONENT}") == Decimal(10) ** MAX_EXPONENT
    assert exact_number(f"-1E+{MAX_EXPONENT}") == -(Decimal(10) ** MAX_EXPONENT)
    assert exact_number(f"1e-{MAX_EXPONENT}") == Decimal(1).scaleb(-MAX_EXPONENT)
    assert exact_integer(f"1e{MAX_EXPONENT}") == 10**MAX_EXPONENT
    assert exact_number(f"0e{MAX_EXPONENT}") == 0
    assert exact_number("1e000400") == Decimal(10) ** 400
    # Every finite double has a smaller exponent.
    assert exact_number(1.7976931348623157e308) == Decimal("1.7976931348623157e308")
    assert exact_number(5e-324) == Decimal("5e-324")


@pytest.mark.parametrize(
    "value",
    [
        f"1e{MAX_EXPONENT + 1}",
        f"1E+{MAX_EXPONENT + 1}",
        f"-1e{MAX_EXPONENT + 1}",
        f"1e-{MAX_EXPONENT + 1}",
        f"0e{MAX_EXPONENT + 1}",
        "1e4299",
        "-1E+4299",
        "1e-4300",
        "1e0000400",
        Decimal("1E+4299"),
        Decimal(1).scaleb(-(MAX_EXPONENT + 1)),
    ],
)
def test_a_short_text_cannot_stand_for_a_long_number(value):
    assert exact_number(value) is None
    assert exact_integer(value) is None


def test_the_digit_limit_follows_the_interpreter():
    script = (
        "from app.utils.exact_numbers import MAX_DIGITS, exact_integer, plain_number\n"
        "print(MAX_DIGITS, exact_integer('9' * 1001), len(plain_number(10 ** 999)))"
    )
    for setting, expected in (
        ("1000", "1000 None 1000"),
        ("0", "4300 "),
        ("", "4300 "),
    ):
        env = {**os.environ, "PYTHONINTMAXSTRDIGITS": setting}
        if not setting:
            env.pop("PYTHONINTMAXSTRDIGITS")
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            cwd=Path(__file__).resolve().parents[1],
            env={**env, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
            check=True,
        )
        assert result.stdout.startswith(expected), (setting, result.stdout[:40])


def test_the_longest_numbers_that_can_be_written_are_read():
    assert exact_number("9" * MAX_DIGITS) == Decimal("9" * MAX_DIGITS)
    # Not -Decimal(...): arithmetic rounds to the context precision.
    assert exact_number("-" + "9" * MAX_DIGITS) == Decimal("-" + "9" * MAX_DIGITS)
    assert exact_integer("-" + "9" * MAX_DIGITS) == -int("9" * MAX_DIGITS)
    assert exact_number(int("9" * MAX_DIGITS)) == Decimal("9" * MAX_DIGITS)
    assert exact_number("0." + "0" * (MAX_DIGITS - 2) + "1") is not None


@pytest.mark.parametrize(
    "value",
    [
        "1" + "0" * MAX_DIGITS,
        f"1e{MAX_DIGITS}",
        f"1e-{MAX_DIGITS + 1}",
        "1e2000000",
        "1e999999999",
        "1e-999999999",
        "0e999999999",
        "9" * (MAX_DIGITS + 3),
        # Too long to read, whatever it would amount to.
        "0" * (MAX_DIGITS + 3) + "7",
        "0" * 2200 + "." + "0" * 2200 + "1",
        " " * 10 + "9" * (MAX_DIGITS + 3),
        "0." + "0" * (MAX_DIGITS + 2) + "1",
        pytest.param(10**MAX_DIGITS, id="int-over-limit"),
        pytest.param(-(10**MAX_DIGITS), id="negative-int-over-limit"),
        pytest.param(2**20000, id="int-of-20000-bits"),
        Decimal("1e2000000"),
        Decimal("1e-2000000"),
        Decimal(1).scaleb(MAX_DIGITS),
    ],
)
def test_a_number_that_would_expand_past_the_limit_is_none(value):
    started = time.perf_counter()

    assert exact_number(value) is None
    assert exact_integer(value) is None
    assert time.perf_counter() - started < 1


def test_reading_does_not_depend_on_the_decimal_context():
    wide = "1234567890" * 40
    with localcontext() as context:
        context.prec = 5

        assert exact_number(wide) == Decimal(wide)
        assert exact_integer(wide) == int(wide)
        assert exact_integer(wide + ".000") == int(wide)
        assert exact_integer(wide + ".001") is None
        assert exact_number("-" + wide) == Decimal("-" + wide)
        assert plain_number(Decimal(wide + ".50")) == wide + ".5"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("9007199254740993", 9007199254740993),
        ("-9223372036854775808", -(2**63)),
        ("7.0", 7),
        ("1e3", 1000),
        (5.0, 5),
        (Decimal("12.000"), 12),
        ("9" * MAX_DIGITS, int("9" * MAX_DIGITS)),
    ],
)
def test_a_whole_number_is_read_as_an_integer(value, expected):
    result = exact_integer(value)

    assert result == expected
    assert type(result) is int


@pytest.mark.parametrize(
    "value",
    [
        "9007199254740993.5",
        "1.5",
        0.5,
        "1e-1",
        Decimal("0.1"),
        "abc",
        None,
        True,
        "NaN",
    ],
)
def test_what_is_not_a_whole_number_is_none(value):
    assert exact_integer(value) is None


@pytest.mark.parametrize(
    ("number", "text"),
    [
        (Decimal("1E+2"), "100"),
        (Decimal("0.50"), "0.5"),
        (Decimal("1.0"), "1"),
        (Decimal("-0"), "0"),
        (Decimal("-0.0"), "0"),
        (Decimal("0E+5"), "0"),
        (Decimal("1E-7"), "0.0000001"),
        (Decimal("-2.500"), "-2.5"),
        (Decimal("100"), "100"),
        (Decimal(2**64 - 1), "18446744073709551615"),
        (
            Decimal("0.1000000000000000055511151231257827"),
            "0.1000000000000000055511151231257827",
        ),
        (2**64 - 1, "18446744073709551615"),
        (-5, "-5"),
    ],
)
def test_a_number_is_written_in_plain_digits(number, text):
    assert plain_number(number) == text
    assert exact_number(text) == number


@pytest.mark.parametrize("value", [0, 1, -1, MAX_SAFE_INTEGER, -MAX_SAFE_INTEGER])
def test_a_safe_integer_is_sent_as_a_number(value):
    assert json_integer(value) == value
    assert type(json_integer(value)) is int


@pytest.mark.parametrize(
    "value",
    [
        MAX_SAFE_INTEGER + 1,
        -MAX_SAFE_INTEGER - 1,
        2**53 + 1,
        2**63 - 1,
        -(2**63),
        2**64 - 1,
    ],
)
def test_an_unsafe_integer_is_sent_as_digits(value):
    assert json_integer(value) == str(value)


def test_the_safe_limit_is_the_browser_limit():
    assert MAX_SAFE_INTEGER == 9007199254740991
    assert float(MAX_SAFE_INTEGER) == MAX_SAFE_INTEGER
    assert float(MAX_SAFE_INTEGER + 2) != MAX_SAFE_INTEGER + 2


@pytest.mark.parametrize(
    ("xsd_type", "expected"),
    [
        ("xs:long", (-(2**63), 2**63 - 1)),
        ("xs:unsignedLong", (0, 2**64 - 1)),
        ("xsd:long", (-(2**63), 2**63 - 1)),
        (" xs:int ", (-(2**31), 2**31 - 1)),
        ("xs:short", (-32768, 32767)),
        ("xs:byte", (-128, 127)),
        ("xs:unsignedInt", (0, 4294967295)),
        ("xs:unsignedShort", (0, 65535)),
        ("xs:unsignedByte", (0, 255)),
        ("xs:integer", (None, None)),
        ("xs:nonNegativeInteger", (0, None)),
        ("xs:positiveInteger", (1, None)),
        ("xs:nonPositiveInteger", (None, 0)),
        ("xs:negativeInteger", (None, -1)),
    ],
)
def test_integer_types_have_exact_limits(xsd_type, expected):
    assert get_integer_bounds(xsd_type) == expected


@pytest.mark.parametrize(
    "xsd_type",
    [None, "xs:string", "xs:decimal", "xs:double", "xs:float", "xs:gYear", ""],
)
def test_other_types_have_no_integer_limits(xsd_type):
    assert get_integer_bounds(xsd_type) is None


def test_the_limits_sent_to_the_browser_agree_with_the_exact_ones():
    for xsd_type, sent in XSD_RANGE_CONSTRAINTS.items():
        assert get_integer_bounds(xsd_type) == (sent["min"], sent["max"]), xsd_type
        for limit in sent.values():
            assert limit is None or abs(limit) <= MAX_SAFE_INTEGER, xsd_type


NOT_NUMBERS = [
    pytest.param("1" * (MAX_DIGITS + 1) + "x", id="digits-and-a-letter"),
    pytest.param("1" * MAX_DIGITS + "e", id="digits-and-an-open-exponent"),
    pytest.param("1" * (MAX_DIGITS - 7) + "e+1234567", id="digits-and-a-long-exponent"),
    pytest.param("1" * 2150 + "." + "1" * 2150 + "x", id="places-and-a-letter"),
    pytest.param("." + "1" * MAX_DIGITS + "x", id="point-first-and-a-letter"),
    pytest.param("1" * MAX_DIGITS + ".x", id="point-last-and-a-letter"),
    pytest.param("1" * 2150 + "." + "1" * 2149 + "..", id="two-points"),
    pytest.param("1" * (MAX_DIGITS - 1) + "\u0661", id="a-digit-of-another-script"),
    pytest.param("1" * (MAX_DIGITS - 6) + "e0000001", id="seven-exponent-digits"),
]


@pytest.mark.parametrize("text", NOT_NUMBERS)
def test_long_text_that_is_not_a_number_is_refused_at_once(text):
    # With a pattern that could split a run of digits at any place, each of
    # these took a fifth of a second: four seconds for the twenty readings.
    assert len(text.strip()) <= MAX_DIGITS + 2
    started = time.perf_counter()

    for _ in range(20):
        assert exact_number(text) is None
        assert exact_integer(text) is None
        assert is_whole(text) is False

    assert time.perf_counter() - started < 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("7", True),
        (7, True),
        ("7.000", True),
        ("7e2", True),
        ("70e-1", True),
        ("-0", True),
        ("9" * MAX_DIGITS, True),
        ("9" * (MAX_DIGITS - 1) + ".0", True),
        ("7.5", False),
        ("75e-2", False),
        ("9" * (MAX_DIGITS - 1) + ".5", False),
        ("9" * (MAX_DIGITS + 1), False),
        ("", False),
        ("seven", False),
        (None, False),
        (True, False),
        (float("inf"), False),
        ("1e401", False),
    ],
)
def test_a_whole_number_is_recognised_without_converting_it(value, expected):
    assert is_whole(value) is expected
    assert (exact_integer(value) is not None) is expected


@pytest.mark.parametrize(
    "text",
    [
        "-0." + "0" * (MAX_DIGITS - 1) + "1",
        "+0." + "0" * (MAX_DIGITS - 1) + "1",
        "9" * 10 + "." + "1" * MAX_DIGITS,
        "1e0000001",
        "1e+0000400",
        "1e-0000001",
    ],
    ids=["negative-places", "signed-places", "digits-and-places", "e7", "e+7", "e-7"],
)
def test_text_past_the_written_limits_is_not_read(text):
    # At most MAX_DIGITS + 2 characters, and an exponent of at most six digits.
    assert exact_number(text) is None


def test_the_written_limits_are_the_last_that_are_read():
    assert exact_number("0." + "0" * (MAX_DIGITS - 1) + "1") is not None
    assert exact_number("-" + "9" * MAX_DIGITS) is not None
    assert exact_number("-" + "9" * MAX_DIGITS + ".") is not None
    assert exact_number("-" + "9" * MAX_DIGITS + ".0") is None
    assert exact_number("1e000400") == Decimal(10) ** 400
    assert exact_number("1e+00400") == Decimal(10) ** 400


def _read_by_its_digits(text: str) -> Decimal | None:
    """What ``exact_number`` reads from text, with the exponent the number gives."""
    text = text.strip()
    written = exact_numbers._NUMBER.fullmatch(text)
    if not text or len(text) > MAX_DIGITS + 2 or not written:
        return None
    if written.group(1) and abs(int(written.group(1))) > MAX_EXPONENT:
        return None
    number = Decimal(text)
    exponent = number.as_tuple().exponent
    assert isinstance(exponent, int)
    if number.adjusted() >= MAX_DIGITS or exponent < -MAX_DIGITS:
        return None
    return number


def test_the_exponent_counted_in_the_text_is_the_exponent_of_the_number():
    # The places after the point are counted in the text, which costs less
    # than asking the number for its digits. Both must refuse the same texts.
    random = Random(20261219)
    near = (0, 1, 2, 399, 400, 401, 4298, 4299, 4300, 4301)

    def digits(most):
        count = random.choice((0, 1, 2, 3, 17, most - 1, most, most + 1))
        return "".join(random.choice("0123456789") for _ in range(max(count, 0)))

    read = refused = 0
    texts = [
        text
        for length in range(6)
        for text in map("".join, itertools.product("019.eE+-", repeat=length))
    ]
    for _ in range(4000):
        most = random.choice((3, 40, 4300 - random.choice(near[:6]), 4300))
        whole, places = digits(most), digits(random.choice((3, 4300, 4300 - 400)))
        point = random.choice(("", ".", "."))
        exponent = random.choice(("", "", "e", "E")) and (
            random.choice("eE")
            + random.choice(("", "+", "-"))
            + "0" * random.choice((0, 0, 1, 3))
            + str(random.choice(near))
        )
        sign = random.choice(("", "", "+", "-"))
        texts.append(sign + whole + point + (places if point else "") + exponent)
    for text in texts:
        expected, found = _read_by_its_digits(text), exact_number(text)
        if expected is None:
            assert found is None, text[:40]
            refused += 1
        else:
            assert found is not None, text[:40]
            assert found.as_tuple() == expected.as_tuple(), text[:40]
            read += 1
    assert read > 2000 and refused > 2000, (read, refused)


def test_the_pattern_reads_what_the_plain_one_read():
    # The plain form is easy to check by eye and slow on text that is not a
    # number. The form in use must take the same texts and the same exponent.
    plain = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE]([+-]?[0-9]{1,6}))?")
    texts = 0
    for length in range(6):
        for letters in itertools.product("019.eE+-x ", repeat=length):
            text = "".join(letters)
            expected, found = (
                plain.fullmatch(text),
                exact_numbers._NUMBER.fullmatch(text),
            )
            assert (expected is None) == (found is None), text
            if expected:
                assert expected.group(1) == found.group(1), text
            texts += 1
    for text in (
        "1e123456",
        "1e1234567",
        "12.34e-000056",
        "1.e5",
        ".5E+7",
        "1.2.3",
        "1e5.0",
    ):
        expected, found = plain.fullmatch(text), exact_numbers._NUMBER.fullmatch(text)
        assert (expected is None) == (found is None), text
        assert expected is None or expected.group(1) == found.group(1), text
    assert texts == 111_111


def test_the_space_around_a_number_is_what_the_browser_removes_too():
    # frontend/src/utils/exactNumbers.ts lists these code points one by one.
    space = [code for code in range(0x3002) if chr(code).strip() == ""]

    assert space == [
        *range(0x09, 0x0E),
        *range(0x1C, 0x21),
        0x85,
        0xA0,
        0x1680,
        *range(0x2000, 0x200B),
        0x2028,
        0x2029,
        0x202F,
        0x205F,
        0x3000,
    ]
    assert all(exact_number(chr(code) + "5" + chr(code)) == 5 for code in space)
    assert exact_number("\ufeff5") is None


# --------------------------------------------------------------------------
# Integers that arrive as JSON numbers
# --------------------------------------------------------------------------

LONGEST = 10**MAX_DIGITS - 1


@pytest.mark.parametrize(
    "value",
    [0, 1, -1, 2**53 + 1, -(2**64), LONGEST, -LONGEST],
    ids=["0", "1", "-1", "above-safe", "below-64-bit", "longest", "-longest"],
)
def test_an_integer_is_read_as_its_text_is(value):
    assert exact_number(value) == exact_number(str(value)) == Decimal(value)
    assert exact_integer(value) == value
    assert type(exact_integer(value)) is int
    assert is_whole(value) is True


@pytest.mark.parametrize(
    "value",
    [LONGEST + 1, -LONGEST - 1, 10**5000, -(10**5000)],
    ids=["one-digit-more", "-one-digit-more", "5000-digits", "-5000-digits"],
)
def test_an_integer_with_too_many_digits_is_not_read(value):
    assert exact_number(value) is None
    assert exact_integer(value) is None
    assert is_whole(value) is False


@pytest.mark.parametrize("value", [True, False])
def test_a_boolean_is_not_read_as_an_integer(value):
    assert exact_number(value) is None
    assert exact_integer(value) is None
    assert is_whole(value) is False


def test_an_integer_is_judged_by_its_size_and_not_converted():
    # A JSON number is an integer already. Turning 4300 digits into a decimal
    # or into text costs a quarter of a millisecond each time, which made
    # 20,000 such values take fourteen seconds to check.
    started = time.perf_counter()

    for _ in range(20_000):
        assert is_whole(LONGEST) is True
        assert exact_integer(-LONGEST) == -LONGEST

    assert time.perf_counter() - started < 1


def test_an_integer_of_any_length_is_refused_before_it_is_converted():
    # Reachable where the interpreter's own limit on digits is switched off.
    # Converting two million digits takes seconds.
    huge = 10**2_000_000
    started = time.perf_counter()

    for value in (huge, -huge) * 50:
        assert exact_number(value) is None
        assert exact_integer(value) is None
        assert is_whole(value) is False

    assert time.perf_counter() - started < 1
