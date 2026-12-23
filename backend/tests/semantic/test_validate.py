# SPDX-License-Identifier: MPL-2.0
import copy
import datetime
import json
import time
import random
from collections import Counter
from pathlib import Path

import pytest
from aas_core3 import types as aas_types

from app.services.semantic import validate as validate_module
from app.services.semantic.validate import ConceptFacts, type_compatibility, validate
from app.services.studio.product_checks import read_product

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "p402"
SM = "urn:example:fictional:sm"
CID = "urn:example:fictional:cd:width"
HINTS = [t.value for t in aas_types.DataTypeIEC61360]
XSD = [t.value for t in aas_types.DataTypeDefXSD]
ABSTRACT = {"SubmodelElement", "DataElement", "EventElement"}
# Unknowns about a reference; the others are about a resolved concept.
REFERENCE_UNKNOWNS = {
    "UNK-CONCEPT-NOT-FOUND",
    "UNK-CONCEPT-AMBIGUOUS",
    "UNK-EXTERNAL-REF",
}


def ref(value, kind="ExternalReference", key="GlobalReference"):
    return {"type": kind, "keys": [{"type": key, "value": value}]}


def cd(cid=CID, **iec):
    content = {"modelType": "DataSpecificationIec61360", **iec}
    return {
        "id": cid,
        "modelType": "ConceptDescription",
        "embeddedDataSpecifications": [{"dataSpecificationContent": content}],
    }


def el(model_type, id_short=None, sid=CID, **extra):
    out = {"modelType": model_type, **extra}
    if id_short is not None:
        out["idShort"] = id_short
    if sid is not None:
        out.setdefault("semanticId", ref(sid))
    return out


def prop(id_short="p", value_type="xs:string", **extra):
    return el("Property", id_short, valueType=value_type, **extra)


def env(elements, cds=()):
    return {
        "submodels": [
            {"id": SM, "modelType": "Submodel", "submodelElements": elements}
        ],
        "conceptDescriptions": list(cds),
    }


def codes(items):
    return [i["code"] for i in items]


def both(report):
    return codes(report["findings"]), codes(report["unknowns"])


# --- data-type table ---------------------------------------------------------


def test_type_table_gives_one_of_four_outcomes_for_every_pair():
    cells = {(h, x): type_compatibility(h, x) for h in HINTS for x in XSD}
    assert set(cells.values()) == {"exact", "compatible", "incompatible", None}
    no_rule = {h for h in HINTS if all(cells[h, x] is None for x in XSD)}
    assert no_rule == {"RATIONAL", "RATIONAL_MEASURE", "FILE", "BLOB", "HTML"}
    for hint in set(HINTS) - no_rule:
        assert any(cells[hint, x] == "exact" for x in XSD), hint
    # A string-like dictionary type admits every lexical form: never refuted.
    for hint in ("STRING", "STRING_TRANSLATABLE", "IRI", "IRDI"):
        assert "incompatible" not in {cells[hint, x] for x in XSD}


@pytest.mark.parametrize(
    "hint,value_type,outcome",
    [
        ("STRING", "xs:string", "exact"),
        ("STRING", "xs:anyURI", "compatible"),
        ("STRING", "xs:int", None),
        ("STRING_TRANSLATABLE", "xs:string", "exact"),
        ("INTEGER_COUNT", "xs:integer", "exact"),
        ("INTEGER_MEASURE", "xs:int", "compatible"),
        ("INTEGER_MEASURE", "xs:long", "compatible"),
        ("INTEGER_MEASURE", "xs:unsignedByte", "compatible"),
        ("INTEGER_CURRENCY", "xs:decimal", "incompatible"),
        ("INTEGER_COUNT", "xs:double", "incompatible"),
        ("INTEGER_COUNT", "xs:string", "incompatible"),
        ("REAL_MEASURE", "xs:double", "exact"),
        ("REAL_MEASURE", "xs:decimal", "exact"),
        ("REAL_COUNT", "xs:float", "exact"),
        ("REAL_COUNT", "xs:long", "compatible"),
        ("REAL_CURRENCY", "xs:string", "incompatible"),
        ("REAL_MEASURE", "xs:boolean", "incompatible"),
        ("BOOLEAN", "xs:boolean", "exact"),
        ("BOOLEAN", "xs:string", "incompatible"),
        ("DATE", "xs:date", "exact"),
        ("DATE", "xs:dateTime", "incompatible"),
        ("TIME", "xs:time", "exact"),
        ("TIMESTAMP", "xs:dateTime", "exact"),
        ("TIMESTAMP", "xs:date", "incompatible"),
        ("IRI", "xs:anyURI", "exact"),
        ("IRI", "xs:string", None),
        ("IRDI", "xs:string", "exact"),
        ("RATIONAL", "xs:string", None),
        ("FILE", "xs:anyURI", None),
        # No rule for a spelling that is not in the enumeration.
        ("string", "xs:string", None),
        ("REAL", "xs:double", None),
        ("STRING", "xs:foo", None),
        ("STRING", None, None),
        (None, "xs:string", None),
    ],
)
def test_type_table_cells(hint, value_type, outcome):
    assert type_compatibility(hint, value_type) == outcome


# --- walker -------------------------------------------------------------------


def _every_type():
    def leaf(name):
        return prop(name, sid=f"urn:example:fictional:cd:{name}")

    def node(model_type, name, **extra):
        return el(model_type, name, sid=f"urn:example:fictional:cd:{name}", **extra)

    return [
        leaf("p"),
        node("MultiLanguageProperty", "m"),
        node("Range", "r", valueType="xs:int"),
        node("File", "f"),
        node("Blob", "b"),
        node("ReferenceElement", "re"),
        node("RelationshipElement", "rel"),
        node("Capability", "cap"),
        node("BasicEventElement", "ev"),
        node("SubmodelElementCollection", "c", value=[leaf("inner")]),
        node(
            "SubmodelElementList",
            "l",
            typeValueListElement="Property",
            valueTypeListElement="xs:string",
            value=[prop(None, sid=None), prop(None, sid=None)],
        ),
        node("Entity", "e", statements=[leaf("s")]),
        node("AnnotatedRelationshipElement", "a", annotations=[leaf("n")]),
        node(
            "Operation",
            "o",
            inputVariables=[{"value": leaf("i")}],
            outputVariables=[{"value": leaf("out")}],
            inoutputVariables=[{"value": leaf("io")}],
        ),
    ]


