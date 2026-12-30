# SPDX-License-Identifier: MPL-2.0
"""Resolve template alternatives and protect links when omitting instance elements."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator

from basyx.aas import model
from basyx.aas.adapter import json as aas_json

from app.services.submodel_elements import iterate_all_elements
from app.services.template_constraints import normalize_cardinality, parse_cardinality, qualifier_family


def _explicit_count(item: model.SubmodelElement) -> str | None:
    counts = {
        normalize_cardinality(q.value)
        for q in item.qualifier
        if qualifier_family(q.type) in ("cardinality", "multiplicity")
    }
    return counts.pop() if len(counts) == 1 else None


def omit_cleared_list(item: model.SubmodelElement, data: dict) -> bool:
    """An optional list may be absent even when its single prototype requires rows."""
    if not isinstance(item, model.SubmodelElementList) or data.get("items") != []:
        return False
    if len(item.value) != 1 or _explicit_count(item) != "[0..1]":
        return False
    count = _explicit_count(next(iter(item.value)))
    # A missing qualifier is not evidence that an empty list is forbidden.
    if not count or not re.fullmatch(r"\[[1-9]\d*(?:\.\.(?:[1-9]\d*|\*))?\]", count):
        return False
    low, high = parse_cardinality(count)
    return high is None or high >= low


def _groups(submodel: model.Submodel) -> Iterator[list[model.SubmodelElement]]:
    groups: dict[tuple[int, str], list[model.SubmodelElement]] = {}
    for item in iterate_all_elements(submodel.submodel_element):
        if isinstance(item.parent, model.SubmodelElementList):
            # Rows of a list are repetitions. The children inside each row
            # form their own sibling groups.
            continue
        for qualifier in item.qualifier:
            if qualifier.value and qualifier_family(qualifier.type) == "eitheror":
                group = str(qualifier.value).strip()
                if group:
                    groups.setdefault((id(item.parent), group), []).append(item)
                break
    for members in groups.values():
        if len(members) > 1:
            yield members


def _metadata(branch: model.SubmodelElement) -> tuple:
    """A form may edit an identifier or a media type without setting a value."""
    return tuple(
        (
            type(item), item.id_short, item.semantic_id,
            getattr(item, "semantic_id_list_element", None),
            getattr(item, "value_id", None), getattr(item, "content_type", None),
        )
        for item in iterate_all_elements([branch])
    )


def original_choices(submodel: model.Submodel) -> dict[int, tuple]:
    """Record the source before applying any edits, including sparse list edits."""
    original = {}
    for group in _groups(submodel):
        for item in group:
            original[id(item)] = _metadata(item)
        owner = group[0].parent
        if isinstance(owner, model.SubmodelElementCollection) and _optional_holder(
            owner, len(group)
        ):
            original[id(owner)] = _metadata(owner)
    return original


def _placeholder(item: model.SubmodelElement) -> bool:
    if isinstance(item, model.SubmodelElementCollection):
        return all(_placeholder(child) for child in item.value)
    if isinstance(item, model.SubmodelElementList):
        return not item.value
    if isinstance(item, model.Range):
        return item.min is None and item.max is None
    if isinstance(item, (model.Property, model.MultiLanguageProperty)):
        return item.value in (None, "") and item.value_id is None
    if isinstance(item, (model.File, model.ReferenceElement)):
        return item.value in (None, "")
    if isinstance(item, model.Blob):
        return item.value is None
    # Declarations, links and other less familiar structures can carry
    # information without a scalar value. Never silently discard them.
    return False


def _model_links(value: object) -> Iterator[tuple[str, ...]]:
    if isinstance(value, dict):
        if value.get("type") == "ModelReference" and value.get("keys"):
            yield tuple(key["value"] for key in value["keys"])
        for child in value.values():
            yield from _model_links(child)
    elif isinstance(value, list):
        for child in value:
            yield from _model_links(child)


def _optional_holder(owner: model.SubmodelElementCollection, size: int) -> bool:
    """An omitted optional collection containing only blank alternatives."""
    if len(owner.value) != size:
        return False
    if isinstance(owner.parent, model.SubmodelElementList):
        return False
    return any(
        qualifier_family(q.type) in ("cardinality", "multiplicity")
        and (normalize_cardinality(q.value) or "").startswith("[0..")
        for q in owner.qualifier
    )


def select_instance_choices(
    store: model.DictIdentifiableStore[model.Identifiable],
    submodel: model.Submodel,
    original: dict[int, tuple],
) -> None:
    """Check all choices and inbound model links before removing any placeholders."""
    if not original:
        return
    remove = []
    for group in _groups(submodel):
        selected = [member for member in group if not _placeholder(member)]
        holder = group[0].parent
        if (
            not selected
            and isinstance(holder, model.SubmodelElementCollection)
            and _optional_holder(holder, len(group))
        ):
            remove.append(holder)
        elif len(selected) != 1:
            raise ValueError(
                "Keep exactly one SMT/EitherOr alternative. Review any values already "
                "in the source and clear the other alternatives explicitly."
            )
        else:
            remove.extend(member for member in group if member is not selected[0])

    if not remove:
        return
    for member in remove:
        # A blank optional holder can have its own semantic edit. Compare the
        # whole removed subtree, including that holder, before dropping it.
        before = original.get(id(member))
        current = _metadata(member)
        # New rows are copies of the original item and have new object IDs.
        if (before != current if before is not None else current not in original.values()):
            raise ValueError("An unselected alternative contains an edit. Review its metadata.")

    remove_unreferenced(store, remove, "an unselected alternative")


def remove_unreferenced(
    store: model.DictIdentifiableStore[model.Identifiable],
    remove: list[model.SubmodelElement],
    reason: str,
) -> None:
    """Protect links anywhere in the environment, including links to descendants."""
    if not remove:
        return
    paths = {
        tuple(key.value for key in model.ModelReference.from_referable(item).key)
        for item in remove
    }
    environment = json.loads(aas_json.object_store_to_json(store), parse_int=str, parse_float=str)
    for link in _model_links(environment):
        if any(link[:end] in paths for end in range(2, len(link) + 1)):
            raise ValueError(f"An existing model link targets {reason}.")

    for member in remove:
        owner = member.parent
        if isinstance(owner, model.Submodel):
            owner.submodel_element.remove(member)
        elif isinstance(owner, model.SubmodelElementCollection):
            owner.value.remove(member)
        elif isinstance(owner, model.Entity):
            owner.statement.remove(member)
        else:
            raise ValueError(f"Review {reason} in this container before export.")
