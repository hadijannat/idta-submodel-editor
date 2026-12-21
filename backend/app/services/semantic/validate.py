# SPDX-License-Identifier: MPL-2.0
"""Pure semantic validation of an AAS environment against concept facts; no I/O.

Every finding is advisory. What cannot be decided is listed under ``unknowns``
and is never a finding. Identifiers are matched exactly and returned untouched.
"""

from __future__ import annotations

import copy
import ctypes
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from aas_core3.types import DataTypeDefXSD
from aas_core3.verification import matches_bcp_47, value_consistent_with_xsd_type

from app.services.semantic.project_data import _ref, extract
from app.utils.xsd_mapping import XSD_INTEGER_BOUNDS

_XSD = frozenset(t.value for t in DataTypeDefXSD)
_INTEGER = frozenset(XSD_INTEGER_BOUNDS)
_REAL = frozenset({"xs:double", "xs:float", "xs:decimal"})
_NONE: frozenset[str] = frozenset()
_TEXT = frozenset({"STRING", "STRING_TRANSLATABLE", "IRI", "IRDI"})

# IEC 61360 data type -> (exact, compatible, closed).
# exact: the xs types that represent the dictionary type itself.
# compatible: xs types that hold only values the dictionary type admits.
# closed: any other xs type can hold a value the dictionary type does not admit,
# so it is incompatible. A string-like dictionary type admits every lexical
# form, so nothing refutes another xs type there: no rule.
# RATIONAL*, FILE, BLOB and HTML have no xs counterpart in the AAS: no rule.
_TYPE_RULES: dict[str, tuple[frozenset[str], frozenset[str], bool]] = {
    "STRING": (frozenset({"xs:string"}), frozenset({"xs:anyURI"}), False),
    "STRING_TRANSLATABLE": (frozenset({"xs:string"}), _NONE, False),
    "IRI": (frozenset({"xs:anyURI"}), _NONE, False),
    "IRDI": (frozenset({"xs:string"}), _NONE, False),
    "BOOLEAN": (frozenset({"xs:boolean"}), _NONE, True),
    "DATE": (frozenset({"xs:date"}), _NONE, True),
    "TIME": (frozenset({"xs:time"}), _NONE, True),
    "TIMESTAMP": (frozenset({"xs:dateTime"}), _NONE, True),
    **dict.fromkeys(
        ("INTEGER_MEASURE", "INTEGER_COUNT", "INTEGER_CURRENCY"),
        (frozenset({"xs:integer"}), _INTEGER - {"xs:integer"}, True),
    ),
    **dict.fromkeys(
        ("REAL_MEASURE", "REAL_COUNT", "REAL_CURRENCY"), (_REAL, _INTEGER, True)
    ),
}


def type_compatibility(data_type: str | None, value_type: str | None) -> str | None:
    """Return exact, compatible or incompatible; None when there is no rule."""
    rule = _TYPE_RULES.get(data_type or "")
    if rule is None or value_type not in _XSD:
        return None
    exact, compatible, closed = rule
    if value_type in exact:
        return "exact"
    if value_type in compatible:
        return "compatible"
    return "incompatible" if closed else None


def _parse(value_type: str, text: str) -> Any:
    """The value a valid literal denotes; None for a type without a rule here."""
    if value_type == "xs:boolean":
        return text in ("true", "1")
    if value_type in _INTEGER or value_type == "xs:decimal":
        return Decimal(text)
    if value_type == "xs:double":
        return float(text)
    if value_type == "xs:float":
        return ctypes.c_float(float(text)).value
    return None


def _valid(value_type: str | None, text: str) -> bool:
    return value_type in _XSD and value_consistent_with_xsd_type(
        text, DataTypeDefXSD(value_type)
    )


