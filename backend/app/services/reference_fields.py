# SPDX-License-Identifier: MPL-2.0
"""Describe the final editable key of a reference without flattening its context."""

from __future__ import annotations

import re
from typing import Any

from basyx.aas import model

from app.services.submodel_elements import iterate_all_elements

PRIMARY_SEMANTIC_REQUIRED = (
    "Keep the main semantic ID while supplemental semantic IDs are present (AASd-118)."
)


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


def source_link_notices(
    submodel: model.Submodel, store: model.DictIdentifiableStore[model.Identifiable]
) -> list[str]:
    """Describe two verifiable local discrepancies without retargeting any key."""
    notices: list[str] = []
    # Cache collection names for repeated endpoint checks in large lists.
    names: dict[int, tuple[set[str], set[str]]] = {}

    def names_a_concept(ref: model.Reference | None) -> bool:
        if not isinstance(ref, model.ModelReference) or len(ref.key) != 1:
            return False
        key = ref.key[0]
        return (
            key.type == model.KeyTypes.SUBMODEL
            and key.value in store
            and isinstance(store.get_item(key.value), model.ConceptDescription)
        )

    def different_spelling(ref: model.Reference | None) -> bool:
        if (
            not isinstance(ref, model.ModelReference)
            or len(ref.key) < 3
            or ref.key[0].type != model.KeyTypes.SUBMODEL
            or ref.key[-2].type != model.KeyTypes.SUBMODEL_ELEMENT_COLLECTION
            or ref.key[-1].type != model.KeyTypes.PROPERTY
        ):
            return False
        parent = model.ModelReference(
            key=ref.key[:-1], type_=model.SubmodelElementCollection
        )
        try:
            group = parent.resolve(store)
        except (IndexError, TypeError, ValueError, KeyError):
            return False
        if id(group) not in names:
            keys = {x.id_short for x in group.value if x.id_short}
            props = {
                x.id_short.casefold()
                for x in group.value
                if isinstance(x, model.Property) and x.id_short
            }
            names[id(group)] = keys, props
        exact, folded = names[id(group)]
        target = ref.key[-1].value
        return target not in exact and target.casefold() in folded

    if names_a_concept(submodel.semantic_id):
        notices.append(
            "The source submodel's semantic ID names a Submodel, but the matching "
            "local object is a ConceptDescription. Confirm the key type with the publisher."
        )
    code_count = case_count = 0
    for element in iterate_all_elements(submodel.submodel_element):
        if isinstance(element, model.Property) and names_a_concept(element.value_id):
            code_count += 1
        if isinstance(element, model.RelationshipElement):
            for ref in (element.first, element.second):
                if different_spelling(ref):
                    case_count += 1
    if code_count:
        notices.append(
            f"Check {code_count} source value ID(s) with the publisher. The key type is "
            "Submodel, but the matching local object is a ConceptDescription."
        )
    if case_count:
        notices.append(
            f"Check {case_count} source relationship endpoint(s). The property name "
            "differs in letter case from a local target. Confirm the final key "
            "against the exact idShort before sharing."
        )
    return notices
