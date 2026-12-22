# SPDX-License-Identifier: MPL-2.0
"""Pure semantic validation of an AAS environment against concept facts; no I/O.

Every finding is advisory. What cannot be decided is listed under ``unknowns``
and is never a finding. Identifiers are matched exactly and returned untouched.
"""

from __future__ import annotations

import copy
import ctypes
import functools
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from aas_core3.types import DataTypeDefXSD

from app.services.semantic.project_data import _ref, extract
from app.utils.aas_verification import v30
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
    """Whether the text is a literal of the type. Callers sort out overlong text."""
    return value_type in _XSD and v30.value_consistent_with_xsd_type(
        text, DataTypeDefXSD(value_type)
    )


def _read(value_type: str | None, text: str) -> tuple[bool, Any]:
    """Whether the text is a literal of the type, and the value it denotes."""
    if not _valid(value_type, text):
        return False, None
    return True, _parse(value_type or "", text)


class _Allowed:
    """A value list, indexed once: which of its entries denote a given value."""

    def __init__(self, facts: ConceptFacts, value_type: str | None, read) -> None:
        self.read = read
        self.codes = facts.data_type in _TEXT
        self.value_type = value_type
        # The identifiers of all entries; None stands for an entry without one.
        self.ids: set[tuple | None] = set()
        self.by_text: dict[str, set[tuple | None]] = {}
        self.by_value: dict[Any, set[tuple | None]] = {}
        # Entries that may denote the same value in another form.
        self.forms: set[str] = set()
        for text, reference in facts.allowed or ():
            identifier = _values(reference)
            self.ids.add(identifier)
            self.by_text.setdefault(text, set()).add(identifier)
            if value_type in ("xs:string", "xs:anyURI"):
                continue
            if len(text) > _LITERAL:
                self.forms.add(text)
                continue
            valid, parsed = _read(value_type, text)
            if not valid:
                continue
            if parsed is None:
                self.forms.add(text)
            else:
                self.by_value.setdefault(parsed, set()).add(identifier)

    def find(self, text: str | None) -> tuple[set[tuple | None], bool]:
        """The identifiers of the entries that match, and whether others may."""
        if text is None:
            return self.ids, False
        same = self.by_text.get(text, set())
        if not (self.forms or self.by_value):
            return same, False
        if len(text) > _LITERAL:
            return same, True
        valid, parsed = self.read(self.value_type, text)
        if not valid:
            return same, False
        if parsed is None:
            # Dates, durations and binary have several forms per value.
            return same, len(self.forms) > (text in self.forms)
        # Equal text denotes an equal value, except for NaN.
        equal = self.by_value.get(parsed) or same
        # The codes "01" and "1" of a text concept are two codes, even in an element
        # that reads both as one number.
        # An entry that is too long to be read may denote any value.
        unread = bool(self.forms)
        if self.codes:
            return same, unread or len(equal) > len(same)
        return equal, unread


def _values(reference: dict | None) -> tuple[str, ...] | None:
    """Key values, which is what identifies the target of a reference."""
    return None if reference is None else tuple(k["value"] for k in reference["keys"])


