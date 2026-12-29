"""
Shared validation helpers for submodel form data.

Keeps API validation logic consistent across validate/export/hydrate endpoints.
"""

import math
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from functools import lru_cache
from typing import Any

from app.schemas.form_data import ValidationError
from app.services import classic_value_codes
from app.services.classic_declarations import declaration_changes
from app.services.classic_mtp import reviewed_link
from app.services.draft_lists import retained_rows
from app.services.format_rules import check_format
from app.services.instance_identity import form_identity_errors
from app.services.list_items import check_item_shape, list_sources
from app.services.occurrences import (
    OCCURRENCES_KEY,
    additional_occurrences,
    is_repeatable,
    max_occurrences,
)
from app.services.reference_fields import PRIMARY_SEMANTIC_REQUIRED, reference_issue
from app.services.template_constraints import (
    list_item_bounds,
    normalize_cardinality,
    parse_cardinality as _parse_cardinality,
)
from app.utils.concept_inventory import selection_errors
from app.utils.exact_numbers import MAX_DIGITS, exact_number, is_whole
from app.utils.xsd_mapping import get_integer_bounds

# Longest value a template-supplied regular expression is applied to. Keeps
# pathological patterns from stalling a request.
_MAX_PATTERN_INPUT = 2000

# The longest text of a limit that is kept once read: as long as a number
# can be.
_MAX_LIMIT_TEXT = MAX_DIGITS + 2

# The first integer with a digit more than a number may have.
_FIRST_TOO_LONG = 10**MAX_DIGITS

# An integer of up to this many bits is compared with a decimal as it stands.
_SHORT_BITS = 256

# Every limit of an integer type lies within this. An integer that does is a
# number without being measured, and two of them are compared as they stand.
_PLAIN = 1 << 64

# Text of at most this many characters that is nothing but digits is such an
# integer.
_PLAIN_TEXT = 18

# A type name longer than this is not kept with what was learned about it.
_MAX_TYPE_NAME = 64

_URI_SCHEME_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:[^\s]+$")
_IRDI_PATTERN = re.compile(r"^\d{4}-\d#\d{2}-[A-Z]{3}\d{3}#\d{3}$")


def validate_form_data(
    schema: dict[str, Any],
    form_data: dict[str, Any],
) -> tuple[list[ValidationError], list[ValidationError]]:
    """
    Validate form data against a parsed UI schema.

    Returns:
        (errors, warnings)
    """
    errors = form_identity_errors(schema, form_data.get("metadata"))
    if schema.get("incompleteSource"):
        errors.append(
            ValidationError(
                field="source", code="source_incomplete",
                message=(
                    "Repair unreadable elements, shortened names or changed "
                    "concept descriptions before export."
                ),
            )
        )
    if schema.get("textListProposals") and (
        not schema.get("templateSha256")
        or (form_data.get("metadata") or {}).get("acceptTextListsFor") != schema["templateSha256"]
    ):
        errors.append(
            ValidationError(
                field="metadata.acceptTextListsFor", code="list_type",
                message="Review the text type proposed for the empty Property lists in this source.",
            )
        )
    try:
        reviewed_link(schema.get("sharedMtpFile"), schema.get("templateSha256"), form_data)
    except ValueError as exc:
        errors.append(
            ValidationError(
                field="metadata.sharedMtpLink", code="shared_mtp_link", message=str(exc)
            )
        )
    thumbnail = (form_data.get("metadata") or {}).get("acceptThumbnailTypeFor")
    if thumbnail is not None and (
        not schema.get("thumbnailProposal")
        or not schema.get("templateSha256")
        or thumbnail != schema["templateSha256"]
    ):
        errors.append(
            ValidationError(
                field="metadata.acceptThumbnailTypeFor", code="thumbnail_type",
                message="Clear the old thumbnail decision and review the current source.",
            )
        )
    selections = (form_data.get("metadata") or {}).get("conceptSelections")
    for key, message in selection_errors(schema.get("conceptChoices") or [], selections).items():
        field = "metadata.conceptSelections" + (f".{key}" if key else "")
        errors.append(ValidationError(field=field, message=message, code="concept_selection"))
    warnings: list[ValidationError] = []

    # The limits read for this call are kept until it returns, see ``_limit``.
    with limits_kept():
        definitions = schema.get("elements") or []
        values = form_data.get("elements") or {}
        _validate_elements(
            definitions,
            retained_rows(definitions, values) if isinstance(values, dict) else {},
            errors,
            warnings,
            "",
        )

    return errors, warnings


@contextmanager
def limits_kept() -> Iterator[None]:
    """
    Keep each limit that is read until the block ends.

    ``validate_form_data`` does so for one call. A caller that checks many
    forms against one schema, as a batch export does row by row, puts the
    whole loop in the block, so that the limits of the schema are read once
    and not once for every row. Inside such a block a call adds to what is
    kept and removes nothing. Nothing is kept after the outermost block.
    """
    if _LIMITS.get() is not None:
        yield
        return
    kept = _LIMITS.set({})
    try:
        yield
    finally:
        _LIMITS.reset(kept)


