"""Read the RFC 5545 envelope of an attached production calendar as inert data."""

from __future__ import annotations

import io
import re
from collections.abc import Iterator


def _lines(data: bytes) -> Iterator[str]:
    """Unfold before decoding. A UTF-8 character may straddle folded lines."""
    pending = bytearray()
    for part in io.BytesIO(data):
        line = part.removesuffix(b"\n").removesuffix(b"\r")
        if not line or re.search(rb"[\x00-\x08\x0a-\x1f\x7f]", line):
            raise ValueError
        if line.startswith((b" ", b"\t")):
            if not pending:
                raise ValueError
            pending.extend(line[1:])
        else:
            if pending:
                yield pending.decode("utf-8")
            pending = bytearray(line)
    if pending:
        yield pending.decode("utf-8")


def check_calendar(data: bytes) -> None:
    """Check structure only. Never dereference a URI, expand a rule or run an alarm.

    RFC 5545 sections 3.1 and 3.4. Bound nested components and physical size
    independently. The caller enforces the same byte limit as other attachments.
    """
    stack: list[str] = []
    header: set[str] = set()
    component = False
    for line in _lines(data):
        left, colon, value = line.partition(":")
        name, params, _ = left.partition(";")
        if not colon or not re.fullmatch(r"[a-zA-Z0-9-]+", name):
            raise ValueError
        name = name.upper()
        if name in ("BEGIN", "END"):
            if params or not re.fullmatch(r"[a-zA-Z0-9-]{1,128}", value):
                raise ValueError
            kind = value.upper()
            if name == "BEGIN":
                if not stack:
                    if kind != "VCALENDAR":
                        raise ValueError
                    header.clear()
                    component = False
                elif kind == "VCALENDAR" or len(stack) >= 16:
                    raise ValueError
                else:
                    component = True
                stack.append(kind)
            else:
                if not stack or stack.pop() != kind:
                    raise ValueError
                if not stack and (header != {"VERSION", "PRODID"} or not component):
                    raise ValueError
        elif not stack:
            raise ValueError
        elif len(stack) == 1 and name in ("VERSION", "PRODID"):
            if (
                name in header
                or not value.strip()
                or (name == "VERSION" and value != "2.0")
            ):
                raise ValueError
            header.add(name)
    if stack or not component:
        raise ValueError
