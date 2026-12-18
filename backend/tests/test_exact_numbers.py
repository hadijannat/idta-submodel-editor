# SPDX-License-Identifier: MPL-2.0
"""Reading numbers exactly and within a length limit."""

import time
from decimal import Decimal, localcontext

import pytest

from app.utils.exact_numbers import (
    MAX_DIGITS,
    MAX_SAFE_INTEGER,
    exact_integer,
    exact_number,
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


def test_the_longest_numbers_that_can_be_written_are_read():
    assert exact_number("9" * MAX_DIGITS) == Decimal("9" * MAX_DIGITS)
    # Not -Decimal(...): arithmetic rounds to the context precision.
    assert exact_number("-" + "9" * MAX_DIGITS) == Decimal("-" + "9" * MAX_DIGITS)
    assert exact_integer("-" + "9" * MAX_DIGITS) == -int("9" * MAX_DIGITS)
    assert exact_number(f"1e{MAX_DIGITS - 1}") == Decimal(10) ** (MAX_DIGITS - 1)
    assert exact_number(f"1e-{MAX_DIGITS}") == Decimal(1).scaleb(-MAX_DIGITS)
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