def _same(data_type: str | None, value_type: str | None, one: str, two: str):
    """Whether both literals denote one value; None when that is not decided."""
    if one == two:
        return True
    if value_type is None or not (_valid(value_type, one) and _valid(value_type, two)):
        return False
    if value_type in ("xs:string", "xs:anyURI"):
        return False
    parsed = _parse(value_type, one)
    if parsed is None:
        return None  # dates, durations and binary have several forms per value
    if parsed != _parse(value_type, two):
        return False
    # The codes "01" and "1" of a text concept are two codes, even in an element
    # that reads both as one number.
    return None if data_type in _TEXT else True


def _values(reference: dict | None) -> list[str] | None:
    """Key values, which is what identifies the target of a reference."""
    return None if reference is None else [k["value"] for k in reference["keys"]]


# Entries kept per list. The rest are counted, so a report never looks complete
# when it is not.
LIMIT = 5000
# Levels of nested elements. Fixed, so that the answer does not depend on how
# much of the stack the caller has used.
MAX_DEPTH = 200


@dataclass(frozen=True)
class ConceptFacts:
    """Machine fields of one concept. It never holds a name or a definition."""

    data_type: str | None = None
    unit_id: dict | None = None
    # (value, valueId) pairs; None when the concept has no value list.
    allowed: tuple[tuple[str, dict | None], ...] | None = None
    # Several differing definitions exist for the identifier.
    ambiguous: bool = False


Resolver = Callable[[str], ConceptFacts | None]

# modelType -> keys that hold child elements.
_CHILDREN: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(
        (
            "Property",
            "MultiLanguageProperty",
            "Range",
            "File",
            "Blob",
            "ReferenceElement",
            "RelationshipElement",
            "Capability",
            "BasicEventElement",
        ),
        (),
    ),
    "SubmodelElementCollection": ("value",),
    "SubmodelElementList": ("value",),
    "Entity": ("statements",),
    "AnnotatedRelationshipElement": ("annotations",),
    "Operation": ("inputVariables", "outputVariables", "inoutputVariables"),
}
# typeValueListElement -> the element types it admits besides itself.
_LIST_ADMITS: dict[str, frozenset[str]] = {
    "SubmodelElement": frozenset(_CHILDREN),
    "DataElement": frozenset(
        {
            "Property",
            "MultiLanguageProperty",
            "Range",
            "File",
            "Blob",
            "ReferenceElement",
        }
    ),
    "EventElement": frozenset({"BasicEventElement"}),
    "RelationshipElement": frozenset({"AnnotatedRelationshipElement"}),
}


def _top(value, where: str) -> list:
    if value is None:
        return []
    if isinstance(value, dict):
        return list(value.values())
    if isinstance(value, list):
        return value
    raise ValueError(f"{where} must be a list")


def _list(value, where: str) -> list:
    if value is not None and not isinstance(value, list):
        raise ValueError(f"{where}: expected a list")
    return value or []


_SPECS = "embeddedDataSpecifications"


def _meaning(entry: dict) -> str:
    """What must agree for two definitions of one identifier to be the same."""
    keys = ("datatypeHint", "unitHint", "unitId", "preferredName", "definition")
    allowed = sorted(json.dumps(a, sort_keys=True) for a in entry["allowedValues"])
    return json.dumps([[entry.get(k) for k in keys], allowed], sort_keys=True)


