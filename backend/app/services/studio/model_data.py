# SPDX-License-Identifier: MPL-2.0
"""Plain helpers for AAS JSON. No AAS SDK is imported here."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from .safety import StudioError


def issue(group: str, message: str, path: str = "", *, warning: bool = False) -> dict:
    return {
        "group": group,
        "message": message[:600],
        "path": path[:500],
        "severity": "warning" if warning else "error",
    }


def template_issues(
    findings: Iterator[tuple[str, str]], path: str, *, kind: str = "template"
) -> Iterator[dict]:
    """Keep the first 100 errors, looking ahead once to distinguish a complete list."""
    for index, (message, location) in enumerate(findings):
        if index == 100:
            yield issue(
                "template",
                f"More than 100 {kind} errors in {path}. Fix these and run the checks again.",
            )
            return
        yield issue("template", message, location)


def compact(obj: Any) -> bytes:
    try:
        return json.dumps(
            obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise StudioError(
            "The submitted model contains characters or numbers that cannot be serialized."
        ) from exc


def semantic(node: dict) -> str:
    return next((k["value"] for k in node.get("semanticId", {}).get("keys", [])), "")


def nodes(obj: Any, path: str = "") -> Iterator[tuple[str, dict]]:
    """Walk the typed tree with human-readable paths, including list positions."""
    if isinstance(obj, dict):
        if "modelType" in obj:
            yield path, obj
        for key, child in obj.items():
            if isinstance(child, (list, dict)):
                yield from nodes(child, f"{path}.{key}" if path else key)
    elif isinstance(obj, list):
        for i, child in enumerate(obj):
            yield from nodes(child, f"{path}[{i}]")


def field(sm: dict, name: str) -> dict:
    """Resolve guided Digital Nameplate v4 fields only in their declared scope."""
    items = sm.get("submodelElements", [])
    if name in {"StreetName", "StreetNo", "PostalCode", "CityName", "CountryCode"}:
        address = field(sm, "AddressInformation")
        if address.get("modelType") != "SubmodelElementCollection":
            return {}
        items = address.get("value", [])
    return next((item for item in items if item.get("idShort") == name), {})
