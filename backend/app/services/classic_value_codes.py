# SPDX-License-Identifier: MPL-2.0
"""Keep a revised string and its existing coded reference consistent (AASd-007)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from basyx.aas import model

from app.utils.concept_inventory import digest, representation


MESSAGE = (
    "This value and value ID do not match. Use the ID for the new value "
    "from the template or explicitly remove the old value ID."
)


def global_id(ref: model.Reference | None) -> str | None:
    if (
        isinstance(ref, model.ExternalReference)
        and ref.referred_semantic_id is None
        and len(ref.key) == 1
        and ref.key[0].type == model.KeyTypes.GLOBAL_REFERENCE
    ):
        return ref.key[0].value
    return None


def add_value_list_uses(
    choices: list[dict[str, Any]], concepts: Iterable[model.ConceptDescription],
) -> None:
    """Locate exact references before the form combines equivalent menu entries.

    Count from one in each original IEC list. The containing definition's
    digest distinguishes variants that share an ID. Only call this for a
    complete read whose concept contents matched the source.
    """
    by_id = {choice["id"]: choice for choice in choices}
    for concept in concepts:
        fingerprint = None
        for number, spec in enumerate(concept.embedded_data_specifications, 1):
            content = spec.data_specification_content
            if not isinstance(content, model.DataSpecificationIEC61360):
                continue
            positions: dict[str, list[int]] = {}
            for index, pair in enumerate(content.value_list or (), 1):
                target = global_id(pair.value_id)
                if target and target in by_id:
                    positions.setdefault(target, []).append(index)
            for target, entries in positions.items():
                if fingerprint is None:
                    fingerprint = digest(representation(concept))
                by_id[target].setdefault("valueListUses", []).append({
                    "conceptId": concept.id,
                    "definitionSha256": fingerprint,
                    "specification": number,
                    "positions": entries,
                })


def source_code_disagrees(
    element: model.SubmodelElement,
    concept: model.ConceptDescription,
    content: model.DataSpecificationIEC61360,
) -> bool:
    """Compare only an exact text with a single unambiguous local value pair."""
    if (
        not isinstance(element, model.Property)
        or not isinstance(element.value, str)
        or not element.value.strip()
        or not content.value_list
        or global_id(element.semantic_id) != concept.id
        or len(concept.embedded_data_specifications or []) != 1
    ):
        return False
    source = global_id(element.value_id)
    if not source:
        return False
    matches = [p for p in content.value_list if p.value == element.value]
    if len(matches) != 1:
        return False
    proposed = global_id(matches[0].value_id)
    return bool(proposed and source != proposed)


CONFLICT_MESSAGE = (
    "The source disagrees about this value ID. You changed the value. "
    "Remove the old value ID or supply a replacement confirmed by the publisher."
)


def retains_disputed_id(
    original: object, identifier: str | None, data: dict[str, Any],
) -> bool:
    """An unchanged pair may be reviewed as supplied. Never guess a replacement."""
    value = data.get("value", original)
    code = data.get("valueId", identifier)
    return bool(
        identifier and code == identifier and value not in (None, "") and value != original
    )


def disputed_values(
    store: model.DictObjectStore, elements: Iterable[model.SubmodelElement],
) -> dict[tuple[str, str], set[str]]:
    """Remember source text before a new row has its examples cleared."""
    result: dict[tuple[str, str], set[str]] = {}
    for prop in elements:
        if not isinstance(prop, model.Property) or not isinstance(prop.value, str):
            continue
        code = global_id(prop.value_id)
        concept_id = global_id(prop.semantic_id)
        if not code or not concept_id or concept_id not in store:
            continue
        concept = store.get_item(concept_id)
        if not isinstance(concept, model.ConceptDescription):
            continue
        for spec in concept.embedded_data_specifications or []:
            content = spec.data_specification_content
            if isinstance(content, model.DataSpecificationIEC61360) and source_code_disagrees(
                prop, concept, content
            ):
                result.setdefault((concept_id, code), set()).add(prop.value)
    return result


def existing_pairs(
    prop: model.SubmodelElement, concept: model.ConceptDescription,
) -> list[dict[str, str]]:
    """Only offer a one-to-one dictionary that identifies the original code.

    Some templates use a single model key in the field but a global reference
    in the list. Keep the field's reference unchanged until a new code is chosen.
    """
    if not isinstance(prop, model.Property) or prop.value_type is not model.datatypes.String:
        return []
    ref = prop.value_id
    if (
        ref is None
        or ref.referred_semantic_id is not None
        or len(ref.key) != 1
        or ref.key[0].type not in (
            model.KeyTypes.GLOBAL_REFERENCE,
            model.KeyTypes.SUBMODEL,
            model.KeyTypes.CONCEPT_DESCRIPTION,
        )
        or global_id(prop.semantic_id) != concept.id
        or len(concept.embedded_data_specifications or []) != 1
    ):
        return []
    spec, = concept.embedded_data_specifications
    content = spec.data_specification_content
    if not isinstance(content, model.DataSpecificationIEC61360) or not content.value_list:
        return []
    pairs: dict[str, str] = {}
    seen: set[str] = set()
    for pair in content.value_list:
        text, identifier = pair.value, global_id(pair.value_id)
        if (
            not text or text.strip() != text or text in pairs
            or not identifier or identifier.strip() != identifier or identifier in seen
        ):
            return []
        pairs[text] = identifier
        seen.add(identifier)
    # A new row is a copy whose example text has already been cleared.
    code = ref.key[0].value
    if len(pairs) < 2 or code not in seen or (
        prop.value is not None and pairs.get(prop.value) != code
    ):
        return []
    return [{"value": text, "valueId": pairs[text]} for text in sorted(pairs)]


def mismatched(
    pairs: list[dict[str, str]],
    original: object,
    identifier: str | None,
    semantic_id: str | None,
    data: dict[str, Any],
) -> bool:
    """An omitted ID is retained. A deliberate removal is allowed."""
    value = data.get("value", original)
    code = data.get("valueId", identifier)
    if not pairs or code in (None, "") or value in (None, ""):
        return False
    if value == original and code == identifier:
        return False
    return data.get("semanticId", semantic_id) != semantic_id or not any(
        p["value"] == value and p["valueId"] == code for p in pairs
    )


def apply_value_id(
    store: model.DictObjectStore, prop: model.Property, data: dict[str, Any],
    conflicts: dict[tuple[str, str], set[str]],
) -> dict[str, Any]:
    """Apply a confirmed replacement using the reference kind from the dictionary."""
    if prop.value_id is None or not ("value" in data or "valueId" in data):
        return data
    semantic_id = global_id(prop.semantic_id)
    if not semantic_id or semantic_id not in store:
        return data
    concept = store.get_item(semantic_id)
    if not isinstance(concept, model.ConceptDescription):
        return data
    code = global_id(prop.value_id)
    disputed = conflicts.get((semantic_id, code)) if code else None
    if disputed and (prop.value is None or prop.value in disputed):
        # A copied row can reuse the original pair only if the original text
        # can be identified without guessing between conflicting examples.
        original = prop.value
        if original is None and len(disputed) == 1:
            original = next(iter(disputed))
        if retains_disputed_id(original, code, data):
            raise ValueError(CONFLICT_MESSAGE)
        # Clearing a copied row must not make its disputed dictionary look
        # trustworthy. Handle unchanged pairs and explicit decisions normally.
        return data
    pairs = existing_pairs(prop, concept)
    if not pairs:
        return data
    current = prop.value_id.key[0].value
    if mismatched(pairs, prop.value, current, semantic_id, data):
        raise ValueError(MESSAGE)
    code = data.get("valueId")
    if code and code != current and data.get("value", prop.value) not in (None, ""):
        prop.value_id = model.ExternalReference(
            key=(model.Key(model.KeyTypes.GLOBAL_REFERENCE, code),)
        )
        return {key: value for key, value in data.items() if key != "valueId"}
    return data
