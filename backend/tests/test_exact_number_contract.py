# SPDX-License-Identifier: MPL-2.0
"""
Cases the browser and the server must decide alike.

``frontend/src/utils/__tests__/exactNumbers.test.ts`` reads the same file.
"""

import json
from pathlib import Path

import pytest

from app.services.validation import validate_form_data
from app.utils.exact_numbers import exact_number, plain_number
from app.utils.xsd_mapping import XSD_INTEGER_BOUNDS, get_integer_bounds

CASES = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "frontend/tests/contracts/classic-numbers.json"
    ).read_text(encoding="utf-8")
)


def _id(case: dict) -> str:
    return json.dumps({key: value for key, value in case.items() if key != "plain"})[
        :80
    ]


@pytest.mark.parametrize("case", CASES["numbers"], ids=_id)
def test_a_number_is_read_alike(case):
    number = exact_number(case["text"])

    assert (None if number is None else plain_number(number)) == case["plain"]


def _built(parts: list | None) -> str | None:
    return None if parts is None else "".join(text * times for text, times in parts)


@pytest.mark.parametrize(
    "case", CASES["longNumbers"]["cases"], ids=lambda case: case["name"]
)
def test_a_long_number_is_read_alike(case):
    number = exact_number(_built(case["text"]))

    assert (None if number is None else plain_number(number)) == _built(case["plain"])


@pytest.mark.parametrize("case", CASES["order"], ids=_id)
def test_two_numbers_are_ordered_alike(case):
    a, b = exact_number(case["a"]), exact_number(case["b"])

    assert a is not None and b is not None
    assert (a > b) - (a < b) == case["order"]
    assert (b > a) - (b < a) == -case["order"]


@pytest.mark.parametrize("case", CASES["limits"], ids=_id)
def test_a_value_is_held_to_its_limits_alike(case):
    element = {
        "idShort": "Value",
        "modelType": "Property",
        "cardinality": "[0..1]",
        **{
            key: case[key]
            for key in ("valueType", "constraints", "allowedRange")
            if key in case
        },
    }

    errors, _ = validate_form_data(
        {"elements": [element]}, {"elements": {"Value": {"value": case["value"]}}}
    )

    if case["refused"] is None:
        assert errors == []
    else:
        start = (
            f"Value must be at {case['refused']['end']} {case['refused']['limit']} ("
        )
        assert [(error.code, error.message.startswith(start)) for error in errors] == [
            ("out_of_range", True)
        ], [error.message for error in errors]


def test_the_integer_types_have_the_same_limits():
    def digits(limit: int | None) -> str | None:
        return None if limit is None else str(limit)

    assert {
        xsd_type: {"min": digits(low), "max": digits(high)}
        for xsd_type, (low, high) in XSD_INTEGER_BOUNDS.items()
    } == CASES["integerLimits"]


@pytest.mark.parametrize("xsd_type", sorted(CASES["integerLimits"]))
@pytest.mark.parametrize("as_text", [False, True], ids=["number", "text"])
def test_each_integer_type_is_held_to_both_of_its_limits(xsd_type, as_text):
    # The limit itself and its neighbours on both sides, as a JSON number
    # and as text, through validation and not only through the table.
    element = {
        "idShort": "Value",
        "modelType": "Property",
        "valueType": xsd_type,
        "cardinality": "[0..1]",
    }
    limits = CASES["integerLimits"][xsd_type]
    checked = 0
    for end, word, outside in (("min", "least", -1), ("max", "most", 1)):
        if limits[end] is None:
            continue
        limit = int(limits[end])
        for value, refused in (
            (limit + outside, True),
            (limit, False),
            (limit - outside, False),
        ):
            errors, _ = validate_form_data(
                {"elements": [element]},
                {"elements": {"Value": {"value": str(value) if as_text else value}}},
            )
            assert [(error.code, error.message.split(" (")[0]) for error in errors] == (
                [("out_of_range", f"Value must be at {word} {limit}")]
                if refused
                else []
            ), value
            checked += 1
    assert checked == 3 * sum(limit is not None for limit in limits.values())


@pytest.mark.parametrize("xsd_type", CASES["notIntegerTypes"])
def test_the_other_types_have_no_integer_limits(xsd_type):
    assert get_integer_bounds(xsd_type) is None
