"""Mapping application logic for Smart Mapper."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from app.schemas.mapper import MappingItem, MapperDiagnostic
from app.utils.exact_numbers import (
    MAX_DIGITS,
    MAX_SAFE_INTEGER,
    exact_integer,
    exact_number,
    json_integer,
    plain_number,
)


@dataclass
class MappingContext:
    row_index: int | None


RESERVED_FIELDS = {
    "value",
    "min",
    "max",
    "contentType",
    "valueId",
    "first",
    "second",
    "globalAssetId",
}


def _normalize_value(value: Any, trim: bool) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip() if trim else value
        return text if text != "" else None
    return value


def _parse_boolean(value: str, true_values: set[str], false_values: set[str]) -> bool | None:
    lowered = value.lower()
    if lowered in true_values:
        return True
    if lowered in false_values:
        return False
    return None


def _number_source(
    value: Any, decimal: str | None, thousands: str | None
) -> Any:
    """Apply separators to text only. Excel numeric cells already hold numbers."""
    if not isinstance(value, str):
        return value
    point = decimal or "."
    if point not in (".", ",") or thousands == point:
        return None
    if thousands and thousands not in (".", ",", " ", "'", "\u00a0", "\u202f"):
        return None

    if len(value) > 2 * MAX_DIGITS + 4:
        return None
    text = value.strip()
    if thousands and thousands in text:
        # A stray separator in a fraction or exponent must not change its value.
        mantissa, exp, exponent = text.lower().partition("e")
        whole, dot, fraction = mantissa.partition(point)
        if thousands in fraction or thousands in exponent:
            return None
        sign = whole[:1] if whole.startswith(("-", "+")) else ""
        groups = whole[len(sign) :].split(thousands)
        if not 1 <= len(groups[0]) <= 3 or any(
            len(group) != 3 for group in groups[1:]
        ):
            return None
        if not all(group.isascii() and group.isdigit() for group in groups):
            return None
        text = sign + "".join(groups) + dot + fraction + exp + exponent
    if point != "." and "." in text:
        return None
    return text.replace(point, ".")


def _mapped_number(value: Any, value_type: str) -> int | float | str | None:
    if value_type.endswith(("int", "integer", "long", "short", "byte")):
        integer = exact_integer(value)
        return None if integer is None else json_integer(integer)

    number = exact_number(value)
    if number is None:
        return None
    converted = float(number)
    if value_type.endswith("decimal"):
        # Keep the existing JSON number where the browser can read it back.
        # Otherwise send decimal digits through to the exact Classic writer.
        if (
            abs(converted) > MAX_SAFE_INTEGER
            or exact_number(converted) != number
            or "e" in repr(converted)
        ):
            return plain_number(number)
    if not math.isfinite(converted) or (converted == 0 and number != 0):
        return None
    return converted


def _parse_date(value: str, date_format: str | None) -> str:
    if date_format:
        parsed = datetime.strptime(value, date_format)
        return parsed.isoformat()
    return datetime.fromisoformat(value).isoformat()


def convert_value(value: Any, mapping: MappingItem) -> tuple[Any, str | None]:
    transform = mapping.transform
    trim = transform.trim if transform else True
    default_value = transform.default_value if transform else None
    decimal = transform.decimal if transform else "."
    thousands = transform.thousands if transform else None
    date_format = transform.date_format if transform else None
    true_values = set(
        v.lower()
        for v in (
            transform.true_values
            if transform and transform.true_values
            else ["true", "yes", "1"]
        )
    )
    false_values = set(
        v.lower()
        for v in (
            transform.false_values
            if transform and transform.false_values
            else ["false", "no", "0"]
        )
    )

    value = _normalize_value(value, trim)
    value_type = (mapping.target.value_type or "").lower()
    if value_type.endswith(
        ("int", "integer", "long", "short", "byte", "float", "double", "decimal")
    ):
        if value is None:
            value = _normalize_value(default_value, trim)
        if value is None:
            return None, None
        number = _mapped_number(_number_source(value, decimal, thousands), value_type)
        return (None, "invalid_number") if number is None else (number, None)

    if value is None:
        return default_value, None
    if not value_type:
        return value, None

    try:
        if "boolean" in value_type:
            if isinstance(value, bool):
                return value, None
            parsed = _parse_boolean(str(value), true_values, false_values)
            if parsed is None:
                return value, "boolean_parse"
            return parsed, None

        if "datetime" in value_type:
            if isinstance(value, datetime):
                return value.isoformat(), None
            if isinstance(value, date):
                return datetime.combine(value, datetime.min.time()).isoformat(), None
            return _parse_date(str(value), date_format), None

        if value_type.endswith("date"):
            if isinstance(value, date):
                return value.isoformat(), None
            parsed = _parse_date(str(value), date_format)
            return parsed.split("T")[0], None

        return str(value), None

    except Exception:
        return value, "parse_error"


def _path_has_list(path: list[str]) -> bool:
    return any(segment.endswith("[]") for segment in path)


def _value_field(mapping: MappingItem) -> str:
    target = mapping.target
    return target.field or ("min" if target.element_type == "Range" else "value")


def _target_key(path: list[str], mapping: MappingItem) -> tuple[str, str, str | None]:
    target = mapping.target
    if target.element_type == "MultiLanguageProperty":
        # Match the language slot written by set_form_value, including its default.
        return ".".join(path), "value", target.language or "en"
    return ".".join(path), _value_field(mapping), None


def set_form_value(
    form_elements: dict,
    path: list[str],
    mapping: MappingItem,
    value: Any,
    list_context: dict[str, int] | None = None,
) -> None:
    current = form_elements
    for idx, segment in enumerate(path[:-1]):
        if segment.endswith("[]"):
            list_id = segment[:-2]
            list_node = current.setdefault(list_id, {})
            items = list_node.setdefault("items", [])
            list_key = ".".join(path[: idx + 1])
            if list_context is None:
                list_context = {}
            item_index = list_context.get(list_key)
            if item_index is None:
                items.append({})
                item_index = len(items) - 1
                list_context[list_key] = item_index
            current = items[item_index]

            next_segment = path[idx + 1]
            if next_segment not in RESERVED_FIELDS:
                current = current.setdefault("elements", {})
            continue

        node = current.setdefault(segment, {})
        if idx < len(path) - 1:
            current = node.setdefault("elements", {})

    leaf = current.setdefault(path[-1], {}) if path[-1] not in RESERVED_FIELDS else current
    target = mapping.target

    if target.element_type == "MultiLanguageProperty":
        language = target.language or "en"
        container = leaf.setdefault("value", {})
        if isinstance(container, dict):
            container[language] = value
        else:
            leaf["value"] = {language: value}
        return

    leaf[_value_field(mapping)] = value


def apply_mapping_into(
    form_data: dict,
    row: list[Any],
    mappings: list[MappingItem],
    header_map: dict[str, int],
    row_index: int | None,
    list_context: dict[str, int] | None = None,
    preserve_existing: bool = False,
) -> list[MapperDiagnostic]:
    diagnostics: list[MapperDiagnostic] = []
    # All columns in one input row share a list item for each list path.
    if list_context is None:
        list_context = {}
    elements = form_data.setdefault("elements", {})

    for mapping in mappings:
        source = mapping.source
        col_index = source.column_index
        if col_index is None:
            col_index = header_map.get(source.column_name)
        if col_index is None:
            diagnostics.append(
                MapperDiagnostic(
                    severity="error",
                    row_index=row_index,
                    source_column=source.column_name,
                    target_path=mapping.target.id_short_path,
                    code="missing_column",
                    message=f"Column '{source.column_name}' not found",
                )
            )
            continue
        if not 0 <= col_index < len(row):
            diagnostics.append(
                MapperDiagnostic(
                    severity="error",
                    row_index=row_index,
                    source_column=source.column_name,
                    target_path=mapping.target.id_short_path,
                    code="column_out_of_range",
                    message=f"Column index {col_index} out of range",
                )
            )
            continue
        if header_map and header_map.get(source.column_name) != col_index:
            unknown = source.column_name not in header_map
            diagnostics.append(
                MapperDiagnostic(
                    severity="error",
                    row_index=row_index,
                    source_column=source.column_name,
                    target_path=mapping.target.id_short_path,
                    code="missing_column" if unknown else "column_mismatch",
                    message=(
                        "The source column is missing or ambiguous."
                        if unknown
                        else "The source column moved. Check the mapping before exporting."
                    ),
                )
            )
            continue
        raw_value = row[col_index]
        value, error_code = convert_value(raw_value, mapping)
        if error_code == "invalid_number":
            diagnostics.append(
                MapperDiagnostic(
                    severity="error",
                    row_index=row_index,
                    source_column=source.column_name,
                    target_path=mapping.target.id_short_path,
                    code=error_code,
                    message=(
                        "The number cannot be mapped to this field. Check the target "
                        "type, decimal separator and thousands grouping."
                    ),
                )
            )
            continue
        if mapping.required and (value is None or value == ""):
            diagnostics.append(
                MapperDiagnostic(
                    severity="error",
                    row_index=row_index,
                    source_column=source.column_name,
                    target_path=mapping.target.id_short_path,
                    code="required_missing",
                    message="Required value missing",
                )
            )
            continue
        if error_code:
            diagnostics.append(
                MapperDiagnostic(
                    severity="warning",
                    row_index=row_index,
                    source_column=source.column_name,
                    target_path=mapping.target.id_short_path,
                    code=error_code,
                    message="Value could not be parsed cleanly",
                    sample=str(raw_value) if raw_value is not None else None,
                )
            )
        path = [segment for segment in mapping.target.id_short_path.split(".") if segment]
        if not path:
            diagnostics.append(
                MapperDiagnostic(
                    severity="error",
                    row_index=row_index,
                    source_column=source.column_name,
                    code="invalid_target",
                    message="Invalid target path",
                )
            )
            continue
        if preserve_existing and not _path_has_list(path):
            key = _target_key(path, mapping)
            existing = form_data.setdefault("_mapper_values", {}).get(key)
            if existing is not None and existing != value:
                diagnostics.append(
                    MapperDiagnostic(
                        severity="warning",
                        row_index=row_index,
                        source_column=source.column_name,
                        target_path=mapping.target.id_short_path,
                        code="group_conflict",
                        message="Conflicting values within group; keeping first value",
                        sample=str(value) if value is not None else None,
                    )
                )
                continue
            form_data.setdefault("_mapper_values", {})[key] = value

        set_form_value(elements, path, mapping, value, list_context=list_context)

    return diagnostics


def apply_mapping(
    row: list[Any],
    mappings: list[MappingItem],
    header_map: dict[str, int],
    row_index: int | None,
) -> tuple[dict, list[MapperDiagnostic]]:
    form_data = {"elements": {}}
    diagnostics = apply_mapping_into(
        form_data, row, mappings, header_map, row_index, list_context=None
    )
    form_data.pop("_mapper_values", None)
    return form_data, diagnostics