def test_walker_reaches_every_container_and_child():
    report = validate(env(_every_type()))
    assert report["findings"] == []
    assert set(codes(report["unknowns"])) == {"UNK-CONCEPT-NOT-FOUND"}
    cited = {
        (u["path"], u["semanticId"]["keys"][0]["value"]) for u in report["unknowns"]
    }
    paths = ["p", "m", "r", "f", "b", "re", "rel", "cap", "ev", "c", "c.inner", "l"]
    paths += ["e", "e.s", "a", "a.n", "o", "o.i", "o.out", "o.io"]
    leafs = {p: p.rsplit(".", 1)[-1] for p in paths}
    assert cited == {(p, f"urn:example:fictional:cd:{n}") for p, n in leafs.items()}
    # The submodel, 20 cited elements and the two uncited list entries.
    assert report["stats"] == {
        "elements": 23,
        "references": 20,
        "resolved": 0,
        "omitted": 0,
    }


def test_walker_knows_every_concrete_element_type():
    for model_type in aas_types.AASSubmodelElements:
        if model_type.value in ABSTRACT:
            continue
        report = validate(env([el(model_type.value, "x")]))
        assert both(report) == ([], ["UNK-CONCEPT-NOT-FOUND"]), model_type
    report = validate(env([el("Hologram", "x")]))
    assert both(report) == ([], ["UNK-ELEMENT-TYPE"])
    assert report["unknowns"][0]["actual"] == "Hologram"


def test_path_names_the_element_for_an_editor():
    inner = prop("width", "xs:string")
    lst = el(
        "SubmodelElementList",
        "sizes",
        sid=None,
        typeValueListElement="SubmodelElementCollection",
        value=[el("SubmodelElementCollection", None, sid=None, value=[inner])],
    )
    report = validate(env([lst], [cd(dataType="REAL_MEASURE")]))
    (finding,) = report["findings"]
    assert finding["submodelId"] == SM and finding["path"] == "sizes[0].width"


# --- checks backed by embedded concepts ---------------------------------------


def test_translatable_concept_as_plain_property_and_the_reverse():
    report = validate(env([prop()], [cd(dataType="STRING_TRANSLATABLE")]))
    assert report["findings"] == [
        {
            "code": "SEM-ELEMENT-KIND",
            # AASc-3a-004 admits this type for a property.
            "severity": "info",
            "submodelId": SM,
            "path": "p",
            "semanticId": ref(CID),
            "expected": "MultiLanguageProperty",
            "actual": "Property",
        }
    ]
    assert report["unknowns"] == []
    for data_type in ("REAL_MEASURE", "BOOLEAN", "DATE"):
        mlp = env([el("MultiLanguageProperty", "m")], [cd(dataType=data_type)])
        (finding,) = validate(mlp)["findings"]
        assert (finding["code"], finding["severity"]) == ("SEM-ELEMENT-KIND", "warning")
        assert (finding["expected"], finding["actual"]) == (
            "Property",
            "MultiLanguageProperty",
        )
    plain = env([el("MultiLanguageProperty", "m")], [cd(dataType="STRING")])
    assert both(validate(plain)) == ([], [])
    ok = env(
        [el("MultiLanguageProperty", "m"), prop("p", sid=CID + "2")],
        [cd(dataType="STRING_TRANSLATABLE"), cd(CID + "2", dataType="STRING")],
    )
    assert both(validate(ok)) == ([], [])


@pytest.mark.parametrize("data_type", ["RATIONAL", "FILE", "string_translatable"])
def test_kind_is_not_judged_from_a_data_type_without_a_rule(data_type):
    concept = [cd(dataType=data_type)]
    report = validate(env([el("MultiLanguageProperty", "m")], concept))
    assert both(report) == ([], ["UNK-NO-TYPE-RULE"])
    assert report["unknowns"][0]["expected"] == data_type
    assert both(validate(env([prop()], concept))) == ([], ["UNK-NO-TYPE-RULE"])


def test_only_property_kinds_are_compared_with_the_concept_data_type():
    for model_type in ("File", "SubmodelElementList", "SubmodelElementCollection"):
        assert both(validate(env([el(model_type, "x")], [cd(dataType="STRING")]))) == (
            [],
            [],
        )


@pytest.mark.parametrize(
    "data_type,value_type,expected",
    [
        ("REAL_MEASURE", "xs:string", (["SEM-TYPE-INCOMPATIBLE"], [])),
        ("INTEGER_MEASURE", "xs:int", ([], [])),
        ("STRING", "xs:anyURI", ([], [])),
        ("RATIONAL", "xs:string", ([], ["UNK-NO-TYPE-RULE"])),
        ("STRING", "xs:int", ([], ["UNK-NO-TYPE-RULE"])),
        ("STRING", None, ([], ["UNK-NO-TYPE-RULE"])),
        (None, "xs:string", ([], ["UNK-NO-DATA-TYPE"])),
    ],
)
def test_data_type_check(data_type, value_type, expected):
    iec = {} if data_type is None else {"dataType": data_type}
    report = validate(env([prop("p", value_type)], [cd(**iec)]))
    assert both(report) == expected
    for item in report["findings"] + report["unknowns"]:
        assert item.get("expected") == data_type
        assert item.get("actual") == value_type
        assert item["semanticId"] == ref(CID)


