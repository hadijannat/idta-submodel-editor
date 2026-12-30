# SPDX-License-Identifier: MPL-2.0
"""Opt-in writer profiles for receiver compatibility. The canonical model never changes."""

from __future__ import annotations

from typing import Any

from .model_data import compact
from .safety import MAX_MODEL, StudioError

BASYX_JAVA = "basyx-java-explicit-order"
EXPLICIT_INSTANCE = "aasx-json-explicit-instance"
_FORMATS = {BASYX_JAVA: ("aasx-json", "aasx-xml"), EXPLICIT_INSTANCE: ("aasx-json",)}
_FLAG = "orderRelevant"
# Compact bytes added per default: ',"orderRelevant":true' (the dict is never empty).
_GROWTH = len(compact({_FLAG: True})) - 1


def _explicit(node: Any) -> tuple[Any, int]:
    """Copy only the containers on a path to an omitted list default."""
    if isinstance(node, list):
        items = [_explicit(child) for child in node]
        added = sum(n for _, n in items)
        return ([child for child, _ in items] if added else node), added
    if not isinstance(node, dict):
        return node, 0
    copy, added = node, 0
    for key, child in node.items():
        new, n = _explicit(child)
        if n:
            copy = dict(node) if copy is node else copy
            copy[key], added = new, added + n
    if node.get("modelType") == "SubmodelElementList" and _FLAG not in node:
        copy = dict(node) if copy is node else copy
        copy[_FLAG], added = True, added + 1
    return copy, added


def _delta(original: Any, derived: Any) -> int:
    """Count added defaults. Reject every other difference, type or key order."""
    if original is derived:
        return 0
    if type(original) is not type(derived):
        raise StudioError(
            "The writer profile changed a value type. Download was blocked."
        )
    if isinstance(original, list):
        if len(original) != len(derived):
            raise StudioError(
                "The writer profile changed a list. Download was blocked."
            )
        return sum(_delta(a, b) for a, b in zip(original, derived))
    if isinstance(original, dict):
        keys, derived_keys = list(original), list(derived)
        if derived_keys == keys:
            extra = 0
        elif (
            derived_keys == keys + [_FLAG]
            and original.get("modelType") == "SubmodelElementList"
            and _FLAG not in original
            and derived[_FLAG] is True
        ):
            extra = 1
        else:
            raise StudioError(
                "The writer profile changed an object. Download was blocked."
            )
        return extra + sum(_delta(original[k], derived[k]) for k in keys)
    if original != derived:
        raise StudioError("The writer profile changed a value. Download was blocked.")
    return 0


def _instance_kinds(obj: dict) -> tuple[dict, int]:
    """Only submodels directly in the environment can receive this default."""
    submodels = obj.get("submodels", [])
    if not isinstance(submodels, list) or not all(
        type(sm) is dict and sm.get("modelType") == "Submodel" for sm in submodels
    ):
        raise StudioError("The writer profile requires valid submodels.")
    added = sum("kind" not in sm for sm in submodels)
    if not added:
        return obj, 0
    values = [
        sm if "kind" in sm else {**sm, "kind": "Instance"} for sm in submodels
    ]
    return {**obj, "submodels": values}, added


def prepare_for_writer(
    obj: dict, profile: object, fmt: str, *, target: str | None = None
) -> tuple[dict, int]:
    """Return a writer-ready copy and the number of defaults made explicit."""
    if profile is None:
        return obj, 0
    if type(profile) is not str or profile not in _FORMATS:
        raise StudioError("Unknown writer profile. Download was blocked.")
    if type(fmt) is not str or fmt not in _FORMATS[profile]:
        raise StudioError("The writer profile does not support this format.")
    if type(obj) is not dict:
        raise StudioError("The writer profile needs a model object.")
    if profile == EXPLICIT_INSTANCE:
        if target != "3.1":
            raise StudioError("Explicit instance kinds require AAS 3.1.")
        derived, added = _instance_kinds(obj)
        growth = len(compact({"kind": "Instance"})) - 1
    else:
        derived, added = _explicit(obj)
        if _delta(obj, derived) != added:
            raise StudioError(
                "The writer profile count did not match. Download was blocked."
            )
        growth = _GROWTH
    size = len(compact(derived))
    if added and size != len(compact(obj)) + added * growth:
        raise StudioError(
            "The writer profile size did not match. Download was blocked."
        )
    if size > MAX_MODEL:
        raise StudioError("The model is too large after applying the writer profile.")
    return derived, added
