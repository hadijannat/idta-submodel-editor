# SPDX-License-Identifier: MPL-2.0
"""Check all concept descriptions before any duplicate or collision decisions."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Iterator
from xml.etree import ElementTree

from aas_core3 import jsonization as j30
from aas_core3 import xmlization as x30
from aas_core3_1 import jsonization as j31
from aas_core3_1 import xmlization as x31
from aas_core3_1.constants import IEC_61360_DATA_TYPES_WITH_UNIT
from basyx.aas import model

from app.utils.concept_inventory import digest, representation


def _events(root: ElementTree.Element) -> Iterator[tuple[str, ElementTree.Element]]:
    """Reuse the already parsed tree. The independent SDK needs start and end events."""
    yield "start", root
    for child in root:
        yield from _events(child)
    yield "end", root


_WITH_UNIT = frozenset(member.value for member in IEC_61360_DATA_TYPES_WITH_UNIT)
_MAX_POSITIONS = 5


def _review_fields(concept: dict, shell_ids: set[str]) -> tuple[str, ...]:
    """Describe only observed omissions. Never copy text, values or IDs to notices."""
    identifier = concept.get("id")
    duplicate = isinstance(identifier, str) and identifier and identifier in shell_ids
    missing_unit = empty_symbol = empty_name = False
    specifications = concept.get("embeddedDataSpecifications")
    if isinstance(specifications, list):
        for item in specifications:
            if not isinstance(item, dict):
                continue
            spec = item.get("dataSpecificationContent")
            if (
                not isinstance(spec, dict)
                or spec.get("modelType") != "DataSpecificationIec61360"
            ):
                continue
            kind = spec.get("dataType")
            if (
                isinstance(kind, str)
                and kind in _WITH_UNIT
                and spec.get("unit") in (None, "")
                and spec.get("unitId") is None
            ):
                missing_unit = True
            if spec.get("symbol") == "":
                empty_symbol = True
            names = spec.get("preferredName")
            if isinstance(names, list) and any(
                isinstance(name, dict) and name.get("text") == "" for name in names
            ):
                empty_name = True
    hints = []
    if missing_unit:
        hints.append("Confirm the unit or unit ID for AAS 3.1.")
    if empty_symbol:
        hints.append("Correct or omit the empty symbol.")
    if empty_name:
        hints.append("Supply the missing preferred name.")
    if duplicate:
        hints.append("Resolve the shared concept and shell ID.")
    return tuple(hints)


class SourceConcepts:
    """Compare occurrences, including repeats, without keeping a second model in memory."""

    def __init__(self) -> None:
        self._expected: list[str | None] = []
        self._hints: dict[int, tuple[str, ...]] = {}

    def _record(self, obj: object, shell_ids: set[str]) -> None:
        if not isinstance(obj, dict):
            self._expected.append(None)
            return
        try:
            text = json.dumps(
                obj,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            self._expected.append(digest(text))
        except (ValueError, RecursionError):
            self._expected.append(None)
            return
        if len(self._hints) < _MAX_POSITIONS and (
            hints := _review_fields(obj, shell_ids)
        ):
            self._hints[len(self._expected)] = hints

    def collect_json(self, document: object) -> None:
        if isinstance(document, dict):
            concepts = document.get("conceptDescriptions", [])
            if isinstance(concepts, list):
                shells = document.get("assetAdministrationShells")
                shell_ids = {
                    shell["id"]
                    for shell in (shells if isinstance(shells, list) else [])
                    if isinstance(shell, dict) and isinstance(shell.get("id"), str)
                }
                for concept in concepts:
                    self._record(concept, shell_ids)
            else:
                self._expected.append(None)

    def collect_xml(self, root: ElementTree.Element) -> None:
        # Use the source namespace, before BaSyx maps old templates to AAS 3.1.
        shell_ids = {
            node.text
            for node in root.findall(
                "{*}assetAdministrationShells/{*}assetAdministrationShell/{*}id"
            )
            if node.text
        }
        for group in root:
            if group.tag.rsplit("}", 1)[-1] != "conceptDescriptions":
                continue
            for node in group:
                try:
                    if node.tag == f"{{{x30.NAMESPACE}}}conceptDescription":
                        cd30 = x30.concept_description_from_iterparse(_events(node))
                        self._record(j30.to_jsonable(cd30), shell_ids)
                    else:
                        cd31 = x31.concept_description_from_iterparse(_events(node))
                        self._record(j31.to_jsonable(cd31), shell_ids)
                except (
                    x30.DeserializationException,
                    x31.DeserializationException,
                    ValueError,
                    RecursionError,
                ):
                    self._expected.append(None)

    def notice(self, decoded: Iterable[model.ConceptDescription]) -> str | None:
        """Show the first affected source positions, never the text or identifiers."""
        found = Counter(digest(representation(cd)) for cd in decoded)
        positions = []
        guidance = []
        changed = 0
        for position, key in enumerate(self._expected, start=1):
            if key is not None and found[key]:
                found[key] -= 1
            else:
                changed += 1
                if len(positions) < _MAX_POSITIONS:
                    positions.append(str(position))
                    if hints := self._hints.get(position):
                        advice = " ".join(hints)
                        guidance.append(
                            f"For position {position}, {advice[0].lower()}{advice[1:]}"
                        )
        if not changed and not found.total():
            return None
        if changed:
            where = ", ".join(positions)
            if changed > len(positions):
                where += f" and {changed - len(positions)} more"
            label = "position" if changed == 1 else "positions"
            notice = (
                "The reader could not preserve every concept description. "
                f"Check source {label} {where} (counting from 1) before export."
            )
            return " ".join([notice, *guidance])
        return "The reader added unexpected concept descriptions. Repair the source before export."