def test_range_type_and_order():
    def rng(value_type, low, high):
        return el("Range", "r", valueType=value_type, min=low, max=high)

    concept = [cd(dataType="REAL_MEASURE", unit="mm")]
    assert both(validate(env([rng("xs:double", "1.5", "2")], concept))) == ([], [])
    assert both(validate(env([rng("xs:double", None, "2")], concept))) == ([], [])
    report = validate(env([rng("xs:double", "3", "2.5")], concept))
    assert both(report) == (["SEM-RANGE-ORDER"], [])
    assert report["findings"][0]["actual"] == {"min": "3", "max": "2.5"}
    report = validate(env([rng("xs:int", "abc", "2")], [cd(dataType="INTEGER_COUNT")]))
    assert both(report) == (["SEM-RANGE-TYPE"], [])
    assert report["findings"][0]["expected"] == "xs:int"
    assert report["findings"][0]["actual"] == {"min": "abc"}
    # The concept is real-valued but the range is declared as text.
    report = validate(env([rng("xs:string", "a", "b")], concept))
    assert both(report) == (["SEM-TYPE-INCOMPATIBLE"], ["UNK-NO-RANGE-RULE"])
    # Bounds are compared exactly, not as binary floats.
    close = rng("xs:decimal", "0.10000000000000001", "0.1")
    assert both(validate(env([close], concept))) == (["SEM-RANGE-ORDER"], [])
    dates = rng("xs:date", "2026-01-02", "2026-01-01")
    assert both(validate(env([dates], [cd(dataType="DATE")]))) == (
        [],
        ["UNK-NO-RANGE-RULE"],
    )
    nan = rng("xs:double", "NaN", "1")
    assert both(validate(env([nan], concept))) == ([], ["UNK-NO-RANGE-RULE"])


def _value_list():
    return {
        "valueReferencePairs": [
            {"value": "canary-allowed-a", "valueId": ref("urn:example:fictional:v:a")},
            {"value": "canary-allowed-b", "valueId": ref("urn:example:fictional:v:b")},
        ]
    }


def test_allowed_values():
    concept = [cd(dataType="STRING", valueList=_value_list())]
    ok = prop(value="canary-allowed-a", valueId=ref("urn:example:fictional:v:a"))
    assert both(validate(env([ok], concept))) == ([], [])
    assert both(validate(env([prop()], concept))) == ([], [])
    report = validate(env([prop(value="other")], concept))
    assert both(report) == (["SEM-VALUE-NOT-ALLOWED"], [])
    assert report["findings"][0]["actual"] == "other"
    assert "expected" not in report["findings"][0]
    crossed = prop(value="canary-allowed-a", valueId=ref("urn:example:fictional:v:b"))
    report = validate(env([crossed], concept))
    assert both(report) == (["SEM-VALUEID-MISMATCH"], [])
    assert report["findings"][0]["actual"] == ref("urn:example:fictional:v:b")
    stray = prop(valueId=ref("urn:example:fictional:v:z"))
    assert both(validate(env([stray], concept))) == (["SEM-VALUEID-MISMATCH"], [])


def test_language_tags_and_conflicting_duplicates():
    def mlp(*pairs):
        value = [{"language": lang, "text": text} for lang, text in pairs]
        return el("MultiLanguageProperty", "m", value=value)

    concept = [cd(dataType="STRING_TRANSLATABLE")]
    fine = mlp(("en", "Width"), ("de-DE", "Breite"), ("en", "Width"))
    assert both(validate(env([fine], concept))) == ([], [])
    report = validate(env([mlp(("en_US", "Width"), ("english", "x y"))], concept))
    assert both(report) == (["SEM-LANG-TAG-INVALID"], [])
    assert report["findings"][0]["actual"] == "en_US"
    report = validate(env([mlp(("en", "Width"), ("en", "Breadth"))], concept))
    assert both(report) == (["SEM-LANG-DUP-CONFLICT"], [])
    assert report["findings"][0]["actual"] == "en"


def _list(children, **declared):
    return el("SubmodelElementList", "l", sid=None, value=children, **declared)


def test_list_entries_are_checked_against_the_declared_constraints():
    concept = [cd(dataType="STRING")]
    same = [prop(None), prop(None)]
    declared = {
        "typeValueListElement": "Property",
        "valueTypeListElement": "xs:string",
        "semanticIdListElement": ref(CID),
    }
    report = validate(env([_list(same, **declared)], concept))
    assert both(report) == ([], [])
    assert report["stats"]["references"] == report["stats"]["resolved"] == 3

    mixed = [prop(None), el("File", None), prop(None, "xs:int", sid=CID + "2")]
    report = validate(env([_list(mixed, **declared)], concept))
    found = {(f["code"], f["path"]): f for f in report["findings"]}
    assert set(found) == {
        ("SEM-LIST-TYPE-MISMATCH", "l[1]"),
        ("SEM-LIST-VALUETYPE-MISMATCH", "l[2]"),
        ("SEM-LIST-SEMID-MISMATCH", "l[2]"),
    }
    assert found["SEM-LIST-TYPE-MISMATCH", "l[1]"]["actual"] == "File"
    assert found["SEM-LIST-VALUETYPE-MISMATCH", "l[2]"]["expected"] == "xs:string"
    semid = found["SEM-LIST-SEMID-MISMATCH", "l[2]"]
    assert semid["semanticId"] == ref(CID + "2") and semid["expected"] == ref(CID)


def test_list_type_admits_the_subtypes_of_an_abstract_type():
    annotated = el("AnnotatedRelationshipElement", None, sid=None)
    for declared in ("SubmodelElement", "RelationshipElement"):
        lst = _list([annotated], typeValueListElement=declared)
        assert both(validate(env([lst]))) == ([], [])
    lst = _list([prop(None, sid=None), annotated], typeValueListElement="DataElement")
    assert both(validate(env([lst]))) == (["SEM-LIST-TYPE-MISMATCH"], [])


