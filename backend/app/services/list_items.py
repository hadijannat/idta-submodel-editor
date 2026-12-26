# SPDX-License-Identifier: MPL-2.0
"""Resolve editable list positions to source definitions before moving any values."""

from __future__ import annotations

from typing import Any


def list_sources(items: list[dict[str, Any]], size: int) -> list[int | None]:
    """Legacy rows are positional. New rows get a fresh clone even after deletion."""
    sources = []
    used = set()
    for pos, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"List row {pos + 1} must be an object.")  # noqa: TRY004
        origin = item.get("sourceItem")
        if origin is None:
            origin = pos if pos < size else "new"
        if origin == "new":
            sources.append(None)
            continue
        if type(origin) is not int or not 0 <= origin < size or origin in used:
            raise ValueError(
                f"List row {pos + 1} has an invalid or repeated source position."
            )
        used.add(origin)
        sources.append(origin)
    return sources


def check_item_shape(
    item: dict[str, Any], definition: dict[str, Any], *, open_text_list: bool
) -> None:
    """A stale or mismatched row must not discard edits to a different definition."""
    kind = definition.get("modelType")
    if item.get("modelType") not in (None, kind):
        raise ValueError(f"Use a {kind} for this list row.")
    if item.get("valueType") not in (None, definition.get("valueType")):
        raise ValueError("This row's value type differs from its list definition.")
    for key in ("elements", "statements"):
        if item.get(key) is None:
            continue
        allowed = {e["idShort"] for e in definition.get(key) or []}
        if not isinstance(item[key], dict) or set(item[key]).difference(allowed):
            raise ValueError(
                "Some fields do not belong to this list row. Review the source row."
            )
    # Do not silently coerce a complex value or discard data of another kind.
    complex_fields = (
        "min",
        "max",
        "first",
        "second",
        "items",
        "annotations",
        "globalAssetId",
    )
    if kind == "Property" and (
        (open_text_list and isinstance(item.get("value"), (list, dict)))
        or any(item.get(k) is not None for k in complex_fields)
    ):
        raise ValueError("This list row accepts a single property value.")