def _embedded(environment: dict) -> tuple[dict[str, ConceptFacts], list[dict]]:
    """Read the embedded ConceptDescriptions; a malformed one raises ValueError."""
    groups: dict[str, list[tuple[dict, set[str]]]] = {}
    for cd in _top(environment.get("conceptDescriptions"), "conceptDescriptions"):
        whole = extract({"conceptDescriptions": [cd]})[0]
        # One entry per IEC content: extract does not merge several into one.
        bare = {k: v for k, v in cd.items() if k != "description"}
        entries = [
            extract({"conceptDescriptions": [bare | {_SPECS: [eds]}]})[0]
            for eds in cd.get(_SPECS) or []
            if eds["dataSpecificationContent"].get("modelType")
            == "DataSpecificationIec61360"
        ] or [whole]
        groups.setdefault(whole["canonicalId"], []).append(
            (entries[0], {_meaning(entry) for entry in entries})
        )
    facts: dict[str, ConceptFacts] = {}
    findings: list[dict] = []
    for cid, group in groups.items():
        entry = group[0][0]
        conflict = any(contents != group[0][1] for _, contents in group)
        several = any(len(contents) > 1 for _, contents in group)
        if len(group) > 1:
            code = "SEM-CONCEPT-CONFLICT" if conflict else "SEM-CONCEPT-DUPLICATE"
            severity = None if conflict else "info"
            findings.append(
                _entry(code, severity=severity, conceptId=cid, actual=len(group))
            )
        if several:
            findings.append(_entry("SEM-CONCEPT-AMBIGUOUS", conceptId=cid))
        allowed = tuple((a["value"], a["valueId"]) for a in entry["allowedValues"])
        facts[cid] = ConceptFacts(
            data_type=entry.get("datatypeHint"),
            unit_id=entry["unitId"],
            allowed=allowed or None,
            ambiguous=conflict or several,
        )
    return facts, findings


def _entry(code: str, **fields) -> dict:
    """Build a finding (SEM-, with a severity) or an unknown (UNK-, without)."""
    out = {"code": code, **{k: v for k, v in fields.items() if v is not None}}
    if code.startswith("SEM-"):
        out.setdefault("severity", "warning")
    return out