def test_unit_is_compared_only_where_both_sides_state_one():
    mm, inch = (
        ref("urn:example:fictional:unit:mm"),
        ref("urn:example:fictional:unit:in"),
    )
    project = env([prop("p", "xs:double")], [cd(dataType="REAL_MEASURE", unitId=mm)])

    def resolver(unit_id):
        facts = ConceptFacts(data_type="REAL_MEASURE", unit_id=unit_id)
        return lambda identifier: facts if identifier == CID else None

    assert both(validate(project)) == ([], [])
    assert both(validate(project, resolver(mm))) == ([], [])
    assert both(validate(project, resolver(None))) == ([], [])
    report = validate(project, resolver(inch))
    assert report["findings"] == [
        {
            "code": "SEM-UNIT-MISMATCH",
            "severity": "warning",
            "conceptId": CID,
            "actual": mm,
        }
    ]
    silent = env([prop("p", "xs:double")], [cd(dataType="REAL_MEASURE", unit="mm")])
    assert both(validate(silent, resolver(inch))) == ([], [])


def test_conflicting_duplicate_and_ambiguous_definitions():
    cited = [prop()]
    report = validate(env(cited, [cd(dataType="STRING"), cd(dataType="BOOLEAN")]))
    assert both(report) == (["SEM-CONCEPT-CONFLICT"], ["UNK-CONCEPT-AMBIGUOUS"])
    assert report["findings"][0] == {
        "code": "SEM-CONCEPT-CONFLICT",
        "severity": "warning",
        "conceptId": CID,
        "actual": 2,
    }
    report = validate(env(cited, [cd(dataType="STRING"), cd(dataType="STRING")]))
    assert both(report) == (["SEM-CONCEPT-DUPLICATE"], [])
    assert report["findings"][0]["severity"] == "info"
    two = cd(dataType="STRING")
    two["embeddedDataSpecifications"] += cd(dataType="IRI")[
        "embeddedDataSpecifications"
    ]
    report = validate(env(cited, [two]))
    assert both(report) == (["SEM-CONCEPT-AMBIGUOUS"], ["UNK-CONCEPT-AMBIGUOUS"])


# --- identifiers and references -------------------------------------------------


@pytest.mark.parametrize(
    "defined,cited",
    [
        ("0112/2///61360_4#AAA001#001", "0112//2///61360_4#AAA001#001"),
        ("0112//2///61360_4#AAA001#001", "0112/2///61360_4#AAA001#001"),
        ("0173-1#02-ZZZ999#001", "https://example.invalid/0173-1-02-ZZZ999-001"),
        ("0173-1#02-ZZZ999#001", "0173-1#02-ZZZ999#002"),
        (CID, CID + " "),
        (CID, CID.upper()),
        (CID, "Fictional width"),
    ],
)
def test_identifiers_are_matched_exactly_and_never_rewritten(defined, cited):
    name = [{"language": "en", "text": "Fictional width"}]
    concept = cd(defined, dataType="BOOLEAN", preferredName=name)
    report = validate(env([prop(sid=cited)], [concept]))
    assert both(report) == ([], ["UNK-CONCEPT-NOT-FOUND"])
    assert report["unknowns"][0]["semanticId"] == ref(cited)


def test_reference_kinds():
    concept = [cd(dataType="BOOLEAN")]
    model = prop(semanticId=ref(CID, "ModelReference", "ConceptDescription"))
    report = validate(env([model], concept))
    assert both(report) == (["SEM-TYPE-INCOMPATIBLE"], [])
    assert report["findings"][0]["semanticId"]["type"] == "ModelReference"
    chain = ref(CID)
    chain["keys"].append({"type": "FragmentReference", "value": "part"})
    report = validate(env([prop(semanticId=chain)], concept))
    assert both(report) == ([], ["UNK-EXTERNAL-REF"])
    assert report["unknowns"][0]["semanticId"] == chain


def test_supplemental_semantic_ids_are_resolved_and_checked():
    other = "urn:example:fictional:cd:other"
    element = prop(supplementalSemanticIds=[ref(other), ref("urn:example:absent")])
    concepts = [cd(dataType="STRING"), cd(other, dataType="BOOLEAN")]
    report = validate(env([element], concepts))
    assert both(report) == (["SEM-TYPE-INCOMPATIBLE"], ["UNK-CONCEPT-NOT-FOUND"])
    assert report["findings"][0]["semanticId"] == ref(other)
    assert report["unknowns"][0]["semanticId"] == ref("urn:example:absent")
    assert report["stats"] == {
        "elements": 2,
        "references": 3,
        "resolved": 2,
        "omitted": 0,
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"submodels": "x"},
        {"submodels": [{"modelType": "Submodel"}]},
        {"submodels": [{"id": SM, "submodelElements": {"a": 1}}]},
        env(["not an element"]),
        env([{"idShort": "no type"}]),
        env([prop(semanticId="urn:example:bare")]),
        env([prop(semanticId={"type": "ExternalReference"})]),
        env([prop(semanticId={"keys": [{"type": "GlobalReference"}]})]),
        env([prop(supplementalSemanticIds="x")]),
        env([el("MultiLanguageProperty", "m", value="text")]),
        env([el("MultiLanguageProperty", "m", value=[{"language": "en"}])]),
        env([el("Operation", "o", inputVariables=[prop()])]),
        env([prop()], [{"modelType": "ConceptDescription"}]),
        env([prop()], [cd(valueList={"valueReferencePairs": "x"})]),
    ],
)
def test_malformed_input_is_refused(bad):
    with pytest.raises(ValueError):
        validate(bad)
    with pytest.raises(ValueError):
        validate([])


def _spots(node, path=()):
    for key, value in node.items() if isinstance(node, dict) else enumerate(node):
        yield (*path, key)
        if isinstance(value, dict | list):
            yield from _spots(value, (*path, key))


