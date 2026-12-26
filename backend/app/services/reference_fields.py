# SPDX-License-Identifier: MPL-2.0
"""Describe the final editable key of a reference without flattening its context."""

from __future__ import annotations

import re
from typing import Any

from basyx.aas import model


def reference_targets(**references: model.Reference | None) -> dict[str, Any]:
    """The prefix and key types come from the template, never a submitted form."""
    targets = {}
    for field, ref in references.items():
        if not ref or len(ref.key) < 2:
            continue
        if isinstance(ref, model.ModelReference) and (
            ref.key[-2].type == model.KeyTypes.SUBMODEL_ELEMENT_LIST
        ):
            kind = "list-index"
        elif ref.key[-1].type == model.KeyTypes.FRAGMENT_REFERENCE:
            kind = "fragment"
        elif isinstance(ref, model.ModelReference):
            kind = "id-short"
        else:
            continue
        targets[field] = {"kind": kind, "prefix": [key.value for key in ref.key[:-1]]}
    return {"referenceTargets": targets} if targets else {}


def reference_issue(kind: str, value: Any) -> str | None:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 2048
        or not value.isprintable()
    ):
        return "Use 1–2048 printable characters for this reference key."
    if kind == "list-index" and not re.fullmatch(r"[0-9]+", value):
        return (
            "Enter the non-negative list position as digits, starting at 0 (AASd-128)."
        )
    if kind == "id-short" and (
        len(value) > 128
        or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", value)
        or value.endswith("-")
    ):
        return "Enter the target element's idShort within the displayed model path."
    if kind == "fragment" and value.strip() != value:
        return "Enter the fragment within the referenced file without outer spaces."
    return None
