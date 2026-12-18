# SPDX-License-Identifier: MPL-2.0
"""
Read numbers from templates and form data without rounding them.

A float holds every integer only up to 2**53. ``9007199254740993`` becomes
``9007199254740992`` on the way through one, and so does any ``xs:long`` or
``xs:unsignedLong`` near its limit. The classic editor therefore reads,
compares and writes numbers as decimals.

Text is bounded before it is converted. ``1e2000000`` is nine characters and
expands to two million digits.
"""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from typing import Any

# Python refuses to convert longer digit strings to an integer or back, so a
# longer number could be read and then not written.
MAX_DIGITS = 4300

# Integers beyond this are rounded when a browser reads them as a JSON number.
MAX_SAFE_INTEGER = 2**53 - 1


def exact_number(value: Any) -> Decimal | None:
    """
    Return the finite number a value stands for, or None.

    None is returned for a blank, a boolean, text that is not a number,
    infinity, NaN, and a number with more than ``MAX_DIGITS`` digits before or
    after the decimal point.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            return None
        number = Decimal(repr(value))
    else:
        text = str(value).strip()
        if not text or len(text) > MAX_DIGITS + 2:
            return None
        try:
            number = Decimal(text)
        except InvalidOperation:
            return None
    exponent = number.as_tuple().exponent
    if not isinstance(exponent, int):  # infinity or NaN
        return None
    # Checked on the exponent alone, before anything expands the number.
    if number.adjusted() >= MAX_DIGITS or exponent < -MAX_DIGITS:
        return None
    return number


def exact_integer(value: Any) -> int | None:
    """Return the whole number a value stands for, or None."""
    number = exact_number(value)
    if number is None or number != number.to_integral_value():
        return None
    return int(number)


def plain_number(number: Decimal | int) -> str:
    """
    Write a number in plain decimal digits, without trailing zeros.

    ``1E+2`` becomes ``100`` and ``0.50`` becomes ``0.5``. The digits are
    edited as text: ``Decimal.normalize`` would round to the context precision.
    """
    if isinstance(number, int):
        return str(number)
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def json_integer(value: int) -> int | str:
    """
    Return an integer as it can be sent to a browser.

    A browser reads a JSON number as a double, so an integer beyond
    ``MAX_SAFE_INTEGER`` is sent as its digits.
    """
    return value if -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER else str(value)