# Entries kept per list. The rest are counted, so a report never looks complete
# when it is not.
LIMIT = 5000
# Characters kept per list, because entries repeat identifiers of any length.
ROOM = 4_000_000
# Published templates have fewer than 300 concepts.
MAX_CONCEPTS = 5000
# Entries of value lists read in one check. A list is read once per value type.
MAX_ENTRIES = 500_000
# The longest identifier and idShort of the AAS, with some reserve. A longer idShort
# is not repeated in a path; the position names the element.
_ID = 4096
_NAME = 256
# A longer value is not read as a number, date or address: the pattern for an address
# needs more than a hundred bytes per character.
_LITERAL = 4096
# Keys of one reference. Submodels nest at most as deep as _KEYS in practice.
_KEYS = 256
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
    # The dictionary withdrew the concept; replaced: it names a successor.
    deprecated: bool = False
    replaced: bool = False
    # A dictionary may list a code where the author writes the text it stands
    # for. Then only the identifier of a value can refute it, never its text.
    refuted_by_id: bool = False
    # Which pinned release answered, and through which approved mapping.
    release: str | None = None
    mapping: str | None = None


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
# Entries attached to an element, and the name their kind has in a finding.
_ATTACHED = {
    "qualifiers": "Qualifier",
    "extensions": "Extension",
    "specificAssetIds": "SpecificAssetId",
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


def _cited(reference, where: str) -> dict | None:
    """The reduced form of a reference of any size a model can need."""
    reduced = _ref(reference, where)
    if reduced is not None:
        if len(reduced["keys"]) > _KEYS:
            raise ValueError(f"{where}: too many keys in a reference")
        if any(len(k["value"]) > _ID for k in reduced["keys"]):
            raise ValueError(f"{where}: oversized reference")
    return reduced


def _embedded(
    environment: dict,
) -> tuple[dict[str, ConceptFacts], list[dict], dict[str, str]]:
    """Read the embedded ConceptDescriptions; a malformed one raises ValueError.

    The last part has the units that are given as text only.
    """
    groups: dict[str, list[tuple[dict, set[str]]]] = {}
    concepts = _top(environment.get("conceptDescriptions"), "conceptDescriptions")
    if len(concepts) > MAX_CONCEPTS:
        raise ValueError("too many concept descriptions")
    for cd in concepts:
        whole = extract({"conceptDescriptions": [cd]})[0]
        # One entry per IEC content: extract does not merge several into one.
        entries = [
            extract({"conceptDescriptions": [{"id": cd["id"], _SPECS: [eds]}]})[0]
            for eds in cd.get(_SPECS) or []
            if eds["dataSpecificationContent"].get("modelType")
            == "DataSpecificationIec61360"
        ] or [whole]
        groups.setdefault(whole["canonicalId"], []).append(
            (entries[0], {_meaning(entry) for entry in entries})
        )
    facts: dict[str, ConceptFacts] = {}
    findings: list[dict] = []
    units: dict[str, str] = {}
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
            unit_id=_cited(entry["unitId"], "unitId"),
            allowed=allowed or None,
            ambiguous=conflict or several,
        )
        if entry["unitId"] is None and entry.get("unitHint"):
            units[cid] = entry["unitHint"]
    return facts, findings, units


def _entry(code: str, **fields) -> dict:
    """Build a finding (SEM-, with a severity) or an unknown (UNK-, without)."""
    out = {"code": code, **{k: v for k, v in fields.items() if v is not None}}
    if code.startswith("SEM-"):
        out.setdefault("severity", "warning")
    return out


class _Entries:
    """Entries without repetitions. What finds no room is only counted."""

    def __init__(self) -> None:
        self.kept: dict[str, dict] = {}
        self.room = ROOM
        self.omitted = 0

    def add(self, entry: dict) -> None:
        if self.room <= 0 or len(self.kept) >= LIMIT:
            self.omitted += 1
            return
        text = json.dumps(entry, sort_keys=True, ensure_ascii=False)
        self.room -= len(text)  # a repetition costs the same time
        if text in self.kept:
            return
        if self.room <= 0:
            self.omitted += 1
        else:
            self.kept[text] = copy.deepcopy(entry)

    def sorted(self) -> list[dict]:
        def order(pair: tuple[str, dict]) -> tuple[str, str, str, str]:
            text, entry = pair
            holder = next((entry[k] for k in _HOLDERS if k in entry), "")
            return holder, entry.get("path") or "", entry["code"], text

        return [entry for _, entry in sorted(self.kept.items(), key=order)]


_HOLDERS = ("submodelId", "shellId")