class _Walk:
    def __init__(self, resolve: Resolver) -> None:
        self.resolve = resolve
        self.findings: list[dict] = []
        self.unknowns: list[dict] = []
        self.stats = {"elements": 0, "references": 0, "resolved": 0}

    def add(self, code: str, at: tuple[str, str], reference=None, **fields) -> None:
        entry = _entry(
            code,
            submodelId=at[0],
            path=at[1],
            semanticId=copy.deepcopy(reference),
            **copy.deepcopy(fields),
        )
        (self.findings if "severity" in entry else self.unknowns).append(entry)

    def node(self, node, at: tuple[str, str], model_type: str) -> None:
        self.stats["elements"] += 1
        where = at[1] or "submodel"
        for key in ("valueType", "typeValueListElement", "valueTypeListElement"):
            if not isinstance(node.get(key), str | None):
                raise ValueError(f"{where}: malformed {key}")
        if model_type == "Property" and not isinstance(node.get("value"), str | None):
            raise ValueError(f"{where}: malformed value")
        references = [node.get("semanticId")]
        references += _list(node.get("supplementalSemanticIds"), where)
        if model_type == "SubmodelElementList":
            references.append(node.get("semanticIdListElement"))
        if None in references[1 : 1 + len(node.get("supplementalSemanticIds") or [])]:
            raise ValueError(f"{where}: malformed supplementalSemanticIds")
        for reference in references:
            reduced = _ref(reference, where)
            if reduced is None:
                continue
            self.stats["references"] += 1
            if len(reduced["keys"]) != 1:
                # Not one identifier, and joining keys would invent one.
                self.add("UNK-EXTERNAL-REF", at, reference)
                continue
            facts = self.resolve(reduced["keys"][0]["value"])
            if facts is None:
                self.add("UNK-CONCEPT-NOT-FOUND", at, reference)
            elif facts.ambiguous:
                self.add("UNK-CONCEPT-AMBIGUOUS", at, reference)
            else:
                self.stats["resolved"] += 1
                self.concept(node, at, model_type, reference, facts)
        if model_type == "MultiLanguageProperty":
            self.languages(node, at, where)
        elif model_type == "Range":
            self.range_bounds(node, at)
        elif model_type == "SubmodelElementList":
            self.list_entries(node, at, where)

    def concept(
        self, node, at, model_type: str, reference, facts: ConceptFacts
    ) -> None:
        if model_type not in ("Property", "MultiLanguageProperty", "Range"):
            closed = _TYPE_RULES.get(facts.data_type or "", (_NONE, _NONE, False))[2]
            if closed and model_type != "SubmodelElementList":
                # A file or container cannot hold the scalar itself; whether the
                # concept describes its content is not decidable here.
                self.add(
                    "UNK-NO-TYPE-RULE",
                    at,
                    reference,
                    expected=facts.data_type,
                    actual=model_type,
                )
            return
        if model_type == "Property" and facts.allowed is not None:
            self.allowed_value(node, at, reference, facts)
        value_type = node.get("valueType")
        if facts.data_type is None:
            self.add("UNK-NO-DATA-TYPE", at, reference, actual=value_type)
            return
        known = facts.data_type in _TYPE_RULES
        translatable = facts.data_type == "STRING_TRANSLATABLE"
        # Text in several languages is still text: official IDTA templates pair
        # MultiLanguageProperty with STRING concepts, and no meaning is lost.
        fits = (
            facts.data_type in ("STRING", "STRING_TRANSLATABLE")
            if model_type == "MultiLanguageProperty"
            else not translatable
        )
        if model_type == "MultiLanguageProperty" and not known:
            self.add("UNK-NO-TYPE-RULE", at, reference, expected=facts.data_type)
        elif model_type != "Range" and known and not fits:
            self.add(
                "SEM-ELEMENT-KIND",
                at,
                reference,
                expected="MultiLanguageProperty" if translatable else "Property",
                actual=model_type,
            )
        if model_type == "MultiLanguageProperty":
            return
        outcome = type_compatibility(facts.data_type, value_type)
        if outcome is None or outcome == "incompatible":
            code = "SEM-TYPE-INCOMPATIBLE" if outcome else "UNK-NO-TYPE-RULE"
            self.add(code, at, reference, expected=facts.data_type, actual=value_type)

    def allowed_value(self, node, at, reference, facts: ConceptFacts) -> None:
        value, value_id = node.get("value"), node.get("valueId")
        fitting: dict[bool | None, list] = {True: [], None: [], False: []}
        for listed, identifier in facts.allowed or ():
            same = value is None or _same(
                facts.data_type, node.get("valueType"), listed, value
            )
            fitting[same].append(_values(identifier))
        if not fitting[True] and not fitting[None]:
            # The allowed values are dictionary content and are not echoed.
            self.add("SEM-VALUE-NOT-ALLOWED", at, reference, actual=value)
            return
        if not fitting[True]:
            self.add("UNK-NO-VALUE-RULE", at, reference, actual=value)
        given = _values(_ref(value_id, at[1]))
        if given is None or given in fitting[True]:
            return
        # An entry that names no value, or repeats the identifier of the concept
        # as published templates do, does not say which value it means.
        silent = (None, _values(_ref(reference, at[1])))
        code = "SEM-VALUEID-MISMATCH"
        if fitting[None] or any(stated in silent for stated in fitting[True]):
            code = "UNK-NO-VALUE-ID"
        self.add(code, at, reference, actual=value_id)

    def languages(self, node, at, where: str) -> None:
        texts: dict[str, set[str]] = {}
        tags: dict[str, str] = {}  # BCP 47 tags ignore case
        for item in _list(node.get("value"), where):
            language = item.get("language") if isinstance(item, dict) else None
            if not isinstance(language, str) or not isinstance(item.get("text"), str):
                raise ValueError(f"{where}: malformed language entry")
            tags.setdefault(language.lower(), language)
            texts.setdefault(language.lower(), set()).add(item["text"])
        for key, seen in texts.items():
            language = tags[key]
            if not matches_bcp_47(language):
                self.add(
                    "SEM-LANG-TAG-INVALID", at, node.get("semanticId"), actual=language
                )
            if len(seen) > 1:
                self.add(
                    "SEM-LANG-DUP-CONFLICT", at, node.get("semanticId"), actual=language
                )

    def range_bounds(self, node, at) -> None:
        value_type, reference = node.get("valueType"), node.get("semanticId")
        bounds = {k: node[k] for k in ("min", "max") if node.get(k) is not None}
        if value_type not in _XSD:
            if bounds:
                self.add("UNK-NO-RANGE-RULE", at, reference, actual=value_type)
            return
        valid = True
        for key, bound in bounds.items():
            if not isinstance(bound, str) or not _valid(value_type, bound):
                valid = False
                self.add(
                    "SEM-RANGE-TYPE",
                    at,
                    reference,
                    expected=value_type,
                    actual={key: bound},
                )
        if not valid or len(bounds) < 2:
            return
        if value_type in _INTEGER | _REAL:
            low, high = (_parse(value_type, bounds[k]) for k in ("min", "max"))
            if low == low and high == high:  # NaN differs from itself
                if low > high:
                    self.add("SEM-RANGE-ORDER", at, reference, actual=bounds)
                return
        # No order is defined here for this type, or a bound is NaN.
        self.add("UNK-NO-RANGE-RULE", at, reference, actual=value_type)

    def list_entries(self, node, at, where: str) -> None:
        kind, value_type = (
            node.get("typeValueListElement"),
            node.get("valueTypeListElement"),
        )
        declared = _ref(node.get("semanticIdListElement"), where)
        admitted = {kind} | _LIST_ADMITS.get(kind, frozenset())
        if kind is not None and kind not in _CHILDREN and kind not in _LIST_ADMITS:
            self.add("UNK-ELEMENT-TYPE", at, node.get("semanticId"), actual=kind)
            kind = None
        if kind in ("Property", "Range") and value_type is None:
            self.add(
                "SEM-LIST-VALUETYPE-MISSING", at, node.get("semanticId"), actual=kind
            )
        for index, child in enumerate(_list(node.get("value"), where)):
            actual = child.get("modelType") if isinstance(child, dict) else None
            if not isinstance(actual, str):
                continue  # refused by the walk right after
            child_at = (at[0], f"{at[1]}[{index}]")
            reference = child.get("semanticId")
            if actual not in _CHILDREN:
                pass  # reported as unknown by the walk
            elif kind is not None and actual not in admitted:
                self.add(
                    "SEM-LIST-TYPE-MISMATCH",
                    child_at,
                    reference,
                    expected=kind,
                    actual=actual,
                )
            elif value_type is not None and (
                kind in ("Property", "Range") and child.get("valueType") != value_type
            ):
                self.add(
                    "SEM-LIST-VALUETYPE-MISMATCH",
                    child_at,
                    reference,
                    expected=value_type,
                    actual=child.get("valueType"),
                )
            reduced = _ref(reference, where)
            # AASd-107 compares the key values.
            if declared and reduced and _values(reduced) != _values(declared):
                self.add(
                    "SEM-LIST-SEMID-MISMATCH",
                    child_at,
                    reference,
                    expected=node["semanticIdListElement"],
                )

    def children(
        self, node, at, model_type: str
    ) -> Iterator[tuple[dict, tuple[str, str]]]:
        where = at[1] or "submodel"
        index = 0
        for key in _CHILDREN.get(model_type, ("submodelElements",)):
            for child in _list(node.get(key), where):
                if key.endswith("Variables"):
                    child = child.get("value") if isinstance(child, dict) else None
                if not isinstance(child, dict):
                    raise ValueError(f"{where}: malformed element")
                name = child.get("idShort")
                if model_type == "SubmodelElementList" or not isinstance(name, str):
                    # Entries of a list have no idShort; the position names them.
                    name = f"[{index}]"
                elif at[1]:
                    name = f".{name}"
                yield child, (at[0], at[1] + name)
                index += 1

    def walk(self, node, at: tuple[str, str], model_type: str, depth: int = 0) -> None:
        if depth > MAX_DEPTH:
            raise ValueError("environment is nested too deeply")
        self.node(node, at, model_type)
        for child, child_at in self.children(node, at, model_type):
            child_type = child.get("modelType")
            if not isinstance(child_type, str):
                raise ValueError(f"{child_at[1]}: element without modelType")
            if child_type not in _CHILDREN:
                self.add("UNK-ELEMENT-TYPE", child_at, actual=child_type)
                continue
            self.walk(child, child_at, child_type, depth + 1)