def test_damaged_input_gives_a_report_or_a_refusal_and_nothing_else():
    junk = [None, 5, "x", [], {}, ["x"], {"a": 1}, [None], {"keys": [5]}, {"value": {}}]
    lst = _list([prop(None), prop(None)], typeValueListElement="Property")
    lst.update(valueTypeListElement="xs:string", semanticIdListElement=ref(CID))
    rng = el("Range", "r", valueType="xs:int", min="1", max="2")
    coded = prop(
        "v", value="canary-allowed-a", valueId=ref("urn:example:fictional:v:a")
    )
    concept = cd(
        dataType="STRING", unitId=ref("urn:example:u"), valueList=_value_list()
    )
    whole = env([*_every_type(), lst, rng, coded], [concept])
    spots = list(_spots(whole))
    dice = random.Random(7)
    for _ in range(3000):
        damaged = copy.deepcopy(whole)
        *path, last = dice.choice(spots)
        target = damaged
        for key in path:
            target = target[key]
        target[last] = copy.deepcopy(dice.choice(junk))
        try:
            json.dumps(validate(damaged))
        except ValueError:
            pass


def test_report_carries_no_dictionary_text():
    text = [{"language": "en", "text": "canary-name"}]
    iec = {
        "dataType": "STRING_TRANSLATABLE",
        "preferredName": text,
        "shortName": text,
        "definition": [{"language": "en", "text": "canary-definition"}],
        "unit": "canary-unit",
        "valueList": _value_list(),
    }
    concept = {**cd(**iec), "idShort": "canary-idshort", "displayName": text}
    elements = [prop(value="other"), el("MultiLanguageProperty", "m", sid=CID + "x")]
    report = validate(env(elements, [concept, concept, cd(CID + "y", **iec)]))
    assert set(codes(report["findings"])) >= {
        "SEM-ELEMENT-KIND",
        "SEM-VALUE-NOT-ALLOWED",
        "SEM-CONCEPT-DUPLICATE",
    }
    assert "canary" not in json.dumps(report)
    assert report["verified"] is False


def test_report_is_deterministic_and_leaves_the_input_alone():
    one = env(_every_type() + [prop("q", "xs:int")], [cd(dataType="BOOLEAN"), cd()])
    one["submodels"].append({"id": SM + "2", "submodelElements": [prop("z")]})
    before = copy.deepcopy(one)
    report = validate(one)
    assert one == before
    flipped = copy.deepcopy(one)
    flipped["submodels"].reverse()
    flipped["conceptDescriptions"].reverse()
    assert validate(flipped) == report == validate(one)
    report["findings"][0]["actual"] = "changed"
    report["unknowns"][0]["semanticId"]["keys"][0]["value"] = "changed"
    assert one == before
    keyed = {
        "submodels": {s["id"]: s for s in one["submodels"]},
        "conceptDescriptions": dict(enumerate(one["conceptDescriptions"])),
    }
    assert validate(keyed) == validate(one)


# --- the P-402 product -----------------------------------------------------------

ECL = "0173-1#02-AAO677#004"
IEC = "0112//2///61360_7#CBA031#001"


@pytest.fixture(scope="module")
def p402():
    def load(name):
        return read_product((FIX / name).read_bytes(), "aasx", "3.1").environment

    return load("five-json.aasx"), load("five-xml.aasx")


def _cited(report, identifier):
    return [
        i
        for i in report["findings"] + report["unknowns"]
        if any(
            k["value"] == identifier
            for k in (i.get("semanticId") or {"keys": []})["keys"]
        )
    ]


def test_p402_json_and_xml_give_the_same_report(p402):
    as_json, as_xml = (validate(e) for e in p402)
    assert as_json == as_xml
    assert json.dumps(as_json, sort_keys=True) == json.dumps(as_xml, sort_keys=True)


def test_attached_entries_cite_concepts_too():
    concept = [cd(dataType="INTEGER_COUNT")]
    good = {"type": "t", "valueType": "xs:int", "semanticId": ref(CID)}
    wrong = {**good, "valueType": "xs:string"}
    item = {"name": "n", "value": "v", "semanticId": ref(CID)}
    missing = {**item, "supplementalSemanticIds": [ref("urn:x")]}
    model = env(
        [
            prop("p", "xs:int", qualifiers=[good, wrong]),
            prop("q", "xs:int", extensions=[wrong]),
            el("Entity", "e", None, specificAssetIds=[missing], statements=[]),
        ],
        concept,
    )
    model["assetAdministrationShells"] = [
        {
            "id": "urn:shell",
            "extensions": [missing],
            "assetInformation": {"specificAssetIds": [item, missing]},
        }
    ]
    report = validate(model)
    assert [
        (f["code"], f.get("submodelId") or f["shellId"], f["path"])
        for f in report["findings"] + report["unknowns"]
    ] == [
        ("SEM-TYPE-INCOMPATIBLE", SM, "p@qualifiers[1]"),
        ("SEM-TYPE-INCOMPATIBLE", SM, "q@extensions[0]"),
        # A text without a declared type may or may not denote a count.
        ("UNK-CONCEPT-NOT-FOUND", SM, "e@specificAssetIds[0]"),
        ("UNK-NO-TYPE-RULE", SM, "e@specificAssetIds[0]"),
        ("UNK-CONCEPT-NOT-FOUND", "urn:shell", "@extensions[0]"),
        ("UNK-NO-TYPE-RULE", "urn:shell", "@extensions[0]"),
        ("UNK-NO-TYPE-RULE", "urn:shell", "assetInformation@specificAssetIds[0]"),
        ("UNK-CONCEPT-NOT-FOUND", "urn:shell", "assetInformation@specificAssetIds[1]"),
        ("UNK-NO-TYPE-RULE", "urn:shell", "assetInformation@specificAssetIds[1]"),
    ]
    for broken in (
        {"qualifiers": {}},
        {"extensions": [1]},
        {"qualifiers": [{**good, "supplementalSemanticIds": [None]}]},
        {"qualifiers": [{**good, "value": 5}]},
    ):
        with pytest.raises(ValueError):
            validate(env([prop(**broken)]))
    for shell in ({}, {"id": "s", "assetInformation": []}, 5):
        with pytest.raises(ValueError):
            validate({"assetAdministrationShells": [shell]})


LISTED = {"valueReferencePairs": [{"value": "a", "valueId": ref("urn:a")}]}