def _validate_elements(
    schema_elements: list[dict[str, Any]],
    form_elements: dict[str, Any] | None,
    errors: list[ValidationError],
    warnings: list[ValidationError],
    path: str,
) -> None:
    """Recursively validate form elements against schema."""
    if not isinstance(form_elements, dict):
        form_elements = {}

    inactive = _validate_either_or_groups(schema_elements, form_elements, errors, path)
    for schema_elem in schema_elements:
        id_short = schema_elem["idShort"]
        # Empty controls in the other branches must not require their children.
        if id_short in inactive:
            continue
        elem_path = f"{path}.{id_short}" if path else id_short
        form_elem = form_elements.get(id_short)
        _validate_element(schema_elem, form_elem, errors, warnings, elem_path)
        _validate_occurrences(schema_elem, form_elem, errors, warnings, elem_path)


def _validate_occurrences(
    schema_elem: dict[str, Any],
    form_elem: dict[str, Any] | None,
    errors: list[ValidationError],
    warnings: list[ValidationError],
    elem_path: str,
) -> None:
    """Validate the further occurrences of an element against the element's schema."""
    if form_elem is None:
        return  # A missing mandatory element already has a required-field error.
    occurrences = additional_occurrences(form_elem)
    cardinality = _normalize_cardinality_value(schema_elem.get("cardinality")) or "[1]"
    repeatable = is_repeatable(schema_elem.get("modelType"), cardinality)
    if repeatable:
        minimum, _ = _parse_cardinality(cardinality)
        if 1 + len(occurrences) < minimum:
            errors.append(
                ValidationError(
                    field=f"{elem_path}.{OCCURRENCES_KEY}",
                    message=f"At least {minimum} occurrences are required, got {1 + len(occurrences)}",
                    code="min_items",
                )
            )
    if not occurrences:
        return
    if not repeatable:
        errors.append(
            ValidationError(
                field=f"{elem_path}.{OCCURRENCES_KEY}",
                message=f"'{schema_elem['idShort']}' may occur only once",
                code="not_repeatable",
            )
        )
        return

    limit = max_occurrences(cardinality)
    total = 1 + len(occurrences)
    if limit is not None and total > limit:
        errors.append(
            ValidationError(
                field=f"{elem_path}.{OCCURRENCES_KEY}",
                message=f"At most {limit} occurrence(s) are allowed, got {total}",
                code="max_items",
            )
        )

    for index, occurrence in enumerate(occurrences):
        occurrence_path = f"{elem_path}.{OCCURRENCES_KEY}[{index}]"
        if not isinstance(occurrence, dict):
            errors.append(
                ValidationError(
                    field=occurrence_path,
                    message="An occurrence must be an object",
                    code="invalid_occurrence",
                )
            )
            continue
        _validate_element(schema_elem, occurrence, errors, warnings, occurrence_path)
        # Occurrences are flat: a further occurrence cannot itself carry occurrences.
        if additional_occurrences(occurrence):
            errors.append(
                ValidationError(
                    field=f"{occurrence_path}.{OCCURRENCES_KEY}",
                    message="Occurrences cannot be nested; list them on the first one",
                    code="invalid_occurrence",
                )
            )


