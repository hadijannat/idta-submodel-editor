# SPDX-License-Identifier: MPL-2.0
"""Preserve concrete form structure. Recipe similarity scores cannot move a draft."""

from __future__ import annotations

import re
from copy import deepcopy

from app.schemas.template_ops import ValueMigrationItem
from app.services.list_items import list_sources
from app.services.template_ops.draft_review import ReviewFindings

_IDENTITY = (
    "modelType",
    "valueType",
    "semanticId",
    "unit",
    "semanticIdListElement",
    "typeValueListElement",
    "valueTypeListElement",
    "orderRelevant",
    "supplementalSemanticIds",
    "referencePaths",
    "valueId",
)
_REFERENCES = ("semanticId", "semanticIdListElement", "valueId")
_NAME = re.compile(r"[^.\[\]]+")


def named_children(schema: dict) -> dict[str, dict | None]:
    """A duplicate idShort is ambiguous, including when both copies look alike."""
    index: dict[str, dict | None] = {}
    for elem in schema.get("elements") or []:
        name = elem["idShort"]
        index[name] = elem if name not in index else None
    return index


def row_schema(schema: dict, i: int, row: dict | None = None) -> dict | None:
    """Follow a reordered original row, a new clone, or a legacy positional row."""
    existing = schema.get("items") or []
    origin = (row or {}).get("sourceItem")
    if origin == "new":
        return schema.get("itemTemplate")
    if origin is not None:
        if type(origin) is not int or not 0 <= origin < len(existing):
            return None
        return existing[origin]
    return existing[i] if i < len(existing) else schema.get("itemTemplate")


def project(
    form: dict,
    source: dict,
    target: dict,
    moves: list[ValueMigrationItem],
    warnings: list[str],
    *,
    staged: frozenset[str] = frozenset(),
    findings: ReviewFindings | None = None,
) -> dict:
    """Copy by parent and index, recording every submitted node, even on refusal."""
    if not isinstance(form.get("elements"), dict):
        raise ValueError("Expected form elements")

    def warn(reason: str, path: str, message: str):
        if findings is not None:
            findings.add(reason, path, len(warnings))
        warnings.append(message)

    def visit(
        node: dict,
        left: dict | None,
        right: dict | None,
        path: str,
        depth: int,
    ) -> dict | None:
        if not isinstance(node, dict) or depth > 64 or len(path) > 2048:
            raise ValueError("Invalid form node")
        children, rows = node.get("elements"), node.get("items")
        if children is not None and not isinstance(children, dict):
            raise ValueError("Expected named children")
        if rows is not None and not isinstance(rows, list):
            raise ValueError("Expected list rows")
        if children is not None and rows is not None:
            raise ValueError("Conflicting form containers")

        data = {
            k: deepcopy(v) for k, v in node.items() if k not in ("elements", "items")
        }
        output = deepcopy(data)
        reason = None
        if left is None or right is None:
            reason = "missing or ambiguous path"
        elif path:
            changes = [k for k in _IDENTITY if left.get(k) != right.get(k)]
            if changes:
                reason = "changed " + ", ".join(changes)
            elif (children is not None) != (
                left.get("modelType") == "SubmodelElementCollection"
            ):
                reason = "collection shape differs"
            elif (rows is not None) != (left.get("modelType") == "SubmodelElementList"):
                reason = "list shape differs"
            for field in _REFERENCES:
                # The export model supplies nulls for missing fields. Keep
                # inherited references explicit so a null cannot erase them.
                if field not in output and left.get(field) is not None:
                    output[field] = left[field]
                if field != "valueId" and output.get(field) != right.get(field):
                    reason = reason or f"incompatible {field}"
            if left.get("modelType") == "File" and data.get("value"):
                value = data["value"]
                if not isinstance(value, str) or (
                    value not in staged
                    and value not in (source.get("supplementaryFiles") or [])
                    and not value.lower().startswith(("https://", "http://", "urn:"))
                ):
                    warn(
                        "Attachment check",
                        path,
                        f"{path} requires a separate attachment check.",
                    )
            if (
                data.get("occurrences")
                or data.get("statements")
                or data.get("annotations")
            ):
                warn(
                    "Nested values",
                    path,
                    f"{path} contains nested values that need manual review.",
                )

        if path:
            if reason:
                warn(reason, path, f"{path} could not be migrated ({reason}).")
            moves.append(
                ValueMigrationItem(
                    original_path=path,
                    original_value=data,
                    migrated_path=path if not reason else None,
                    migrated_value=deepcopy(output) if not reason else None,
                    confidence=1.0 if not reason else 0.0,
                    match_reason="exact_path" if not reason else "unmapped",
                )
            )

        # Refused parents never supply children to a different context.
        src, dst = (left or {}, right or {}) if not reason else ({}, {})
        if children is not None:
            before, after = named_children(src), named_children(dst)
            output["elements"] = {}
            for name, child in children.items():
                if not isinstance(name, str) or not _NAME.fullmatch(name):
                    raise ValueError("Invalid form element name")
                child_path = f"{path}.{name}" if path else name
                copied = visit(
                    child, before.get(name), after.get(name), child_path, depth + 1
                )
                if copied is not None:
                    output["elements"][name] = copied
        if rows is not None:
            if left is not None:
                list_sources(rows, len(left.get("items") or []))
            output["items"] = [
                visit(
                    row,
                    row_schema(src, i, row),
                    row_schema(dst, i, row),
                    f"{path}[{i}]",
                    depth + 1,
                )
                or {}
                for i, row in enumerate(rows)
            ]
        return None if reason else output

    result = visit(form, source, target, "", 0)
    if result is None:
        raise ValueError("Missing draft")
    return result