def _order(entry: dict) -> tuple[str, str, str, str]:
    return (
        entry.get("submodelId") or "",
        entry.get("path") or "",
        entry["code"],
        json.dumps(entry, sort_keys=True, ensure_ascii=False),
    )


def _report(entries: list[dict]) -> tuple[list[dict], int]:
    """Sorted, without repetitions, cut to LIMIT; and how many were cut."""
    unique = sorted({_order(e): e for e in entries}.items(), key=lambda pair: pair[0])
    return [e for _, e in unique[:LIMIT]], max(0, len(unique) - LIMIT)


def validate(environment: dict, resolve: Resolver | None = None) -> dict:
    """Return the deterministic report for ``environment``; raises ValueError.

    ``resolve`` maps an exact identifier to its facts, or to None. Where it and an
    embedded ConceptDescription both state a field, it decides; what it leaves open
    is answered by the embedded one. References in its facts have the reduced form ``project_data._ref`` gives.
    """
    try:
        return _validate(environment, resolve)
    except RecursionError:
        raise ValueError("environment is nested too deeply") from None


def _validate(environment: dict, resolve: Resolver | None) -> dict:
    if not isinstance(environment, dict):
        raise ValueError("environment must be a dict")
    embedded, findings = _embedded(environment)
    outside = resolve or (lambda identifier: None)

    def merged(identifier: str) -> ConceptFacts | None:
        mine, other = embedded.get(identifier), outside(identifier)
        if other is None or other.ambiguous:
            return other or mine
        if mine is None or mine.ambiguous:
            return other
        return replace(
            other,
            data_type=other.data_type or mine.data_type,
            unit_id=other.unit_id or mine.unit_id,
            allowed=mine.allowed if other.allowed is None else other.allowed,
        )

    walk = _Walk(merged)
    walk.findings = findings
    for cid, mine in embedded.items():
        # ponytail: the AAS puts a unit only on the concept, so the two sides are
        # the embedded concept and the resolver's facts for the same identifier.
        other = outside(cid)
        if other is None or mine.ambiguous or other.ambiguous:
            continue
        types = {mine.data_type, other.data_type}
        if len(types) > 1 and types <= _TYPE_RULES.keys():
            findings.append(
                _entry("SEM-DATA-TYPE-MISMATCH", conceptId=cid, actual=mine.data_type)
            )
        if not (mine.unit_id and other.unit_id):
            continue
        if _values(mine.unit_id) != _values(other.unit_id):
            # The unit the dictionary states is its content and is not echoed.
            findings.append(
                _entry(
                    "SEM-UNIT-MISMATCH",
                    conceptId=cid,
                    actual=copy.deepcopy(mine.unit_id),
                )
            )
    for submodel in _top(environment.get("submodels"), "submodels"):
        if not isinstance(submodel, dict) or not isinstance(submodel.get("id"), str):
            raise ValueError("submodel without id")
        walk.walk(submodel, (submodel["id"], ""), "Submodel")
    findings, cut = _report(walk.findings)
    unknowns, more = _report(walk.unknowns)
    return {
        # No finding here rests on a reviewed, pinned dictionary release.
        "verified": False,
        "findings": findings,
        "unknowns": unknowns,
        "stats": {**walk.stats, "omitted": cut + more},
    }
