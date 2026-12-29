# SPDX-License-Identifier: MPL-2.0
"""Keep ordered shell references and concept definitions during BaSyx decoding."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator, MutableSet
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, TypeVar

from aas_core3_1.constants import IEC_61360_DATA_TYPES_WITH_UNIT
from basyx.aas import model
from basyx.aas.adapter.json import AASToJsonEncoder

T = TypeVar("T")


class InSourceOrder(MutableSet[T]):
    """Set semantics with stable iteration in both the XML and JSON writers."""

    def __init__(self, values: Iterable[T] = ()):
        self._data = dict.fromkeys(values)

    def __contains__(self, item: object) -> bool:
        return item in self._data

    def __iter__(self) -> Iterator[T]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def add(self, item: T) -> None:
        self._data[item] = None

    def discard(self, item: T) -> None:
        self._data.pop(item, None)


# Decoder callbacks are class methods. Keep concurrent and nested reads isolated.
_pairs: ContextVar[list | None] = ContextVar("value_pairs", default=None)
_concepts: ContextVar[list | None] = ContextVar("concepts", default=None)


@contextmanager
def collect_pairs() -> Iterator[list]:
    pairs: list = []
    token = _pairs.set(pairs)
    try:
        yield pairs
    finally:
        _pairs.reset(token)


def record_pair(pair: T) -> T:
    if (pairs := _pairs.get()) is not None:
        pairs.append(pair)
    return pair


def ordered_pairs(pairs: list, decoded: set) -> InSourceOrder:
    # Let the SDK decide which values are valid, including its failsafe mode.
    return InSourceOrder([*(p for p in pairs if p in decoded), *decoded])


@contextmanager
def collect_concepts() -> Iterator[list[model.ConceptDescription]]:
    concepts: list[model.ConceptDescription] = []
    token = _concepts.set(concepts)
    try:
        yield concepts
    finally:
        _concepts.reset(token)


def ordered_shell(*args, **kwargs) -> model.AssetAdministrationShell:
    """Both BaSyx readers add references individually to a default unordered set."""
    shell = model.AssetAdministrationShell(*args, **kwargs)
    shell.submodel = InSourceOrder(shell.submodel)
    return shell


def ordered_extension(*args, **kwargs) -> model.Extension:
    """The XML reader adds references one at a time."""
    extension = model.Extension(*args, **kwargs)
    extension.refers_to = InSourceOrder(extension.refers_to)
    return extension


def ordered_concept(*args, **kwargs) -> model.ConceptDescription:
    cd = model.ConceptDescription(*args, **kwargs)
    cd.is_case_of = InSourceOrder(cd.is_case_of)
    return cd


def record_concept(cd: model.ConceptDescription) -> model.ConceptDescription:
    if (concepts := _concepts.get()) is not None:
        concepts.append(cd)
    return cd


def representation(cd: model.ConceptDescription) -> str:
    return json.dumps(
        cd,
        cls=AASToJsonEncoder,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_MEASURE_TYPES = frozenset(kind.value for kind in IEC_61360_DATA_TYPES_WITH_UNIT)


def required_unit_issue(store: model.DictIdentifiableStore) -> str | None:
    """Check AASc-3a-009 on the definitions actually selected for delivery."""
    for obj in store:
        if not isinstance(obj, model.ConceptDescription):
            continue
        for spec in obj.embedded_data_specifications:
            content = spec.data_specification_content
            if (
                isinstance(content, model.DataSpecificationIEC61360)
                and content.data_type is not None
                and content.data_type.name in _MEASURE_TYPES
                and not (content.unit or "").strip()
                and content.unit_id is None
            ):
                return (
                    "An IEC 61360 measure or currency requires a unit or unit ID "
                    "(AASc-3a-009). Confirm the missing unit with the publisher."
                )
    return None


class ConceptInventory:
    """Hold only conflicts, repeated definitions and collisions with other objects."""

    def __init__(
        self,
        concepts: Iterable[model.ConceptDescription],
        store: model.DictIdentifiableStore,
    ):
        self.conflicts: dict[str, dict[str, model.ConceptDescription]] = {}
        self.collisions: dict[str, model.ConceptDescription] = {}
        self.duplicates = 0
        groups: dict[str, list[model.ConceptDescription]] = {}
        for cd in concepts:
            groups.setdefault(cd.id, []).append(cd)
        for identifier, group in groups.items():
            previous = store.get_item(identifier) if identifier in store else None
            if not isinstance(previous, model.ConceptDescription):
                self.collisions[identifier] = group[0]
            if len(group) < 2:
                continue
            variants = {digest(representation(cd)): cd for cd in group}
            self.duplicates += len(group) - len(variants)
            if len(variants) > 1:
                self.conflicts[identifier] = variants

    def choices(self) -> list[dict[str, Any]]:
        return [
            {
                "id": identifier,
                "key": digest(identifier),
                "options": [
                    {"sha256": key, "definition": json.loads(representation(cd))}
                    for key, cd in variants.items()
                ],
            }
            for identifier, variants in self.conflicts.items()
        ]

    def notices(self) -> list[str]:
        messages = []
        if self.conflicts:
            messages.append(
                f"{len(self.conflicts)} concept ID(s) have conflicting definitions. "
                "Review each definition before exporting."
            )
        if self.duplicates:
            messages.append(
                f"The package repeats {self.duplicates} identical concept definition(s). "
                "Each identical definition is kept once."
            )
        if self.collisions:
            messages.append(
                f"{len(self.collisions)} concept ID(s) are also used by a different kind "
                "of object. Give that object a new ID to include the original definition."
            )
        return messages

    def apply(
        self,
        store: model.DictIdentifiableStore,
        selections: Any,
        *,
        exporting: bool,
    ) -> None:
        """A neutral form omits unresolved definitions. Output requires an exact choice."""
        chosen = selections if isinstance(selections, dict) else {}
        if exporting and selection_errors(self.choices(), selections):
            raise ValueError(
                "Review all conflicting concept definitions in this source package."
            )
        for identifier, variants in self.conflicts.items():
            previous = store.get_item(identifier) if identifier in store else None
            if isinstance(previous, model.ConceptDescription):
                store.remove(previous)
            selected = chosen.get(digest(identifier))
            if (
                isinstance(selected, str)
                and selected in variants
                and identifier not in store
            ):
                store.add(variants[selected])
        if not exporting:
            return

        # A colliding template ID may now be free after instance creation.
        for identifier, definition in self.collisions.items():
            if identifier not in store:
                store.add(definition)
            elif not isinstance(store.get_item(identifier), model.ConceptDescription):
                raise ValueError(
                    "A concept still shares an identifier with another object. "
                    "Assign a new instance ID or correct the source package before export."
                )

        if issue := required_unit_issue(store):
            raise ValueError(issue)


def selection_errors(choices: list[dict], selections: Any) -> dict[str, str]:
    """Never use a stale decision from another template or accept supplied definition text."""
    if selections is None:
        selections = {}
    if not isinstance(selections, dict) or set(selections) - {
        c["key"] for c in choices
    }:
        return {
            "": "These concept choices do not match this source. Review the current package."
        }
    return {
        choice[
            "key"
        ]: f"Select a definition for {choice['id']} in the instance settings."
        for choice in choices
        if selections.get(choice["key"]) not in [o["sha256"] for o in choice["options"]]
    }
