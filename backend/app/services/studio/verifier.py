# SPDX-License-Identifier: MPL-2.0
"""Public buyer checks for bytes and bounded local files."""

from __future__ import annotations

from pathlib import Path

from .buyer_schema import MAX_REQUEST
from .inspection import assess_receipt, inspect_receipt
from .quantities import check_quantities
from .releases import ReleaseMismatch
from .safety import MAX_TOTAL, MIB, StudioError

__all__ = [
    "ReleaseMismatch",
    "StudioError",
    "assess_receipt",
    "check_quantity_files",
    "inspect_files",
    "inspect_receipt",
]


def _read(path: Path, limit: int) -> bytes:
    if not path.is_file():
        raise StudioError("Choose a readable, regular file for each input.")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise StudioError("The file exceeds the size limit.")
    return data


def inspect_files(original: str | Path, product: str | Path) -> dict:
    """Check a received file against the buyer's separately retained request."""
    order, received = Path(original), Path(product)
    if order.suffix.lower() != ".json":
        raise StudioError("Choose the original JSON buyer request.")
    fmt = received.suffix.lower().removeprefix(".")
    if fmt not in ("aasx", "json", "xml", "zip"):
        raise StudioError("Choose one AASX, JSON, XML or single-product buyer ZIP.")
    request = _read(order, MAX_REQUEST)
    data = _read(received, MAX_TOTAL + (2 * MIB if fmt == "zip" else 0))
    return inspect_receipt(data, fmt, request)


def check_quantity_files(
    original: str | Path, product: str | Path, agreement: str | Path
) -> dict:
    """Check a buyer ZIP against the original request and separately approved quantities."""
    order, received, terms = Path(original), Path(product), Path(agreement)
    if (
        order.suffix.lower() != ".json"
        or terms.suffix.lower() != ".json"
        or received.suffix.lower() != ".zip"
    ):
        raise StudioError(
            "Choose the request JSON, buyer ZIP and quantity agreement JSON."
        )
    return check_quantities(
        _read(order, MAX_REQUEST),
        _read(received, MAX_TOTAL + 2 * MIB),
        _read(terms, MAX_REQUEST),
    )
