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
from basyx.aas import model

from app.utils.concept_inventory import digest, representation


def _events(root: ElementTree.Element) -> Iterator[tuple[str, ElementTree.Element]]:
    """Reuse the already parsed tree. The independent SDK needs start and end events."""
    yield "start", root
    for child in root:
        yield from _events(child)
    yield "end", root


class SourceConcepts:
    """Compare occurrences, including repeats, without keeping a second model in memory."""

    def __init__(self) -> None:
        self._expected: list[str | None] = []

    def _record(self, obj: object) -> None:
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

    def collect_json(self, document: object) -> None:
        if isinstance(document, dict):
            concepts = document.get("conceptDescriptions", [])
            if isinstance(concepts, list):
                for concept in concepts:
                    self._record(concept)
            else:
                self._expected.append(None)

    def collect_xml(self, root: ElementTree.Element) -> None:
        # Use the source namespace, before BaSyx maps old templates to AAS 3.1.
        for group in root:
            if group.tag.rsplit("}", 1)[-1] != "conceptDescriptions":
                continue
            for node in group:
                try:
                    if node.tag == f"{{{x30.NAMESPACE}}}conceptDescription":
                        cd30 = x30.concept_description_from_iterparse(_events(node))
                        self._record(j30.to_jsonable(cd30))
                    else:
                        cd31 = x31.concept_description_from_iterparse(_events(node))
                        self._record(j31.to_jsonable(cd31))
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
        changed = 0
        for position, key in enumerate(self._expected, start=1):
            if key is not None and found[key]:
                found[key] -= 1
            else:
                changed += 1
                if len(positions) < 5:
                    positions.append(str(position))
        if not changed and not found.total():
            return None
        if changed:
            where = ", ".join(positions)
            if changed > len(positions):
                where += f" and {changed - len(positions)} more"
            label = "position" if changed == 1 else "positions"
            return (
                "The reader could not preserve every concept description. "
                f"Check source {label} {where} (counting from 1) before export."
            )
        return "The reader added unexpected concept descriptions. Repair the source before export."