def _validate_either_or_groups(
    schema_elements: list[dict[str, Any]],
    form_elements: dict[str, Any],
    errors: list[ValidationError],
    path: str,
) -> set[str]:
    """Validate sibling choices and return the names of inactive branches."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for schema_elem in schema_elements:
        group = schema_elem.get("eitherOr")
        if group:
            groups.setdefault(str(group), []).append(schema_elem)

    inactive: set[str] = set()
    for members in groups.values():
        if len(members) < 2:
            continue
        selected = []
        for member in members:
            name = member["idShort"]
            value = form_elements.get(name)
            if _has_content(member, value):
                selected.append(name)
            else:
                inactive.add(name)
        if len(selected) == 1 and not additional_occurrences(form_elements.get(selected[0])):
            continue
        names = ", ".join(member["idShort"] for member in members)
        first = selected[0] if selected else members[0]["idShort"]
        errors.append(
            ValidationError(
                field=f"{path}.{first}" if path else first,
                message=f"Provide exactly one alternative from this group ({names}).",
                code="either_or",
            )
        )
    return inactive


def _has_content(schema_elem: dict[str, Any], form_elem: Any) -> bool:
    """Whether the user provided any value for an element (recursively)."""
    if not isinstance(form_elem, dict):
        return False
    if additional_occurrences(form_elem):
        return True
    model_type = schema_elem.get("modelType")
    if model_type in ("Capability", "BasicEventElement"):
        return bool(form_elem.get("capability") or form_elem.get("event"))

    if model_type == "SubmodelElementCollection":
        nested = form_elem.get("elements") or {}
        return isinstance(nested, dict) and any(
            _has_content(child, nested.get(child["idShort"]))
            for child in schema_elem.get("elements") or []
        )
    if model_type == "Entity":
        if not _is_blank_value(form_elem.get("globalAssetId")):
            return True
        nested = form_elem.get("statements") or {}
        return isinstance(nested, dict) and any(
            _has_content(child, nested.get(child["idShort"]))
            for child in schema_elem.get("statements") or []
        )
    if model_type == "SubmodelElementList":
        items = form_elem.get("items")
        return isinstance(items, list) and len(items) > 0
    if model_type == "MultiLanguageProperty":
        value = form_elem.get("value")
        return isinstance(value, dict) and any(
            str(text).strip() for text in value.values() if text is not None
        )
    if model_type == "Range":
        return not (
            _is_blank_value(form_elem.get("min")) and _is_blank_value(form_elem.get("max"))
        )
    if model_type in ("RelationshipElement", "AnnotatedRelationshipElement"):
        return bool(form_elem.get("first") or form_elem.get("second"))
    value = form_elem.get("value")
    if isinstance(value, bool):
        return True
    return not _is_blank_value(value)


def _validate_element(
    schema_elem: dict[str, Any],
    form_elem: dict[str, Any] | None,
    errors: list[ValidationError],
    warnings: list[ValidationError],
    elem_path: str,
) -> None:
    """Validate a single element and recurse into nested structures."""
    cardinality = schema_elem.get("cardinality", "[1]")
    min_items, max_items = _parse_cardinality(cardinality)

    if min_items >= 1 and form_elem is None:
        errors.append(
            ValidationError(
                field=elem_path,
                message=f"Required field '{schema_elem['idShort']}' is missing",
                code="required",
            )
        )
        return

    if form_elem is None:
        return

    if (
        schema_elem.get("supplementalSemanticIds")
        and "semanticId" in form_elem
        and _is_blank_value(form_elem["semanticId"])
    ):
        errors.append(
            ValidationError(
                field=f"{elem_path}.semanticId",
                message=PRIMARY_SEMANTIC_REQUIRED,
                code="required_semantic_id",
            )
        )

    model_type = schema_elem.get("modelType")
    try:
        declaration_changes(schema_elem, form_elem)
    except ValueError as exc:
        errors.append(ValidationError(field=elem_path, message=str(exc), code="declaration"))
        return

    if model_type == "SubmodelElementCollection":
        nested_schema = schema_elem.get("elements", [])
        nested_form = form_elem.get("elements") or {}
        _validate_elements(nested_schema, nested_form, errors, warnings, elem_path)

    elif model_type == "SubmodelElementList":
        items_raw = form_elem.get("items")
        items = items_raw if isinstance(items_raw, list) else []

        min_items, max_items = list_item_bounds(schema_elem, populated=bool(items))
        if len(items) < min_items:
            errors.append(
                ValidationError(
                    field=elem_path,
                    message=(
                        "At least one item is required"
                        if min_items == 1
                        else f"At least {min_items} items are required, got {len(items)}"
                    ),
                    code="min_items",
                )
            )
        if max_items is not None and len(items) > max_items:
            errors.append(
                ValidationError(
                    field=elem_path,
                    message=f"At most {max_items} item(s) are allowed",
                    code="max_items",
                )
            )

        existing = schema_elem.get("items") or []
        try:
            sources = list_sources(items, len(existing))
        except ValueError as exc:
            errors.append(ValidationError(field=elem_path, message=str(exc), code="list_source"))
            return
        for idx, (item, source) in enumerate(zip(items, sources)):
            item_path = f"{elem_path}[{idx}]"
            definition = existing[source] if source is not None else schema_elem.get("itemTemplate")
            if not definition:
                continue
            try:
                check_item_shape(
                    item,
                    definition,
                    open_text_list=not existing
                    and schema_elem.get("typeValueListElement") in ("SubmodelElement", "DataElement"),
                )
            except ValueError as exc:
                errors.append(ValidationError(field=item_path, message=str(exc), code="list_shape"))
                continue
            _validate_element(definition, item, errors, warnings, item_path)

    elif model_type == "Property":
        value = form_elem.get("value") if form_elem else None
        if schema_elem.get("sourceValueIdConflict") and classic_value_codes.retains_disputed_id(
            schema_elem.get("value"), schema_elem.get("valueId"), form_elem,
        ):
            errors.append(
                ValidationError(
                    field=f"{elem_path}.valueId",
                    message=classic_value_codes.CONFLICT_MESSAGE,
                    code="disputed_value_id",
                )
            )
        elif classic_value_codes.mismatched(
            schema_elem.get("valueIdPairs") or [],
            schema_elem.get("value"),
            schema_elem.get("valueId"),
            schema_elem.get("semanticId"),
            form_elem,
        ):
            errors.append(
                ValidationError(
                    field=f"{elem_path}.valueId",
                    message=classic_value_codes.MESSAGE,
                    code="value_id_mismatch",
                )
            )
        if min_items >= 1 and _is_blank_value(value):
            errors.append(
                ValidationError(
                    field=elem_path,
                    message="Value is required",
                    code="required_value",
                )
            )
        elif not _is_blank_value(value):
            value_type = schema_elem.get("valueType")
            if not _value_matches_type(value, value_type):
                errors.append(
                    ValidationError(
                        field=elem_path,
                        message=f"Value does not match expected type {value_type}",
                        code="type_mismatch",
                    )
                )
            else:
                _validate_property_requirements(
                    schema_elem, value, errors, warnings, elem_path
                )

    elif model_type == "MultiLanguageProperty":
        value_raw = form_elem.get("value")
        value = value_raw if isinstance(value_raw, dict) else {}
        has_translation = any(
            str(v).strip() for v in value.values() if v is not None
        )
        if min_items >= 1 and not has_translation:
            errors.append(
                ValidationError(
                    field=elem_path,
                    message="At least one language translation is required",
                    code="required_translation",
                )
            )
        elif not has_translation:
            warnings.append(
                ValidationError(
                    field=elem_path,
                    message="At least one language translation is recommended",
                    code="recommended_value",
                )
            )
        else:
            provided = {
                _base_language(lang)
                for lang, text in value.items()
                if text is not None and str(text).strip()
            }
            missing = [
                lang
                for lang in schema_elem.get("requiredLanguages") or []
                if _base_language(lang) not in provided
            ]
            if missing:
                errors.append(
                    ValidationError(
                        field=elem_path,
                        message=(
                            "The template requires a translation for: "
                            + ", ".join(missing)
                        ),
                        code="required_language",
                    )
                )
            examples = {str(e).strip() for e in schema_elem.get("exampleValues") or []}
            if examples and any(
                str(text).strip() in examples
                for text in value.values()
                if text is not None and str(text).strip()
            ):
                warnings.append(
                    ValidationError(
                        field=elem_path,
                        message="Still contains the example text from the template",
                        code="example_value",
                    )
                )

    elif model_type == "Range":
        min_val = form_elem.get("min") if form_elem else None
        max_val = form_elem.get("max") if form_elem else None
        value_type = schema_elem.get("valueType")
        if min_items >= 1 and (_is_blank_value(min_val) or _is_blank_value(max_val)):
            errors.append(
                ValidationError(
                    field=elem_path,
                    message="Both min and max are required",
                    code="required_value",
                )
            )
        else:
            if not _is_blank_value(min_val) and not _value_matches_type(
                min_val, value_type
            ):
                errors.append(
                    ValidationError(
                        field=f"{elem_path}.min",
                        message=f"Min does not match expected type {value_type}",
                        code="type_mismatch",
                    )
                )
            if not _is_blank_value(max_val) and not _value_matches_type(
                max_val, value_type
            ):
                errors.append(
                    ValidationError(
                        field=f"{elem_path}.max",
                        message=f"Max does not match expected type {value_type}",
                        code="type_mismatch",
                    )
                )
            exact = _keeps_every_digit(value_type)
            low, high = _as_number(min_val, exact), _as_number(max_val, exact)
            if low is not None and high is not None and _exceeds(low, high):
                errors.append(
                    ValidationError(
                        field=elem_path,
                        message="Min must not be greater than max",
                        code="range_order",
                    )
                )
            for bound_name, bound in (("min", low), ("max", high)):
                message = _range_violation(schema_elem, bound)
                if message:
                    errors.append(
                        ValidationError(
                            field=f"{elem_path}.{bound_name}",
                            message=message,
                            code="out_of_range",
                        )
                    )

    elif model_type == "File":
        value = form_elem.get("value") if form_elem else None
        if min_items >= 1 and _is_blank_value(value):
            errors.append(
                ValidationError(
                    field=elem_path,
                    message="File path or URL is required",
                    code="required_value",
                )
            )

    elif model_type == "ReferenceElement":
        value = form_elem.get("value") if form_elem else None
        if min_items >= 1 and _is_blank_value(value):
            errors.append(
                ValidationError(
                    field=elem_path,
                    message="Reference is required",
                    code="required_value",
                )
            )
        elif _is_blank_value(value):
            return
        elif target := (schema_elem.get("referenceTargets") or {}).get("value"):
            if message := reference_issue(target["kind"], value):
                errors.append(
                    ValidationError(field=elem_path, message=message, code="invalid_reference")
                )
        elif not isinstance(value, str) or not _is_valid_reference(value):
            errors.append(
                ValidationError(
                    field=elem_path,
                    message="Reference must be a valid IRI or IRDI",
                    code="invalid_reference",
                )
            )

    elif model_type in ("RelationshipElement", "AnnotatedRelationshipElement"):
        first = form_elem.get("first") if form_elem else None
        second = form_elem.get("second") if form_elem else None
        if min_items >= 1 and (not first or not second):
            errors.append(
                ValidationError(
                    field=elem_path,
                    message="Both relationship references are required",
                    code="required_value",
                )
            )

        for name, value in (("first", first), ("second", second)):
            target = (schema_elem.get("referenceTargets") or {}).get(name)
            if target and value and (message := reference_issue(target["kind"], value)):
                errors.append(
                    ValidationError(
                        field=f"{elem_path}.{name}", message=message, code="invalid_reference"
                    )
                )

        if model_type == "AnnotatedRelationshipElement":
            annotations_schema = schema_elem.get("annotations", []) or []
            annotations_form_raw = form_elem.get("annotations")
            annotations_form = (
                annotations_form_raw if isinstance(annotations_form_raw, list) else []
            )
            if len(annotations_form) > len(annotations_schema):
                errors.append(
                    ValidationError(
                        field=f"{elem_path}.annotations",
                        message="This relationship has fewer annotations than the form.",
                        code="max_items",
                    )
                )
                return
            for idx, annotation_schema in enumerate(annotations_schema):
                if idx >= len(annotations_form):
                    continue
                annotation_path = f"{elem_path}.annotations[{idx}]"
                _validate_element(
                    annotation_schema,
                    annotations_form[idx],
                    errors,
                    warnings,
                    annotation_path,
                )

    elif model_type == "Entity":
        if _is_self_managed_entity(schema_elem) and not _entity_has_asset_id(
            schema_elem, form_elem
        ):
            # AASd-014: a self-managed entity is identified by its asset ID.
            issue = ValidationError(
                field=f"{elem_path}.globalAssetId",
                message="A self-managed entity needs a global asset ID",
                code="required_value",
            )
            (errors if min_items >= 1 else warnings).append(issue)

        nested_schema = schema_elem.get("statements", []) or []
        nested_form = form_elem.get("statements") or {}
        _validate_elements(nested_schema, nested_form, errors, warnings, elem_path)


def _is_self_managed_entity(schema_elem: dict[str, Any]) -> bool:
    entity_type = str(schema_elem.get("entityType") or "")
    return "self" in entity_type.lower().replace("_", "")


def _entity_has_asset_id(
    schema_elem: dict[str, Any], form_elem: dict[str, Any] | None
) -> bool:
    """Whether the form, or the template for an untouched field, names the asset."""
    form_elem = form_elem or {}
    if "globalAssetId" in form_elem:
        if not _is_blank_value(form_elem.get("globalAssetId")):
            return True
    elif not _is_blank_value(schema_elem.get("globalAssetId")):
        return True
    return bool(schema_elem.get("specificAssetIds"))


def _normalize_cardinality_value(value: str | None) -> str | None:
    return normalize_cardinality(value)


def _base_language(lang: str) -> str:
    return str(lang).strip().lower().split("-", 1)[0]


def _keeps_every_digit(value_type: Any) -> bool:
    """
    Whether a value of the type is written out digit for digit.

    That holds for the integer types and for ``xs:decimal``. A value of any
    other type is written as the double it rounds to, where it is a number
    at all, and is held to its limits as that double.
    """
    return _numbers_of(value_type)[0]


def _numbers_of(value_type: Any) -> tuple[bool, tuple[int | None, int | None] | None]:
    """
    Whether a type keeps every digit, and the limits of an integer type.

    Every value asks this of its type, and a template has few types, so the
    answer for a type name of ordinary length is kept.
    """
    name = value_type if type(value_type) is str else str(value_type or "")
    return _numbers_of_name(name) if len(name) <= _MAX_TYPE_NAME else _read_type(name)


def _read_type(name: str) -> tuple[bool, tuple[int | None, int | None] | None]:
    limits = get_integer_bounds(name)
    lowered = name.lower()
    return limits is not None or "int" in lowered or "decimal" in lowered, limits


_numbers_of_name = lru_cache(maxsize=256)(_read_type)


def _as_double(value: Any) -> float | None:
    """A value as the double it rounds to, or None when it is no number."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        # A list or an object is no number, and is not written out to see so.
        return None
    if isinstance(value, int):
        try:
            return float(value)
        except OverflowError:
            # Beyond every double, as its digits read as text would be.
            return math.inf if value > 0 else -math.inf
    try:
        number = float(value.strip() if isinstance(value, str) else value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def _plain_integer(value: Any) -> int | None:
    """
    Return an ordinary integer at once, or None for anything else.

    Most values are a JSON integer within the limits of every integer type,
    or a few digits of text. Neither needs to be measured or read as a
    decimal to be a number. Only 0 to 9 are digits of ASCII text.
    """
    kind = type(value)
    if kind is int:
        return value if -_PLAIN <= value <= _PLAIN else None
    if kind is str and 0 < len(value) <= _PLAIN_TEXT and value.isascii():
        if (value[1:] if value[0] in "+-" else value).isdigit():
            return int(value)
    return None


def _as_number(value: Any, exact: bool) -> Decimal | int | float | None:
    """
    Return a value as a number to hold to its limits.

    With ``exact`` the number compares exactly. One too long to read
    exactly is compared as the double it rounds to, as before, so that a
    value such as ``1e5000`` still exceeds every maximum. An integer stays
    an integer: turning the 4300 digits of a JSON number into a decimal
    costs ten times what reading them from text does.

    Without ``exact`` the number is the double the value rounds to, which
    is what is written for a type that does not keep every digit.
    """
    if not exact:
        return _as_double(value)
    plain = _plain_integer(value)
    if plain is not None:
        return plain
    if isinstance(value, int) and not isinstance(value, bool) and is_whole(value):
        return value
    number = exact_number(value)
    # Only text and a float can stand for a number that was not read. A list
    # or an object cannot, and writing one out costs its whole length.
    if number is not None or not isinstance(value, (str, float, Decimal)):
        return number
    approximate = _as_double(value)
    if approximate is None:
        return None
    if math.isinf(approximate):
        return Decimal("Infinity") if approximate > 0 else Decimal("-Infinity")
    return Decimal(repr(approximate))


def _whole(number: Decimal, rounding: str) -> int:
    """
    A finite decimal rounded to a whole number, read from its digits.

    Python turns 4300 digits of text into an integer in a third of the time
    it takes to turn a decimal into one or an integer into a decimal. A
    number has at most ``MAX_DIGITS`` digits before the point, so one that
    is rounded to a digit more is the first number of that length.
    """
    rounded = number.to_integral_value(rounding=rounding)
    if rounded.adjusted() >= MAX_DIGITS:
        return -_FIRST_TOO_LONG if rounded.is_signed() else _FIRST_TOO_LONG
    return int(format(rounded, "f"))


def _exceeds(low: Decimal | int | float, high: Decimal | int | float) -> bool:
    """
    Whether the first end of a Range is greater than the second.

    Both ends are doubles, or neither is.

    One end may be an integer from a JSON number and the other a decimal
    read from text. Compared as they stand, the integer would become a
    decimal first, which is the costliest step there is for a long one. An
    integer is greater than a number exactly when it is greater than that
    number rounded down, and less when it is less than the number rounded
    up, so beside a long integer the decimal is rounded instead.
    """
    if isinstance(low, int) and isinstance(high, Decimal):
        if not high.is_finite():
            return high.is_signed()
        if low.bit_length() > _SHORT_BITS:
            return low > _whole(high, ROUND_FLOOR)
    elif isinstance(low, Decimal) and isinstance(high, int):
        if not low.is_finite():
            return not low.is_signed()
        if high.bit_length() > _SHORT_BITS:
            return _whole(low, ROUND_CEILING) > high
    # Two of a kind, or a short integer, which becomes a decimal at once.
    return low > high


class _Limit:
    """A limit as a number, rounded to a whole number only when one is needed."""

    __slots__ = ("number", "_up", "_down", "_double")

    def __init__(self, number: Decimal) -> None:
        self.number = number
        self._up: int | None = None
        self._down: int | None = None
        self._double: float | None = None

    @property
    def up(self) -> int:
        """The smallest whole number that is not below the limit."""
        if self._up is None:
            self._up = _whole(self.number, ROUND_CEILING)
        return self._up

    @property
    def down(self) -> int:
        """The largest whole number that is not above the limit."""
        if self._down is None:
            self._down = _whole(self.number, ROUND_FLOOR)
        return self._down

    @property
    def double(self) -> float:
        """The double the limit rounds to, which a double is held to."""
        if self._double is None:
            self._double = float(self.number)
        return self._double


# The limits read during one call of ``validate_form_data``, or during one
# block of ``limits_kept``.
_LIMITS: ContextVar[dict[tuple[type, Any], _Limit | None] | None] = ContextVar(
    "_LIMITS", default=None
)


def _read_limit(limit: Any) -> _Limit | None:
    number = exact_number(limit)
    return None if number is None else _Limit(number)


def _limit(limit: Any) -> _Limit | None:
    """
    Return a limit as a number, or None when it is not one.

    Every value of a list meets the same limits, so a limit is read once in
    a call of ``validate_form_data`` and kept until that call returns, or
    until the block of ``limits_kept`` ends that the call is made in. Each
    limit of the template is kept, however many it declares: a fixed number
    of places would be used up by a template with more limits than that, and
    every value would then pay for reading its limits again. What is kept is
    no larger than the limits of the template itself, and nothing outlives
    the call or the block. Only what a schema ordinarily holds is kept: a
    number, or text no longer than a number can be. Anything else is read
    each time.
    """
    if isinstance(limit, bool) or limit is None:
        return None
    if isinstance(limit, int):
        if not is_whole(limit):
            # An integer too long to be a number is no limit, and is not kept.
            return None
    elif not (
        isinstance(limit, float)
        or (isinstance(limit, str) and len(limit) <= _MAX_LIMIT_TEXT)
    ):
        return _read_limit(limit)
    kept = _LIMITS.get()
    if kept is None:
        return _read_limit(limit)
    # 2**70 and 2.0**70 are equal and are not read alike, so each kind of
    # limit has its own place.
    place = (type(limit), limit)
    if place not in kept:
        kept[place] = _read_limit(limit)
    return kept[place]


def _outside(
    number: Decimal | int | float, low: Any, high: Any, label: str
) -> str | None:
    if (
        type(number) is int
        and (low is None or (type(low) is int and -_PLAIN <= low <= _PLAIN))
        and (high is None or (type(high) is int and -_PLAIN <= high <= _PLAIN))
    ):
        # An integer beside the limits of an integer type, as the schema
        # holds them for most values: compared as they stand.
        if low is not None and number < low:
            return f"Value must be at least {low} ({label})"
        if high is not None and number > high:
            return f"Value must be at most {high} ({label})"
        return None
    lowest, highest = _limit(low), _limit(high)
    if isinstance(number, float):
        # A double is held to the doubles its limits round to.
        if lowest is not None and number < lowest.double:
            return f"Value must be at least {low} ({label})"
        if highest is not None and number > highest.double:
            return f"Value must be at most {high} ({label})"
        return None
    # A long integer is below a limit exactly when it is below the limit
    # rounded up, and above it when above the limit rounded down. Compared
    # that way it need not become a decimal first. A short integer becomes
    # one at once, and for it the limit need not be rounded.
    long = isinstance(number, int) and number.bit_length() > _SHORT_BITS
    if lowest is not None and number < (lowest.up if long else lowest.number):
        return f"Value must be at least {low} ({label})"
    if highest is not None and number > (highest.down if long else highest.number):
        return f"Value must be at most {high} ({label})"
    return None


# In place of the number of a Property, which is read when a limit is met.
_UNREAD: Any = object()

_HELD_TO = (
    ("allowedRange", "allowed range"),
    ("constraints", "range of the value type"),
)


def _range_violation(
    schema_elem: dict[str, Any], number: Any, value: Any = None
) -> str | None:
    """
    Check a number against SMT/AllowedRange and the XSD type bounds.

    The two ends of a Range are read before, to be put in order. The value
    of a Property is passed as it stands, with ``_UNREAD`` for the number,
    and is read as a number only when its element has a limit with an end.
    A schema built from a template carries ``constraints`` on every
    Property, with both ends empty where the value type has no limits, and
    those are no limit.
    """
    if number is None:
        return None
    exact, type_limits = _numbers_of(schema_elem.get("valueType"))
    for key, label in _HELD_TO:
        bounds = schema_elem.get(key)
        if not isinstance(bounds, dict):
            continue
        low, high = bounds.get("min"), bounds.get("max")
        if low is None and high is None:
            continue
        if number is _UNREAD:
            number = _as_number(value, exact)
            if number is None:
                return None
        message = _outside(number, low, high, label)
        if message:
            return message
    # The limits of the 64-bit types are not in "constraints": a browser
    # cannot hold them as numbers.
    if type_limits and (type_limits[0] is not None or type_limits[1] is not None):
        if number is _UNREAD:
            number = _as_number(value, exact)
            if number is None:
                return None
        return _outside(
            number, type_limits[0], type_limits[1], "range of the value type"
        )
    return None


def _validate_property_requirements(
    schema_elem: dict[str, Any],
    value: Any,
    errors: list[ValidationError],
    warnings: list[ValidationError],
    elem_path: str,
) -> None:
    """Check a Property value against the requirements of the template."""
    allowed = [
        str(option.get("value"))
        for option in schema_elem.get("allowedValues") or []
        if isinstance(option, dict) and option.get("value") is not None
    ]
    pattern = schema_elem.get("pattern")
    examples = {str(e).strip() for e in schema_elem.get("exampleValues") or []}
    # The value list, the pattern and the examples compare the value as text.
    # Without any of them nothing does.
    text = (
        _as_text(
            value,
            max(
                [_MAX_PATTERN_INPUT if pattern else 0]
                + [len(option) for option in allowed]
                + [len(example) for example in examples]
            ),
        )
        if allowed or pattern or examples
        else None
    )
    if allowed:
        is_boolean = isinstance(value, bool) or "bool" in str(
            schema_elem.get("valueType") or ""
        ).lower()
        matches = text is not None and (
            text in allowed
            or (is_boolean and text.lower() in {option.lower() for option in allowed})
        )
        if not matches:
            preview = ", ".join(allowed[:8]) + (" ..." if len(allowed) > 8 else "")
            if schema_elem.get("allowedValuesStrict"):
                errors.append(
                    ValidationError(
                        field=elem_path,
                        message=f"Value must be one of: {preview}",
                        code="not_allowed",
                    )
                )
            else:
                warnings.append(
                    ValidationError(
                        field=elem_path,
                        message=f"Value is not in the value list of the template ({preview})",
                        code="not_in_value_list",
                    )
                )

    if pattern and text is not None and len(text) <= _MAX_PATTERN_INPUT:
        try:
            if re.fullmatch(pattern, text) is None:
                errors.append(
                    ValidationError(
                        field=elem_path,
                        message=f"Value does not match the pattern required by the template: {pattern}",
                        code="pattern_mismatch",
                    )
                )
        except re.error:
            pass

    # Read as a number only where a limit asks for one.
    range_message = _range_violation(schema_elem, _UNREAD, value)
    if range_message:
        errors.append(
            ValidationError(field=elem_path, message=range_message, code="out_of_range")
        )

    max_length = schema_elem.get("maxLength")
    if isinstance(max_length, int) and isinstance(value, str) and len(value.strip()) > max_length:
        warnings.append(
            ValidationError(
                field=elem_path,
                message=(
                    f"Value is longer than the value format "
                    f"{schema_elem.get('valueFormat') or ''} allows ({max_length} characters)"
                ).replace("  ", " "),
                code="value_format",
            )
        )

    hint = schema_elem.get("formatHint")
    if isinstance(hint, dict) and hint.get("id") and not allowed:
        problem = check_format(hint["id"], value)
        if problem:
            warnings.append(
                ValidationError(
                    field=elem_path,
                    message=f"Value {problem}",
                    code="format_hint",
                )
            )

    if not allowed and not isinstance(value, bool) and text not in ("0", "1"):
        if text is not None and text in examples:
            warnings.append(
                ValidationError(
                    field=elem_path,
                    message="Still contains the example value from the template",
                    code="example_value",
                )
            )


def _as_text(value: Any, longest: int) -> str | None:
    """
    A value as text, or None for an integer longer than ``longest`` characters.

    The text is only compared with texts of at most ``longest`` characters. An
    integer of ``b`` bits is at least ``2**(b - 1)``, and ten is less than
    ``2**3.322``, so with ``b - 1`` of at least 3.322 bits for each of them it
    has more digits than that and equals none of them. Writing such an
    integer out to find that it matches nothing would cost more than every
    other check: 4300 digits take as long as a few hundred ordinary values.
    """
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int) and (value.bit_length() - 1) * 1000 >= 3322 * longest:
        return None
    return str(value).strip()