class _Walk:
    def __init__(
        self,
        own: dict[str, ConceptFacts],
        outside: Resolver,
        exists: Callable[[str], bool],
        pinned: bool,
        findings: _Entries,
    ) -> None:
        self.own = own
        self.outside = outside
        self.exists = exists
        self.pinned = pinned
        self.holder = "submodelId"
        self.basis: dict[str, str | None] = {}
        self.findings = findings
        self.unknowns = _Entries()
        self.known: dict[str, ConceptFacts | None] = {}
        self.lists: dict[tuple[int, str | None], _Allowed] = {}
        self.entries = 0
        # One value may be compared with the lists of many concepts.
        self.read = functools.lru_cache(maxsize=1024)(_read)
        # Mappings that lent facts to a reference of the model.
        self.mapped: set[str] = set()
        self.stats = {"elements": 0, "references": 0, "resolved": 0}
        if pinned:
            self.stats["released"] = 0

    def add(self, code: str, at: tuple[str, str], reference=None, **fields) -> None:
        entry = _entry(
            code,
            **{self.holder: at[0]},
            path=at[1],
            semanticId=reference,
            **fields,
            **self.basis,
        )
        (self.findings if "severity" in entry else self.unknowns).add(entry)

    def resolve(self, identifier: str) -> ConceptFacts | None:
        """The facts of the release, or else those of the project itself."""
        if identifier not in self.known:
            mine, other = self.own.get(identifier), self.outside(identifier)
            facts = other or mine
            if other and mine and not (other.ambiguous or other.release):
                # Without a release behind it, the resolver only fills in.
                facts = other if mine.ambiguous else _completed(other, mine)
            self.known[identifier] = facts
        return self.known[identifier]

    def in_release(self, identifier: tuple[str, ...]) -> bool:
        """Whether a pinned release has this identifier, exactly as it is written."""
        return len(identifier) == 1 and self.exists(identifier[0])

    def listed(self, facts: ConceptFacts, value_type: str | None) -> _Allowed:
        key = id(facts), value_type  # facts live as long as the walk
        if key not in self.lists:
            self.entries += len(facts.allowed or ())
            if self.entries > MAX_ENTRIES:
                raise ValueError("too many allowed values")
            self.lists[key] = _Allowed(facts, value_type, self.read)
        return self.lists[key]

    def node(self, node, at: tuple[str, str], model_type: str, declared=None) -> None:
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
        self.cite(node, at, model_type, references, declared)
        self.attached(node, at)
        if model_type == "MultiLanguageProperty":
            self.languages(node, at, where)
        elif model_type == "Range":
            self.range_bounds(node, at)
        elif model_type == "SubmodelElementList":
            self.list_entries(node, at, where)

    def shell(self, identifier: str, shell: dict, asset: dict) -> None:
        self.holder = "shellId"
        self.attached(shell, (identifier, ""))
        self.attached(asset, (identifier, "assetInformation"))

    def attached(self, node, at: tuple[str, str]) -> None:
        """Qualifiers, extensions and asset identifiers cite concepts as well."""
        for key, model_type in _ATTACHED.items():
            for index, item in enumerate(_list(node.get(key), at[1] or "submodel")):
                item_at = (at[0], f"{at[1]}@{key}[{index}]")
                if not isinstance(item, dict) or not isinstance(
                    item.get("valueType"), str | None
                ):
                    raise ValueError(f"{item_at[1]}: malformed entry")
                if not isinstance(item.get("value"), str | None):
                    raise ValueError(f"{item_at[1]}: malformed value")
                more = _list(item.get("supplementalSemanticIds"), item_at[1])
                if None in more:
                    raise ValueError(f"{item_at[1]}: malformed entry")
                self.cite(item, item_at, model_type, [item.get("semanticId"), *more])

    def cite(self, node, at, model_type: str, references: list, declared=None) -> None:
        """Check an element against each concept it names.

        ``declared`` is the concept its list names for all entries. It holds for an
        entry without a semanticId of its own.
        """
        where = at[1] or "submodel"
        given = _values(_cited(node.get("valueId"), where))
        named = [r for r in references if r is not None]
        if node.get("semanticId") is None and declared is not None:
            facts = self.resolve(declared["keys"][0]["value"])
            # What is open about the concept itself is said once, at the list.
            if facts is not None and not facts.ambiguous:
                self.concept(node, at, model_type, declared, facts, given)
        elif not named and self.pinned and given is not None:
            self.add("UNK-NO-VALUE-ID", at, actual=node["valueId"])
        seen: dict[str, int] = {}  # a repeated reference says nothing new
        for reference in named:
            text = json.dumps(reference, sort_keys=True)
            seen[text] = seen.get(text, 0) + 1
            if seen[text] > 1:
                self.stats["references"] += 1
                continue
            reduced = _cited(reference, where)
            assert reduced is not None
            self.stats["references"] += 1
            if len(reduced["keys"]) != 1:
                # Not one identifier, and joining keys would invent one.
                self.add("UNK-EXTERNAL-REF", at, reference)
                continue
            facts = self.resolve(reduced["keys"][0]["value"])
            if facts is None:
                self.add("UNK-CONCEPT-NOT-FOUND", at, reference)
                continue
            if self.pinned and facts.release is None:
                # Only the project itself defines it, so no dictionary confirms it.
                self.add("UNK-NOT-IN-RELEASE", at, reference)
            if facts.ambiguous:
                self.add("UNK-CONCEPT-AMBIGUOUS", at, reference)
                continue
            self.stats["resolved"] += 1
            if facts.release is not None:
                self.stats["released"] += 1
            self.concept(node, at, model_type, reference, facts, given)

    def concept(
        self, node, at, model_type: str, reference, facts: ConceptFacts, given
    ) -> None:
        if facts.mapping is not None:
            self.mapped.add(facts.mapping)
        self.basis = {"releaseId": facts.release, "mappingId": facts.mapping}
        if facts.deprecated:
            # Which concept replaces it is dictionary content and is not echoed.
            self.add("SEM-DEPRECATED", at, reference, replaced=facts.replaced)
        self.value_fit(node, at, model_type, reference, facts, given)
        self.type_fit(node, at, model_type, reference, facts)
        self.basis = {}
        if facts.release is None:
            return
        mine = self.own.get(reference["keys"][0]["value"])
        if mine is None or mine.ambiguous:
            return
        # What the release leaves open may still contradict the project's own
        # definition. That is no statement of the release, and confirms nothing.
        # A mapping lends the facts of another concept, so it hides nothing either.
        lent = facts.mapping is not None
        if mine.data_type is not None and (facts.data_type is None or lent):
            self.type_fit(node, at, model_type, reference, mine)
        if mine.allowed is not None and (facts.allowed is None or lent):
            if facts.allowed is None:
                self.add("UNK-LIST-NOT-IN-RELEASE", at, reference)
            self.value_fit(node, at, model_type, reference, mine, given)

    def value_fit(
        self, node, at, model_type, reference, facts: ConceptFacts, given
    ) -> None:
        if facts.allowed is None:
            if self.pinned and given is not None:
                # Nothing says which values the concept has, so nothing confirms it.
                self.add("UNK-NO-VALUE-ID", at, reference, actual=node["valueId"])
        elif model_type == "Property" or model_type in _ATTACHED.values():
            self.allowed_value(node, at, model_type, reference, facts, given)
        elif not facts.allowed:
            return
        elif model_type in ("MultiLanguageProperty", "Range"):
            if any(node.get(k) is not None for k in ("value", "valueId", "min", "max")):
                # A list of single values says nothing about these.
                self.add("UNK-NO-VALUE-RULE", at, reference, actual=model_type)
        elif self.pinned and not self.for_entries(node, reference):
            self.add("UNK-NO-VALUE-RULE", at, reference, actual=model_type)

    @staticmethod
    def for_entries(node, reference) -> bool:
        """Whether a list names this concept for its entries, not for itself."""
        named = node.get("semanticIdListElement")
        return (
            node.get("modelType") == "SubmodelElementList"
            and named is not None
            and _values(_cited(reference, "list")) == _values(_cited(named, "list"))
        )

    def type_fit(self, node, at, model_type, reference, facts: ConceptFacts) -> None:
        value_type = node.get("valueType")
        attached = model_type in _ATTACHED.values()
        if not attached and model_type not in (
            "Property",
            "MultiLanguageProperty",
            "Range",
        ):
            closed = _TYPE_RULES.get(facts.data_type or "", (_NONE, _NONE, False))[2]
            if model_type == "SubmodelElementList" and (
                not self.pinned or self.for_entries(node, reference)
            ):
                return
            if closed:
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
        if facts.data_type is None:
            self.add("UNK-NO-DATA-TYPE", at, reference, actual=value_type)
            return
        text = facts.data_type in ("STRING", "STRING_TRANSLATABLE")
        if model_type == "MultiLanguageProperty":
            # Text in several languages is still text: official IDTA templates pair
            # MultiLanguageProperty with STRING concepts, and no meaning is lost.
            if facts.data_type not in _TYPE_RULES:
                self.add("UNK-NO-TYPE-RULE", at, reference, expected=facts.data_type)
            elif not text:
                self.add(
                    "SEM-ELEMENT-KIND",
                    at,
                    reference,
                    expected="Property",
                    actual=model_type,
                )
            return
        if model_type == "Property" and facts.data_type == "STRING_TRANSLATABLE":
            # AASc-3a-004 admits this type for a property, so it is no error. The
            # language of the text is missing, though.
            self.add(
                "SEM-ELEMENT-KIND",
                at,
                reference,
                severity="info",
                expected="MultiLanguageProperty",
                actual=model_type,
            )
        if attached and value_type is None and facts.data_type in _TEXT:
            return  # an entry that declares no type holds text
        outcome = type_compatibility(facts.data_type, value_type)
        if outcome is None or outcome == "incompatible":
            code = "SEM-TYPE-INCOMPATIBLE" if outcome else "UNK-NO-TYPE-RULE"
            self.add(code, at, reference, expected=facts.data_type, actual=value_type)

    def allowed_value(
        self, node, at, model_type, reference, facts: ConceptFacts, given
    ) -> None:
        value, value_type = node.get("value"), node.get("valueType")
        listed = self.listed(facts, value_type)
        matching, others = listed.find(value)
        # An entry that names no value, or repeats the identifier of the concept
        # as published templates do, does not say which value it means.
        silent = (None, _values(_ref(reference, at[1])))
        if not matching and not others:
            if model_type != "Property" and value_type is None:
                # An entry without a declared type: its text may denote a number.
                self.add("UNK-NO-VALUE-RULE", at, reference, actual=value)
            elif facts.refuted_by_id and (
                None in listed.ids
                or given in silent
                or given in listed.ids
                or not self.in_release(given or ())
            ):
                # Another spelling of an identifier is unknown, not wrong.
                self.add("UNK-NO-VALUE-RULE", at, reference, actual=value)
            else:
                # The allowed values are dictionary content and are not echoed.
                self.add("SEM-VALUE-NOT-ALLOWED", at, reference, actual=value)
            return
        if not matching:
            self.add("UNK-NO-VALUE-RULE", at, reference, actual=value)
        if given is None or given in matching:
            return
        code = "SEM-VALUEID-MISMATCH"
        if others or any(stated in matching for stated in silent):
            code = "UNK-NO-VALUE-ID"
        elif facts.refuted_by_id and given not in listed.ids:
            if given in silent or not self.in_release(given):
                code = "UNK-NO-VALUE-ID"
        self.add(code, at, reference, actual=node["valueId"])

    def languages(self, node, at, where: str) -> None:
        texts: dict[str, set[str]] = {}
        tags: dict[str, str] = {}  # BCP 47 tags ignore case
        for item in _list(node.get("value"), where):
            language = item.get("language") if isinstance(item, dict) else None
            if not isinstance(language, str) or not isinstance(item.get("text"), str):
                raise ValueError(f"{where}: malformed language entry")
            if len(language) > _ID:
                raise ValueError(f"{where}: oversized language")
            tags.setdefault(language.lower(), language)
            texts.setdefault(language.lower(), set()).add(item["text"])
        for key, seen in texts.items():
            language = tags[key]
            if not v30.matches_bcp_47(language):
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
            if isinstance(bound, str) and len(bound) > _LITERAL:
                valid = False
                self.add("UNK-NO-RANGE-RULE", at, reference, actual=value_type)
            elif not isinstance(bound, str) or not _valid(value_type, bound):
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
        declared = _values(_cited(node.get("semanticIdListElement"), where))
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
            stated = _values(_cited(reference, where))
            # AASd-107 compares the key values.
            if declared and stated and stated != declared:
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
                if (
                    model_type == "SubmodelElementList"
                    or not isinstance(name, str)
                    or len(name) > _NAME
                ):
                    # Entries of a list have no idShort; the position names them.
                    name = f"[{index}]"
                elif at[1]:
                    name = f".{name}"
                yield child, (at[0], at[1] + name)
                index += 1

    def walk(
        self, node, at: tuple[str, str], model_type: str, depth: int = 0, declared=None
    ) -> None:
        if depth > MAX_DEPTH:
            raise ValueError("environment is nested too deeply")
        self.node(node, at, model_type, declared)
        entries = None  # the concept a list names for its entries, if it is one
        if model_type == "SubmodelElementList":
            entries = node.get("semanticIdListElement")
            if entries is not None and len(entries["keys"]) != 1:
                entries = None
        for child, child_at in self.children(node, at, model_type):
            child_type = child.get("modelType")
            if not isinstance(child_type, str):
                raise ValueError(f"{child_at[1]}: element without modelType")
            if child_type not in _CHILDREN:
                self.add("UNK-ELEMENT-TYPE", child_at, actual=child_type)
                continue
            self.walk(child, child_at, child_type, depth + 1, entries)


