# SPDX-License-Identifier: MPL-2.0
"""
Read numbers from templates and form data without rounding them.

A float holds every integer only up to 2**53. ``9007199254740993`` becomes
``9007199254740992`` on the way through one, and so does any ``xs:long`` or
``xs:unsignedLong`` near its limit. The classic editor therefore reads,
compares and writes numbers as decimals.

Text is bounded before it is converted. ``1e2000000`` is nine characters and
expands to two million digits. An exponent may therefore move the decimal
point by ``MAX_EXPONENT`` places at most, so that no short text becomes a long
number: a list of thousands of such values would otherwise cost far more to
check and to write than it cost to send.
"""

from __future__ import annotations

import math
import re
import sys
from decimal import Decimal, InvalidOperation
from typing import Any

# Python refuses to convert longer digit strings to an integer or back, so a
# longer number could be read and then not written. An installation may set
# that limit lower, and then the lower one applies.
MAX_DIGITS = min(4300, sys.get_int_max_str_digits() or 4300)

# The largest xs:double is about 1.8e308 and the smallest about 4.9e-324.
MAX_EXPONENT = 400

# Plain or scientific notation in the digits 0 to 9, as the browser reads it.
# ``Decimal`` alone would also take ``1_000`` and digits of other scripts.
# A run of digits is taken whole and never given back (``++``): with an
# optional point between two plain runs, text that is not a number was tried
# again at every split, a fifth of a second for 4300 digits and a letter.
_NUMBER = re.compile(
    r"[+-]?(?:[0-9]++(?:\.[0-9]*+)?|\.[0-9]++)(?:[eE]([+-]?[0-9]{1,6}))?"
)

# Integers beyond this are rounded when a browser reads them as a JSON number.
MAX_SAFE_INTEGER = 2**53 - 1

# The first integer with more than ``MAX_DIGITS`` digits.
_TOO_LONG = 10**MAX_DIGITS


def _fits(value: int) -> bool:
    """
    Whether an integer has at most ``MAX_DIGITS`` digits.

    Two comparisons. Counting the digits would write them out, and writing
    4300 digits costs as much as checking a hundred ordinary values.
    """
    return -_TOO_LONG < value < _TOO_LONG


def exact_number(value: Any) -> Decimal | None:
    """
    Return the finite number a value stands for, or None.

    None is returned for a blank, a boolean, text that is not a number in
    the digits 0 to 9, infinity, NaN, a number with more than ``MAX_DIGITS``
    digits before or after the decimal point, and a number written with an
    exponent beyond ``MAX_EXPONENT``.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        # Decided before the conversion, which is the costly step for an
        # integer that arrived as a JSON number.
        return Decimal(value) if _fits(value) else None
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        text = repr(value)
    elif isinstance(value, (str, Decimal)):
        text = str(value).strip()
    else:
        # A list or an object is not a number. Writing it out to find that
        # out would write out every long integer inside it.
        return None
    if not text or len(text) > MAX_DIGITS + 2:
        return None
    written = _NUMBER.fullmatch(text)
    if not written:
        return None
    exponent = int(written.group(1)) if written.group(1) else 0
    if abs(exponent) > MAX_EXPONENT:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:  # pragma: no cover - the pattern admits only numbers
        return None
    # The exponent of the number is the written one less the places after
    # the point. It is counted in the text: asking the number for it would
    # lay out every one of its digits.
    point = text.find(".")
    if point >= 0:
        end = written.start(1) - 1 if written.group(1) else len(text)
        exponent -= end - point - 1
    # Checked on the exponent alone, before anything expands the number.
    if number.adjusted() >= MAX_DIGITS or exponent < -MAX_DIGITS:
        return None
    return number


def is_whole(value: Any) -> bool:
    """
    Whether a value stands for a whole number.

    Decided on the decimal number. Converting 4300 digits to an integer only
    to learn that it can be done costs a hundred times as much.
    """
    if isinstance(value, int):
        # Already whole: only its length is in question.
        return not isinstance(value, bool) and _fits(value)
    number = exact_number(value)
    return number is not None and number == number.to_integral_value()


def exact_integer(value: Any) -> int | None:
    """Return the whole number a value stands for, or None."""
    if isinstance(value, int):
        return value if not isinstance(value, bool) and _fits(value) else None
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
