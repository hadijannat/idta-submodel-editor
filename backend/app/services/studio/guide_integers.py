"""Check integer property values and range endpoints without normalizing input."""

from __future__ import annotations

import re

from aas_core3_1 import verification as xsd

# The integer types used in the published guides. Both supported AAS versions
# use the same integer representations. Keep decimal template limits separate.
_FIXED_WIDTH = {
    "xs:long": xsd.is_xs_long,
    "xs:int": xsd.is_xs_int,
    "xs:short": xsd.is_xs_short,
    "xs:unsignedLong": xsd.is_xs_unsigned_long,
    "xs:unsignedInt": xsd.is_xs_unsigned_int,
    "xs:unsignedShort": xsd.is_xs_unsigned_short,
}
_INTEGER_CHECKS = {
    **_FIXED_WIDTH,
    "xs:integer": xsd.matches_xs_integer,
    "xs:positiveInteger": xsd.matches_xs_positive_integer,
    "xs:nonNegativeInteger": xsd.matches_xs_non_negative_integer,
}

# The AAS engines convert fixed-width values with int(). Match the default
# Python conversion limit in both clients without changing any input digits.
_MAX_INTEGER_DIGITS = 4300


def integer_type(value_type: str) -> bool:
    return value_type in _INTEGER_CHECKS


def excessive_digits(row: dict, key: str) -> bool:
    value = row.get(key)
    return (
        row.get("valueType") in _FIXED_WIDTH
        and isinstance(value, str)
        and len(value) - int(value.startswith(("+", "-"))) > _MAX_INTEGER_DIGITS
        and re.fullmatch(r"[+-]?[0-9]+", value) is not None
    )


def integer_length_hint(name: str) -> str:
    return (
        f"Use at most {_MAX_INTEGER_DIGITS} digits for {name}. "
        "Remove leading zeros and check the allowed range."
    )


def invalid_integer(row: dict) -> str | None:
    check = _INTEGER_CHECKS.get(row.get("valueType", ""))
    if not check or row["modelType"] not in ("Property", "Range"):
        return None
    for key in ("min", "max") if row["modelType"] == "Range" else ("value",):
        if key not in row:
            continue
        value = row[key]
        if (
            excessive_digits(row, key)
            or not isinstance(value, str)
            or not re.fullmatch(r"[+-]?[0-9]+", value)
        ):
            return key
        try:
            if not check(value):
                return key
        except ValueError:
            # The SDK converts fixed-width values to int. A long run of
            # leading zeros can exceed the runtime's conversion limit.
            return key
    return None