def _completed(facts: ConceptFacts, mine: ConceptFacts) -> ConceptFacts:
    listed = facts if facts.allowed is not None else mine
    return replace(
        facts,
        data_type=facts.data_type or mine.data_type,
        unit_id=facts.unit_id or mine.unit_id,
        allowed=listed.allowed,
        refuted_by_id=listed.refuted_by_id,
    )


def _identified(items: list, what: str) -> Iterator[tuple[str, dict]]:
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise ValueError(f"{what} without id")
        if len(item["id"]) > _ID:
            raise ValueError(f"{what} with an oversized id")
        yield item["id"], item


def validate(
    environment: dict,
    resolve: Resolver | None = None,
    releases: tuple[dict, ...] | None = None,
    exists: Callable[[str], bool] = lambda identifier: False,
) -> dict:
    """Return the deterministic report for ``environment``; raises ValueError.

    ``resolve`` maps an exact identifier to its facts, or to None. Where it and an
    embedded ConceptDescription both state a field, it decides; what it leaves open
    is answered by the embedded one. References in its facts have the reduced form
    ``project_data._ref`` gives.

    ``releases`` are the pins of the releases behind ``resolve``. With them the
    report also says what no release answered, and it is ``verified`` only when
    a pinned release answered every reference and nothing was left open. ``exists``
    says whether one of them has an identifier at all: only such an identifier of a
    unit or value can contradict them.
    """
    try:
        return _validate(environment, resolve, releases, exists)
    except RecursionError:
        raise ValueError("environment is nested too deeply") from None