def _value_matches_type(value: Any, value_type: str | None) -> bool:
    if value_type is None:
        return True

    if _numbers_of(value_type)[0] and _plain_integer(value) is not None:
        # An ordinary integer is a value of every integer type and of
        # xs:decimal.
        return True
    type_str = str(value_type).lower()
    normalized_value = value.strip() if isinstance(value, str) else value
    try:
        if get_integer_bounds(str(value_type)) is not None or "int" in type_str:
            # Read exactly: a float rounds integers above 2**53 and would take
            # 9007199254740993.5 for a whole number.
            return isinstance(normalized_value, bool) or is_whole(normalized_value)
        if "decimal" in type_str:
            # xs:decimal has neither infinity nor NaN. An integer is one
            # whenever it is not too long, which needs no conversion.
            if isinstance(normalized_value, int):
                return is_whole(normalized_value)
            return exact_number(normalized_value) is not None
        if any(t in type_str for t in ("float", "double")):
            float(normalized_value)
            return True
        if "bool" in type_str:
            if isinstance(normalized_value, bool):
                return True
            return str(normalized_value).lower() in ("true", "false", "1", "0", "yes", "no")
        if "gyearmonth" in type_str:
            return bool(
                re.match(r"^-?\d{4,}-(0[1-9]|1[0-2])(Z|[+-]\d{2}:\d{2})?$", str(normalized_value))
            )
        if "gyear" in type_str:
            return bool(re.match(r"^-?\d{4,}(Z|[+-]\d{2}:\d{2})?$", str(normalized_value)))
        if "duration" in type_str:
            return bool(
                re.match(
                    r"^-?P(?=\d|T\d)(\d+Y)?(\d+M)?(\d+D)?(T(?=\d)(\d+H)?(\d+M)?(\d+(\.\d+)?S)?)?$",
                    str(normalized_value),
                )
            )
        if "datetime" in type_str or "date" in type_str:
            from datetime import date, datetime

            if "datetime" in type_str:
                datetime.fromisoformat(str(normalized_value))
            else:
                # xs:date allows an optional time zone suffix
                date.fromisoformat(
                    re.sub(r"(Z|[+-]\d{2}:\d{2})$", "", str(normalized_value))
                )
            return True
        if "time" in type_str:
            from datetime import time

            time.fromisoformat(str(normalized_value))
            return True
    except Exception:
        return False

    return True


def _is_valid_reference(value: str) -> bool:
    if not value:
        return False
    normalized = value.strip()
    if not normalized:
        return False
    return bool(_URI_SCHEME_PATTERN.match(normalized) or _IRDI_PATTERN.match(normalized))


def _is_blank_value(value: Any) -> bool:
    if value is None:
        return True
    return isinstance(value, str) and value.strip() == ""