def test_closed_lists_are_checked_wherever_a_value_is_stated():
    concept = [cd(dataType="STRING", valueList=LISTED)]
    typed = {"type": "t", "valueType": "xs:string", "semanticId": ref(CID)}
    good, bad = {**typed, "value": "a"}, {**typed, "value": "b"}
    model = env([prop("p", value="a", qualifiers=[good, bad])], concept)
    assert both(validate(model)) == (["SEM-VALUE-NOT-ALLOWED"], [])
    bare = {"name": "n", "value": "b", "semanticId": ref(CID)}
    model = env([prop("p", value="a", extensions=[bare])], concept)
    assert both(validate(model)) == ([], ["UNK-NO-VALUE-RULE"])
    text = [{"language": "en", "text": "b"}]
    model = env([el("MultiLanguageProperty", "m", value=text)], concept)
    assert both(validate(model)) == ([], ["UNK-NO-VALUE-RULE"])


RED, BLUE, GREEN = "urn:red", "urn:blue", "urn:green"


@pytest.mark.parametrize(
    "listed,value,given,expected",
    [
        # The text matches no entry: only a known, unlisted identifier refutes it.
        ([("red", RED)], "x", [GREEN], "SEM-VALUE-NOT-ALLOWED"),
        ([("red", RED)], "x", ["urn:unknown"], "UNK-NO-VALUE-RULE"),
        ([("red", RED)], "x", None, "UNK-NO-VALUE-RULE"),
        ([("red", RED)], "x", [CID], "UNK-NO-VALUE-RULE"),
        ([("red", RED)], "x", [RED], "UNK-NO-VALUE-RULE"),
        ([("red", RED), ("blue", None)], "x", [GREEN], "UNK-NO-VALUE-RULE"),
        # The text matches, but the identifier is another one.
        ([("red", RED), ("blue", BLUE)], "red", [BLUE], "SEM-VALUEID-MISMATCH"),
        ([("red", RED)], "red", [GREEN], "SEM-VALUEID-MISMATCH"),
        ([("red", RED)], "red", ["urn:unknown"], "UNK-NO-VALUE-ID"),
        ([("red", RED)], "red", [CID], "UNK-NO-VALUE-ID"),
        ([("red", RED)], "red", [GREEN, "more"], "UNK-NO-VALUE-ID"),
        ([("red", None)], "red", [GREEN], "UNK-NO-VALUE-ID"),
        ([("red", CID)], "red", [GREEN], "UNK-NO-VALUE-ID"),
        ([("red", RED)], "red", [RED], None),
    ],
)
def test_what_an_identifier_says_about_a_dictionary_value(
    listed, value, given, expected
):
    allowed = tuple((text, i and ref(i)) for text, i in listed)
    facts = ConceptFacts("STRING", allowed=allowed, refuted_by_id=True, release="r")
    element = prop(value=value)
    if given is not None:
        element["valueId"] = ref(given[0])
        element["valueId"]["keys"] += [
            {"type": "FragmentReference", "value": more} for more in given[1:]
        ]
    report = validate(
        env([element]),
        lambda identifier: facts if identifier == CID else None,
        (),
        exists=lambda identifier: identifier in (CID, RED, BLUE, GREEN),
    )
    found = codes(report["findings"]) + codes(report["unknowns"])
    assert found == ([expected] if expected else [])


def test_a_code_that_may_be_another_entry_leaves_its_identifier_open():
    pairs = [{"value": "01", "valueId": ref(RED)}, {"value": "1", "valueId": ref(BLUE)}]
    own = cd(dataType="STRING", valueList={"valueReferencePairs": pairs})
    element = prop(value_type="xs:int", value="1", valueId=ref(RED))
    findings, unknowns = both(validate(env([element], [own])))
    assert findings == [] and "UNK-NO-VALUE-ID" in unknowns


def test_extensions_of_a_concept_are_checked_too():
    wrong = {"name": "n", "valueType": "xs:string", "semanticId": ref(CID)}
    concept = {**cd(dataType="INTEGER_COUNT"), "extensions": [wrong]}
    (finding,) = validate(env([], [concept]))["findings"]
    assert finding["code"] == "SEM-TYPE-INCOMPATIBLE"
    assert (finding["conceptId"], finding["path"]) == (CID, "@extensions[0]")


@pytest.mark.parametrize(
    "value_type,data_type,listed,value,expected",
    [
        ("xs:double", "REAL_MEASURE", "1.0", "1", ([], [])),
        ("xs:int", "INTEGER_COUNT", "01", "1", ([], [])),
        ("xs:int", "INTEGER_COUNT", "2", "1", (["SEM-VALUE-NOT-ALLOWED"], [])),
        # Two codes that one number type reads as the same number.
        (
            "xs:int",
            "STRING",
            "01",
            "1",
            ([], ["UNK-NO-TYPE-RULE", "UNK-NO-VALUE-RULE"]),
        ),
        ("xs:string", "STRING", "01", "1", (["SEM-VALUE-NOT-ALLOWED"], [])),
        ("xs:dateTime", "TIMESTAMP", "2026-01-01T00:00:00Z", None, ([], [])),
        (
            "xs:dateTime",
            "TIMESTAMP",
            "2026-01-01T00:00:00Z",
            "2026-01-01T01:00:00+01:00",
            ([], ["UNK-NO-VALUE-RULE"]),
        ),
    ],
)
def test_one_value_in_several_forms(value_type, data_type, listed, value, expected):
    pairs = {"valueReferencePairs": [{"value": listed, "valueId": ref("urn:v")}]}
    more = {} if value is None else {"value": value}
    model = env(
        [prop("p", value_type, **more)], [cd(dataType=data_type, valueList=pairs)]
    )
    assert both(validate(model)) == expected