def _compare(walk: _Walk, cid: str, mine: ConceptFacts, other, text) -> None:
    """The project's own definition of a concept beside the resolver's.

    ponytail: the AAS puts a unit only on the concept, so units are compared here.
    """
    if other is None:
        return

    def add(code: str, **fields) -> None:
        entry = _entry(code, conceptId=cid, **fields, releaseId=other.release)
        if "severity" in entry:
            walk.findings.add(entry)
        elif walk.pinned:
            walk.unknowns.add(entry)

    if mine.ambiguous or other.ambiguous:
        add("UNK-CONCEPT-AMBIGUOUS")
        return
    types = {mine.data_type, other.data_type}
    # Text with and without languages is text in both. What an element makes of a
    # mapped concept is checked at the element.
    text_only = types <= {"STRING", "STRING_TRANSLATABLE"}
    if len(types) > 1 and None not in types and not text_only and not other.mapping:
        known = types <= _TYPE_RULES.keys()
        code = "SEM-DATA-TYPE-MISMATCH" if known else "UNK-NO-TYPE-RULE"
        add(code, actual=mine.data_type)
    if mine.unit_id is None:
        if text is not None:
            # The text of a unit identifies none.
            add("UNK-UNIT-NOT-IN-RELEASE", actual=text)
        return
    unit = _values(mine.unit_id) or ()
    if other.unit_id is not None and unit == _values(other.unit_id):
        return
    # The unit the dictionary states is its content and is not echoed. Another spelling
    # of its identifier is unknown, not wrong, and so is the unit of a mapped concept.
    known = other.release is None or walk.in_release(unit)
    if other.unit_id is not None and known and not other.mapping:
        add("SEM-UNIT-MISMATCH", actual=mine.unit_id)
    else:
        add("UNK-UNIT-NOT-IN-RELEASE", actual=mine.unit_id)


