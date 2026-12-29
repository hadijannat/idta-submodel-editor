# SPDX-License-Identifier: MPL-2.0
"""Validate the original list rows that a sparse Classic draft keeps on export."""

from __future__ import annotations

from typing import Any

from app.services.list_items import list_sources
from app.services.template_constraints import normalize_cardinality


def generate_element_defaults(element: dict[str, Any]) -> dict[str, Any]:
    def with_semantic_defaults(defaults: dict[str, Any]) -> dict[str, Any]:
        return {
            **defaults,
            "semanticId": element.get("semanticId"),
            "valueId": element.get("valueId"),
            "semanticIdListElement": element.get("semanticIdListElement"),
        }

    model_type = element.get("modelType")

    if model_type == "Property":
        return with_semantic_defaults(
            {"value": json_safe_value(element.get("value")) if element.get("value") is not None else ""}
        )

    if model_type == "MultiLanguageProperty":
        value = element.get("value")
        return with_semantic_defaults({"value": value if isinstance(value, dict) else {}})

    if model_type == "SubmodelElementCollection":
        return with_semantic_defaults(
            {
                "elements": {
                    str(child.get("idShort")): generate_element_defaults(child)
                    for child in element.get("elements", []) or []
                    if isinstance(child, dict)
                }
            }
        )

    if model_type == "SubmodelElementList":
        return with_semantic_defaults(
            {
                "items": [
                    generate_element_defaults(item)
                    for item in element.get("items", []) or []
                    if isinstance(item, dict)
                ],
                "semanticIdListElement": element.get("semanticIdListElement"),
            }
        )

    if model_type == "File":
        return with_semantic_defaults(
            {
                "value": json_safe_value(element.get("value")) if element.get("value") is not None else "",
                "contentType": element.get("contentType") or "",
            }
        )

    if model_type == "Blob":
        return with_semantic_defaults(
            {
                "value": json_safe_value(element.get("value")) if element.get("value") is not None else "",
                "contentType": element.get("contentType") or "application/octet-stream",
                "valueEncoding": element.get("valueEncoding") or "utf-8",
            }
        )

    if model_type == "Range":
        return with_semantic_defaults(
            {
                "min": json_safe_value(element.get("min")) if element.get("min") is not None else "",
                "max": json_safe_value(element.get("max")) if element.get("max") is not None else "",
            }
        )

    if model_type == "ReferenceElement":
        return with_semantic_defaults(
            {"value": element.get("value") if element.get("value") is not None else ""}
        )

    if model_type == "Entity":
        return with_semantic_defaults(
            {
                "globalAssetId": element.get("globalAssetId") or "",
                "statements": {
                    str(statement.get("idShort")): generate_element_defaults(statement)
                    for statement in element.get("statements", []) or []
                    if isinstance(statement, dict)
                },
            }
        )

    if model_type == "RelationshipElement":
        return with_semantic_defaults(
            {
                "first": element.get("first") if element.get("first") is not None else "",
                "second": element.get("second")
                if element.get("second") is not None
                else "",
            }
        )

    if model_type == "AnnotatedRelationshipElement":
        return with_semantic_defaults(
            {
                "first": element.get("first") if element.get("first") is not None else "",
                "second": element.get("second")
                if element.get("second") is not None
                else "",
                "annotations": [
                    generate_element_defaults(annotation)
                    for annotation in element.get("annotations", []) or []
                    if isinstance(annotation, dict)
                ],
            }
        )

    return with_semantic_defaults(
        {"value": json_safe_value(element.get("value")) if element.get("value") is not None else ""}
    )


def json_safe_value(value: Any) -> Any:
    """Approximate the value shape that the React frontend receives over JSON."""
    if value is None or type(value) in (str, int, float, bool):
        return value
    if isinstance(value, dict):
        return {str(key): json_safe_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe_value(item) for item in value]
    if hasattr(value, "year"):
        return str(value.year)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def retained_rows(
    schema: list[dict[str, Any]], values: dict[str, Any], *, omitted_parent: bool = False
) -> dict[str, Any]:
    """Build a validation view only. Keep the actual request and source untouched."""
    result = values
    for shape in schema:
        name = shape["idShort"]
        submitted = values.get(name)
        if submitted is not None and not isinstance(submitted, dict):
            continue
        required = not (normalize_cardinality(shape.get("cardinality")) or "[1]").startswith("[0")
        # Never satisfy a missing mandatory control on the user's behalf.
        if submitted is None and required and not omitted_parent:
            continue
        field = _inherit(shape, submitted, required and not omitted_parent)
        if field is not submitted and field is not None:
            if result is values:
                result = dict(values)
            result[name] = field
    return result


def _inherit(
    shape: dict[str, Any], field: dict[str, Any] | None, required: bool
) -> dict[str, Any] | None:
    data = field or {}
    kind = shape.get("modelType")
    if kind in {"SubmodelElementCollection", "Entity"}:
        key = "elements" if kind == "SubmodelElementCollection" else "statements"
        children = data.get(key) or {}
        if isinstance(children, dict):
            nested = retained_rows(shape.get(key) or [], children, omitted_parent=field is None)
            if children is not nested:
                return {**data, key: nested}
    if kind != "SubmodelElementList" or not shape.get("items"):
        return field
    originals = shape["items"]
    items = data.get("items")
    if items is None:
        if required:
            return field
        return {**data, "items": [generate_element_defaults(row) for row in originals]}
    if not isinstance(items, list) or not items:
        # An explicit [] deletes the list rows. Leave malformed input to validation.
        return field
    try:
        sources = list_sources(items, len(originals))
    except ValueError:
        return field
    restored = items
    for index, source in enumerate(sources):
        if source is None:
            continue
        # Moved rows keep their own nested lists. New rows and additional
        # occurrences start blank and do not inherit source examples.
        original = originals[source]
        merged = _inherit(original, items[index], False)
        if merged is not items[index]:
            if restored is items:
                restored = list(items)
            restored[index] = merged
    return field if restored is items else {**data, "items": restored}