def test_a_report_stays_small_and_says_what_it_leaves_out(monkeypatch):
    monkeypatch.setattr(validate_module, "ROOM", 20_000)
    wide = "x" * 200
    model = env(
        [prop(f"{wide}{i}", "xs:string") for i in range(500)],
        [cd(dataType="INTEGER_COUNT")],
    )
    report = validate(model)
    size = len(json.dumps(report["findings"], ensure_ascii=False))
    assert 0 < size < 25_000
    assert len(report["findings"]) + report["stats"]["omitted"] == 500
    # An idShort of any length is not repeated: the position names the element.
    (finding,) = validate(
        env([prop("y" * 5000, "xs:string")], [cd(dataType="INTEGER_COUNT")])
    )["findings"]
    assert len(finding["path"]) < 50
    for part in ("submodels", "conceptDescriptions"):
        with pytest.raises(ValueError, match="oversized"):
            validate({part: [{"id": "x" * 5000}]})


def test_a_report_with_omissions_is_not_verified(monkeypatch):
    model = env([prop(f"p{i}", "xs:string") for i in range(3)])
    facts = ConceptFacts(data_type="INTEGER_COUNT", release="r")
    assert validate(model, lambda _: facts, ())["verified"]
    monkeypatch.setattr(validate_module, "LIMIT", 2)
    report = validate(model, lambda _: facts, ())
    assert len(report["findings"]) == 2 and report["stats"]["omitted"] == 1
    assert report["unknowns"] == [] and not report["verified"]


def test_work_grows_with_the_model_and_not_with_its_square(monkeypatch):
    # Reading a value is what the former version did once per entry and element.
    read = []
    real = validate_module._parse

    def counting(*args):
        read.append(args)
        return real(*args)

    monkeypatch.setattr(validate_module, "_parse", counting)
    pairs = {"valueReferencePairs": [{"value": str(i)} for i in range(400)]}
    elements = [prop(f"p{i}", "xs:int", value="-1") for i in range(400)]
    validate(env(elements, [cd(dataType="INTEGER_COUNT", valueList=pairs)]))
    assert 0 < len(read) < 3000
    # One list read as three types counts three times.
    monkeypatch.setattr(validate_module, "MAX_ENTRIES", 1000)
    mixed = [prop(t[3:], t, value="1") for t in ("xs:int", "xs:long", "xs:double")]
    listed = cd(dataType="INTEGER_COUNT", valueList=pairs)
    validate(env(mixed[:2], [listed]))
    with pytest.raises(ValueError, match="too many"):
        validate(env(mixed, [listed]))
    monkeypatch.setattr(validate_module, "MAX_CONCEPTS", 2)
    with pytest.raises(ValueError, match="too many"):
        validate(env([], [cd(f"urn:{i}") for i in range(3)]))


def test_p402_report(p402):
    report = validate(p402[0])
    assert report["verified"] is False
    # IDTA 02003 2.0.4 and 02004 2.0.3 ship two MultiLanguageProperties next to a
    # concept that states STRING. That is official content, so nothing fires.
    assert report["findings"] == []
    assert Counter(codes(report["unknowns"])) == {
        "UNK-CONCEPT-NOT-FOUND": 38 + 20,
        "UNK-NO-DATA-TYPE": 11,
    }
    # The 20 are the concepts of qualifiers, none of which the file defines.
    attached = [u for u in report["unknowns"] if "@qualifiers[" in u["path"]]
    assert codes(attached) == ["UNK-CONCEPT-NOT-FOUND"] * 20
    stats = report["stats"]
    assert stats == {
        "elements": 82,
        "references": 123 + 20,
        "resolved": 85,
        "omitted": 0,
    }
    unresolved = [u for u in report["unknowns"] if u["code"] in REFERENCE_UNKNOWNS]
    assert stats["references"] - stats["resolved"] == len(unresolved)
    keys = [
        (i["code"], i.get("submodelId"), i.get("path"), json.dumps(i.get("semanticId")))
        for i in report["findings"] + report["unknowns"]
    ]
    assert len(keys) == len(set(keys))


def test_p402_every_element_has_its_own_path(p402, monkeypatch):
    seen = []
    node = validate_module._Walk.node

    def record(self, element, at, *rest):
        seen.append(at)
        node(self, element, at, *rest)

    monkeypatch.setattr(validate_module._Walk, "node", record)
    assert validate(p402[0])["stats"]["elements"] == 82
    assert len(seen) == len(set(seen)) == 82


def test_p402_witnesses_stay_as_modelled(p402):
    for environment in p402:
        before = json.dumps(environment, sort_keys=True, default=str)
        report = validate(environment)
        assert json.dumps(environment, sort_keys=True, default=str) == before
        # Property xs:string on STRING and MultiLanguageProperty on
        # STRING_TRANSLATABLE: nothing to report for either witness.
        assert _cited(report, ECL) == [] and _cited(report, IEC) == []
        # The IRI spelling of the same ECLASS concept is not folded into it.
        iri = _cited(report, "https://api.eclass-cdp.com/0173-1-02-AAO677-004")
        assert codes(iri) == ["UNK-CONCEPT-NOT-FOUND"]
        # xs:anyURI on a STRING concept is compatible.
        for tail in ("CBA055", "CBA056", "CBA057", "CBA032"):
            assert _cited(report, f"0112//2///61360_7#{tail}#001") == []


def listing(children, **more):
    fields = {"typeValueListElement": "Property", "valueTypeListElement": "xs:string"}
    return el("SubmodelElementList", "l", sid=None, value=children, **fields, **more)


def test_an_entry_of_a_list_has_the_concept_the_list_names():
    concept = cd(
        "urn:c",
        dataType="STRING",
        valueList={"valueReferencePairs": [{"value": "red"}]},
    )
    child = {"modelType": "Property", "valueType": "xs:string", "value": "purple"}
    named = listing([child], semanticIdListElement=ref("urn:c"))
    report = validate(env([named], [concept]))
    assert [(f["code"], f["path"]) for f in report["findings"]] == [
        ("SEM-VALUE-NOT-ALLOWED", "l[0]")
    ]
    # A concept of its own is the one that counts.
    other = listing(
        [child | {"semanticId": ref("urn:d")}], semanticIdListElement=ref("urn:c")
    )
    report = validate(env([other], [concept, cd("urn:d", dataType="STRING")]))
    assert codes(report["findings"]) == ["SEM-LIST-SEMID-MISMATCH"]
    # What is unknown about the concept is said once, not for every entry.
    unknown = listing([child] * 3, semanticIdListElement=ref("urn:none"))
    report = validate(env([unknown]))
    assert codes(report["unknowns"]) == ["UNK-CONCEPT-NOT-FOUND"]
    # Several keys do not name one concept.
    keys = ref("urn:c")["keys"] * 2
    several = listing([child], semanticIdListElement={**ref("urn:c"), "keys": keys})
    report = validate(env([several], [concept]))
    assert not report["findings"]