def _validate(
    environment: dict,
    resolve: Resolver | None,
    releases: tuple[dict, ...] | None,
    exists: Callable[[str], bool],
) -> dict:
    if not isinstance(environment, dict):
        raise ValueError("environment must be a dict")
    embedded, conflicts, units = _embedded(environment)
    outside = resolve or (lambda identifier: None)
    findings = _Entries()
    walk = _Walk(embedded, outside, exists, releases is not None, findings)
    for finding in conflicts:
        findings.add(finding)
    for cid, mine in embedded.items():
        _compare(walk, cid, mine, outside(cid), units.get(cid))
    submodels = _top(environment.get("submodels"), "submodels")
    for identifier, submodel in _identified(submodels, "submodel"):
        walk.walk(submodel, (identifier, ""), "Submodel")
    shells = _top(environment.get("assetAdministrationShells"), "shells")
    for identifier, shell in _identified(shells, "shell"):
        asset = shell.get("assetInformation", {})
        if not isinstance(asset, dict):
            raise ValueError("malformed assetInformation")
        walk.shell(identifier, shell, asset)
    concepts = _top(environment.get("conceptDescriptions"), "conceptDescriptions")
    walk.holder = "conceptId"
    for identifier, concept in _identified(concepts, "concept"):
        walk.attached(concept, (identifier, ""))
    unknowns = walk.unknowns.sorted()
    omitted = findings.omitted + walk.unknowns.omitted
    report: dict[str, Any] = {
        "verified": False,
        "findings": findings.sorted(),
        "unknowns": unknowns,
        "stats": {**walk.stats, "omitted": omitted},
    }
    if releases is not None:
        report["mapped"] = sorted(walk.mapped)
        report["releases"] = copy.deepcopy(list(releases))
        # A reference that no release answered is itself among the unknowns.
        report["verified"] = walk.stats["released"] > 0 and not unknowns and not omitted
    return report
