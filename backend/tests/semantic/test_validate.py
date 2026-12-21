# SPDX-License-Identifier: MPL-2.0
import copy
import json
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
            "severity": "warning",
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


def test_p402_report(p402):
    report = validate(p402[0])
    assert report["verified"] is False
    # IDTA 02003 2.0.4 and 02004 2.0.3 ship two MultiLanguageProperties next to a
    # concept that states STRING. That is official content, so nothing fires.
    assert report["findings"] == []
    assert Counter(codes(report["unknowns"])) == {
        "UNK-CONCEPT-NOT-FOUND": 38,
        "UNK-NO-DATA-TYPE": 11,
    }
    stats = report["stats"]
    assert stats == {"elements": 82, "references": 123, "resolved": 85, "omitted": 0}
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

    def record(self, element, at, model_type):
        seen.append(at)
        node(self, element, at, model_type)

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