@pytest.mark.parametrize("name", ["valueId", "semanticId", "semanticIdListElement"])
@pytest.mark.parametrize(
    "keys", [[{"value": "z"}] * 257, [{"value": "z" * 4097}]], ids=["many", "long"]
)
def test_a_reference_of_impossible_size_is_refused(name, keys):
    huge = {"type": "ExternalReference", "keys": keys}
    element = listing([]) | {name: huge}
    with pytest.raises(ValueError, match="too many keys|oversized reference"):
        validate(env([element]))


def test_a_very_long_literal_is_left_open():
    """The pattern of an address needs more than a hundred bytes per character."""
    long = "a" * 4097
    report = validate(
        env([el("Range", "r", sid=None, valueType="xs:anyURI", min=long)])
    )
    assert not report["findings"]
    assert codes(report["unknowns"]) == ["UNK-NO-RANGE-RULE"]
    listed = {"valueReferencePairs": [{"value": "1"}, {"value": "1" * 4098}]}
    concept = cd("urn:c", dataType="REAL_COUNT", valueList=listed)
    for value, found, unknown in (
        ("1" * 4097, [], ["UNK-NO-VALUE-RULE"]),
        ("1" * 4098, [], []),
        ("1.0", [], []),
        ("2", [], ["UNK-NO-VALUE-RULE"]),
    ):
        report = validate(
            env([prop("p", "xs:decimal", sid="urn:c", value=value)], [concept])
        )
        assert codes(report["findings"]) == found, value[:9]
        assert codes(report["unknowns"]) == unknown, value[:9]


def test_a_very_long_value_is_not_called_wrong():
    concept = cd(
        dataType="REAL_COUNT", valueList={"valueReferencePairs": [{"value": "1"}]}
    )
    report = validate(env([prop("p", "xs:decimal", value="1" * 4097)], [concept]))
    assert both(report) == ([], ["UNK-NO-VALUE-RULE"])


def test_a_listed_date_with_the_wrong_identifier_is_a_contradiction():
    day = "2026-01-01T00:00:00Z"
    pairs = [
        {"value": day, "valueId": ref("urn:a")},
        {"value": "2026-01-02T00:00:00Z", "valueId": ref("urn:b")},
    ]
    more = {"value": day, "valueId": ref("urn:b")}
    for listed, expected in (
        (pairs[:1], ["SEM-VALUEID-MISMATCH"]),
        (pairs, []),  # the other entry may denote the same time
    ):
        concept = cd(dataType="TIMESTAMP", valueList={"valueReferencePairs": listed})
        report = validate(env([prop("p", "xs:dateTime", **more)], [concept]))
        assert codes(report["findings"]) == expected


def test_a_repeated_reference_is_checked_once(monkeypatch):
    calls = []
    real = validate_module._Walk.concept
    monkeypatch.setattr(
        validate_module._Walk,
        "concept",
        lambda self, *rest: calls.append(1) or real(self, *rest),
    )
    element = prop("p", sid="urn:c", supplementalSemanticIds=[ref("urn:c")] * 500)
    report = validate(env([element], [cd("urn:c", dataType="STRING")]))
    assert len(calls) == 1 and report["stats"]["references"] == 501


@pytest.mark.parametrize("case", ["dates", "ids", "keys", "value"])
def test_the_work_grows_with_the_input_and_no_faster(case):
    """Each of these took from 38 to 80 seconds for a body below the limit."""

    def body(n):
        value, more, pairs = "a", {}, [{"value": "a"}]
        if case == "dates":
            first = datetime.date(1000, 1, 1)
            days = [first + datetime.timedelta(i) for i in range(n)]
            value, pairs = "2024-01-01", [{"value": str(d)} for d in days]
        elif case == "ids":
            pairs = [{"value": "a", "valueId": ref(f"urn:{i}")} for i in range(n)]
            more["valueId"] = ref("urn:z")
        else:
            value = "a" if case == "keys" else "x" * n * 50
            ids = [ref("urn:c")] * (n * 2)
            more = {"supplementalSemanticIds": ids, "valueId": ref("urn:z")}
        concept = cd("urn:c", valueList={"valueReferencePairs": pairs})
        kind = "xs:date" if case == "dates" else "xs:string"
        count = n if case in ("dates", "ids") else 1
        items = [prop("p", kind, sid="urn:c", value=value, **more)] * count
        return env(items, [concept])

    def seconds(n):
        given = body(n)
        start = time.process_time()
        validate(given)
        return time.process_time() - start

    seconds(200)
    # Eight times the input: 64 times the work if it were quadratic.
    small, large = min(seconds(1500) for _ in range(3)), seconds(12000)
    assert large < 25 * max(small, 0.01)


def test_repeated_findings_use_up_the_room():
    """190 collections deep, one path has 48,000 characters. This took 25 s."""
    items = [{"modelType": "X", "idShort": "p"}] * 60_000
    for _ in range(190):
        items = [el("SubmodelElementCollection", "n" * 256, sid=None, value=items)]
    start = time.process_time()
    report = validate(env(items))
    assert len(report["unknowns"]) == 1 and report["stats"]["omitted"] > 50_000
    assert time.process_time() - start < 5


def test_an_impossible_language_tag_is_refused():
    texts = [{"language": "x" + "-a" * 4096, "text": "t"}]
    with pytest.raises(ValueError, match="oversized language"):
        validate(env([el("MultiLanguageProperty", "m", value=texts)]))
