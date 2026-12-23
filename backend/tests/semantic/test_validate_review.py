# SPDX-License-Identifier: MPL-2.0
"""Cases found by the independent review of the semantic validator."""

import gzip
import json
from pathlib import Path

import pytest

from app.services.semantic.apply import preview_application
from app.schemas.semantic import SemanticEntry
from app.services.semantic.project_data import extract
from app.services.semantic.validate import (
    MAX_DEPTH,
    ConceptFacts,
    type_compatibility,
    validate,
)

from tests.semantic.test_validate import CID, both, cd, codes, el, env, prop, ref

BACKEND = Path(__file__).resolve().parents[2]
RESOURCES = BACKEND / "app/services/studio/resources"
TEMPLATES = sorted([*RESOURCES.glob("0*.json.gz"), *RESOURCES.glob("guides/*.gz")])


# Published files whose own concepts and elements disagree, such as a concept that
# states REAL_MEASURE on a Property typed xs:string. Grouped by cause on 2026-12-22.
INCONSISTENT = {
    "02010@1.0.3": 1,
    "02032@1.0.1": 1,
    "02064@1.0.1": 4,
    "02068@1.0.3": 2,
    "02076@1.0.3": 10,
    "02078-1@1.0": 12,
    "02078-2@1.0": 5,
    "02078-3@1.0": 3,
    "02079@1.0.1": 17,
}


def rng(value_type, low, high):
    return el("Range", "r", valueType=value_type, min=low, max=high)


@pytest.mark.parametrize("low", ["1e-99999999999999999999", "0e99999999999999999999"])
def test_extreme_exponents_are_ordinary_doubles(low):
    concept = [cd(dataType="REAL_MEASURE")]
    assert both(validate(env([rng("xs:double", low, "2")], concept))) == ([], [])


@pytest.mark.parametrize(
    "value_type,low,high,expected",
    [
        ("xs:double", "0.10000000000000001", "0.1", ([], [])),
        ("xs:float", "16777217", "16777216", ([], [])),
        ("xs:float", "3e38", "INF", ([], [])),
        ("xs:double", "2", "2", ([], [])),
        ("xs:double", "1", "NaN", ([], ["UNK-NO-RANGE-RULE"])),
        ("xs:double", "INF", "-INF", (["SEM-RANGE-ORDER"], [])),
        ("xs:double", 1, "2", (["SEM-RANGE-TYPE"], [])),
    ],
)
def test_bounds_are_compared_as_their_own_type(value_type, low, high, expected):
    concept = [cd(dataType="REAL_MEASURE")]
    assert both(validate(env([rng(value_type, low, high)], concept))) == expected


def test_published_template_with_a_padded_identifier_is_validated():
    name = "artificial-intelligence-dataset-template.json"
    text = (BACKEND / "tests/fixtures/json" / name).read_text("utf-8")
    environment = json.loads(text)
    padded = "0112/2///61987#ABN590#002 "
    assert padded in {e["canonicalId"] for e in extract(environment)}
    report = validate(environment)
    assert report["findings"] == []
    missing = [u for u in report["unknowns"] if u["code"] == "UNK-CONCEPT-NOT-FOUND"]
    assert padded not in json.dumps(missing)


@pytest.mark.parametrize("bad", ["", "  ", None, 5])
def test_refused_identifier_is_named(bad):
    with pytest.raises(ValueError, match="without valid id") as caught:
        extract({"conceptDescriptions": [{"id": bad}]})
    assert repr(bad) in str(caught.value)


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.name[:-8])
def test_official_templates_give_only_known_findings(path):
    environment = json.loads(gzip.decompress(path.read_bytes()))
    if "root" in environment:  # a guide holds one element tree
        root = grown(environment["root"])
        environment["submodels"] = [{"id": "urn:example:guide", **root}]
    report = validate(environment)
    assert report["stats"]["elements"] > 1
    assert len(report["findings"]) == INCONSISTENT.get(path.name[:-8], 0)
    assert set(codes(report["findings"])) <= {
        "SEM-ELEMENT-KIND",
        "SEM-TYPE-INCOMPATIBLE",
    }


def grown(node):
    """The element of a bundled guide with its children in place."""
    element = dict(node["element"])
    if node.get("children"):
        kind = element["modelType"]
        key = {"Submodel": "submodelElements", "Entity": "statements"}.get(
            kind, "value"
        )
        element[key] = [grown(child) for child in node["children"]]
    return element


def test_official_templates_are_present():
    assert len(TEMPLATES) == 76


def listed(value, value_id=None, data_type="STRING"):
    pair = {"value": value} | ({"valueId": value_id} if value_id else {})
    typed = {"dataType": data_type} if data_type else {}
    return [cd(**typed, valueList={"valueReferencePairs": [pair]})]


@pytest.mark.parametrize(
    "data_type,value_type,allowed,value,ok",
    [
        ("INTEGER_COUNT", "xs:int", "1", "+1", True),
        ("INTEGER_COUNT", "xs:int", "1", "01", True),
        ("INTEGER_COUNT", "xs:int", "1", "2", False),
        ("REAL_MEASURE", "xs:decimal", "1.50", "1.5", True),
        ("REAL_MEASURE", "xs:double", "1.5", "15e-1", True),
        ("REAL_MEASURE", "xs:double", "NaN", "NaN", True),
        ("BOOLEAN", "xs:boolean", "true", "1", True),
        ("BOOLEAN", "xs:boolean", "true", "0", False),
        ("STRING", "xs:string", "1", "01", False),
        ("STRING", "xs:foo", "1", "01", False),
    ],
)
def test_allowed_values_are_compared_as_values(
    data_type, value_type, allowed, value, ok
):
    concept = listed(allowed, data_type=data_type)
    found = codes(
        validate(env([prop("p", value_type, value=value)], concept))["findings"]
    )
    assert found == ([] if ok else ["SEM-VALUE-NOT-ALLOWED"])


def test_value_list_is_checked_without_a_data_type():
    concept = [cd(valueList={"valueReferencePairs": [{"value": "a"}]})]
    report = validate(env([prop(value="b")], concept))
    assert both(report) == (["SEM-VALUE-NOT-ALLOWED"], ["UNK-NO-DATA-TYPE"])


@pytest.mark.parametrize(
    "stated,given,expected",
    [
        (None, ref("urn:v:1"), ([], ["UNK-NO-VALUE-ID"])),
        # A value identified by the concept itself identifies no value.
        (ref(CID), ref("urn:v:1"), ([], ["UNK-NO-VALUE-ID"])),
        (ref("urn:v:1"), ref("urn:v:2"), (["SEM-VALUEID-MISMATCH"], [])),
        (
            ref("urn:v:1"),
            ref("urn:v:1", "ModelReference", "ConceptDescription"),
            ([], []),
        ),
    ],
)
def test_value_id_is_a_mismatch_only_when_the_concept_states_one(
    stated, given, expected
):
    element = prop(value="a", valueId=given)
    assert both(validate(env([element], listed("a", stated)))) == expected


def test_deep_nesting_is_refused():
    node = el("SubmodelElementCollection", "c", value=[])
    for _ in range(5000):
        node = el("SubmodelElementCollection", "c", value=[node])
    with pytest.raises(ValueError, match="nested too deeply"):
        validate(env([node]))


def test_unit_check_through_a_resolver():
    mm = ref("urn:u:mm")
    project = env([prop("p", "xs:double")], [cd(dataType="REAL_MEASURE", unitId=mm)])

    def report(unit, **facts):
        found = ConceptFacts(data_type="REAL_MEASURE", unit_id=unit, **facts)
        return validate(project, lambda i: found if i == CID else None)

    assert codes(report(ref("urn:u:in"), ambiguous=True)["findings"]) == []
    same = ref("urn:u:mm", "ModelReference", "ConceptDescription")
    assert report(same)["findings"] == []
    assert report({**mm, "referredSemanticId": None})["findings"] == []
    found = report(ref("urn:u:in"))
    assert codes(found["findings"]) == ["SEM-UNIT-MISMATCH"]
    # A dictionary's own content is not copied into the report.
    assert "urn:u:in" not in json.dumps(found)


def test_embedded_concepts_still_resolve_beside_a_dictionary():
    project = env([prop("p", "xs:int")], [cd(dataType="BOOLEAN")])
    assert both(validate(project, lambda identifier: None)) == (
        ["SEM-TYPE-INCOMPATIBLE"],
        [],
    )


def test_list_problems_are_reported_once_and_where_they_are():
    def lst(**extra):
        return el("SubmodelElementList", "l", sid=None, **extra)

    kids = [prop(None, sid=None), prop(None, sid=None)]
    report = validate(env([lst(typeValueListElement="Hologram", value=kids)]))
    assert both(report) == ([], ["UNK-ELEMENT-TYPE"])
    odd = [{"modelType": "Hologram"}]
    report = validate(env([lst(typeValueListElement="Capability", value=odd)]))
    assert both(report) == ([], ["UNK-ELEMENT-TYPE"])
    report = validate(env([lst(typeValueListElement="Property", value=kids)]))
    assert both(report) == (["SEM-LIST-VALUETYPE-MISSING"], [])
    assert report["findings"][0]["path"] == "l"


@pytest.mark.parametrize(
    "bad", [prop(supplementalSemanticIds=[None]), prop(value=5), prop(value=["a"])]
)
def test_malformed_references_and_values_are_refused(bad):
    with pytest.raises(ValueError):
        validate(env([bad]))


def test_repeated_reference_is_reported_once():
    element = prop("p", supplementalSemanticIds=[ref(CID), ref(CID)])
    report = validate(env([element], [cd(dataType="BOOLEAN")]))
    assert codes(report["findings"]) == ["SEM-TYPE-INCOMPATIBLE"]


def test_equal_dictionary_content_is_not_a_conflict():
    one, two = cd(dataType="BOOLEAN"), cd(dataType="BOOLEAN")
    two["description"] = [{"language": "en", "text": "another note"}]
    report = validate(env([prop("p", "xs:boolean")], [one, two]))
    assert both(report) == (["SEM-CONCEPT-DUPLICATE"], [])
    one["embeddedDataSpecifications"] *= 2
    assert both(validate(env([prop("p", "xs:int")], [one]))) == (
        ["SEM-TYPE-INCOMPATIBLE"],
        [],
    )
    text = [{"language": "en", "text": "another meaning"}]
    other = cd(dataType="BOOLEAN", definition=text)
    report = validate(env([prop("p", "xs:boolean")], [cd(dataType="BOOLEAN"), other]))
    assert both(report) == (["SEM-CONCEPT-CONFLICT"], ["UNK-CONCEPT-AMBIGUOUS"])


def test_scalar_concept_on_a_container_is_undecided():
    report = validate(env([el("File", "f")], [cd(dataType="BOOLEAN")]))
    assert both(report) == ([], ["UNK-NO-TYPE-RULE"])
    assert report["unknowns"][0]["actual"] == "File"


def test_report_size_is_bounded_and_says_so():
    many = [prop(f"p{i}", "xs:int") for i in range(5200)]
    report = validate(env(many, [cd(dataType="BOOLEAN")]))
    assert len(report["findings"]) == 5000
    assert report["stats"]["omitted"] == 200


def test_language_tags_ignore_case():
    value = [{"language": "en", "text": "a"}, {"language": "EN", "text": "b"}]
    element = el("MultiLanguageProperty", "m", sid=None, value=value)
    report = validate(env([element]))
    assert codes(report["findings"]) == ["SEM-LANG-DUP-CONFLICT"]


def test_text_is_not_known_to_be_an_iri():
    assert type_compatibility("IRI", "xs:string") is None


def preview(hint, element_type, value_type=None):
    entry = SemanticEntry(
        provider="demo", kind="property", canonicalId=CID, datatypeHint=hint
    )
    return preview_application(entry, element_type, value_type, False)[3:]


@pytest.mark.parametrize("kind", ["File", "Entity", "SubmodelElementCollection"])
@pytest.mark.parametrize("hint", ["BOOLEAN", "REAL_MEASURE", "INTEGER", "DATE"])
def test_preview_warns_when_an_element_cannot_hold_a_scalar(hint, kind):
    assert preview(hint, kind)[0] == ["Dictionary datatype suggests Property"]
    assert preview("STRING", kind)[0] == []


def test_preview_notes_that_an_integer_cannot_hold_every_real():
    warnings, notes = preview("REAL_MEASURE", "Property", "xs:int")
    assert warnings == [] and len(notes) == 1 and "xs:int" in notes[0]
    assert preview("REAL_MEASURE", "Property", "xs:decimal") == ([], [])


def verdict(value_type, allowed, value, data_type=None):
    element = prop("p", value_type, value=value)
    found = both(validate(env([element], listed(allowed, data_type=data_type))))
    return found[0], [code for code in found[1] if code != "UNK-NO-DATA-TYPE"]


@pytest.mark.parametrize(
    "value_type,allowed,value",
    [
        ("xs:dateTime", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00Z"),
        ("xs:time", "10:00:00", "10:00:00.000"),
        ("xs:hexBinary", "0A", "0a"),
        ("xs:duration", "PT24H", "P1D"),
    ],
)
def test_values_of_types_without_a_rule_are_undecided(value_type, allowed, value):
    assert verdict(value_type, allowed, value) == ([], ["UNK-NO-VALUE-RULE"])
    assert verdict(value_type, allowed, allowed) == ([], [])


def test_an_invalid_literal_is_only_compared_as_text():
    assert verdict("xs:int", "x", "1") == (["SEM-VALUE-NOT-ALLOWED"], [])
    assert verdict("xs:int", "1", "x") == (["SEM-VALUE-NOT-ALLOWED"], [])
    assert verdict("xs:anyURI", "urn:a", "urn:b") == (["SEM-VALUE-NOT-ALLOWED"], [])


def test_text_codes_are_not_merged_by_a_numeric_element():
    pairs = [
        {"value": "01", "valueId": ref("urn:v:01")},
        {"value": "1", "valueId": ref("urn:v:1")},
    ]
    concept = [cd(dataType="STRING", valueList={"valueReferencePairs": pairs})]

    def found(value, value_id):
        element = prop("p", "xs:int", value=value, valueId=ref(value_id))
        return codes(validate(env([element], concept))["unknowns"])

    assert found("1", "urn:v:1") == ["UNK-NO-TYPE-RULE"]
    assert found("1", "urn:v:01") == ["UNK-NO-TYPE-RULE", "UNK-NO-VALUE-ID"]
    assert "UNK-NO-VALUE-RULE" in found("+1", "urn:v:1")


def test_a_value_that_is_not_allowed_gives_one_finding():
    element = prop(value="b", valueId=ref("urn:x"))
    report = validate(env([element], listed("a")))
    assert both(report) == (["SEM-VALUE-NOT-ALLOWED"], [])


def test_dictionary_facts_win_field_by_field():
    pairs = {"valueReferencePairs": [{"value": "1"}]}
    project = env(
        [prop("p", "xs:int", value="9")], [cd(dataType="BOOLEAN", valueList=pairs)]
    )

    def found(facts):
        return both(validate(project, lambda i: facts if i == CID else None))

    alone = ["SEM-TYPE-INCOMPATIBLE", "SEM-VALUE-NOT-ALLOWED"]
    assert both(validate(project)) == (alone, [])
    # What the dictionary leaves open is still answered by the project.
    assert found(ConceptFacts()) == (alone, [])
    # Where both answer, the dictionary decides and the difference is reported.
    differs = ["SEM-DATA-TYPE-MISMATCH", "SEM-VALUE-NOT-ALLOWED"]
    assert found(ConceptFacts(data_type="INTEGER_COUNT")) == (differs, [])
    assert found(ConceptFacts(data_type="BOOLEAN", allowed=(("9", None),))) == (
        ["SEM-TYPE-INCOMPATIBLE"],
        [],
    )
    assert found(ConceptFacts(ambiguous=True)) == ([], ["UNK-CONCEPT-AMBIGUOUS"])


def test_an_ambiguous_project_concept_does_not_fill_dictionary_gaps():
    mm = ref("urn:u:mm")
    concepts = [cd(dataType="BOOLEAN", unitId=mm), cd(dataType="DATE", unitId=mm)]
    facts = ConceptFacts(unit_id=ref("urn:u:in"))
    report = validate(env([prop("p", "xs:int")], concepts), lambda i: facts)
    assert both(report) == (["SEM-CONCEPT-CONFLICT"], ["UNK-NO-DATA-TYPE"])


def test_nesting_limit_does_not_depend_on_the_caller():
    def nested(levels):
        node = el("SubmodelElementCollection", "c", sid=None, value=[])
        for _ in range(levels - 1):
            node = el("SubmodelElementCollection", "c", sid=None, value=[node])
        return env([node])

    def deeper(frames, call):
        return call() if frames == 0 else deeper(frames - 1, call)

    for frames in (0, 300):
        report = deeper(frames, lambda: validate(nested(MAX_DEPTH)))
        assert report["stats"]["elements"] == MAX_DEPTH + 1
        with pytest.raises(ValueError, match="nested too deeply"):
            deeper(frames, lambda: validate(nested(MAX_DEPTH + 1)))


def test_order_and_short_names_do_not_make_a_conflict():
    names = [{"language": "en", "text": "a"}, {"language": "de", "text": "b"}]
    one = cd(dataType="BOOLEAN", preferredName=names)
    two = cd(dataType="BOOLEAN", preferredName=names[::-1], shortName=names[:1])
    report = validate(env([prop("p", "xs:boolean")], [one, two]))
    assert both(report) == (["SEM-CONCEPT-DUPLICATE"], [])
    for changed in ({"dataType": "DATE"}, {"unit": "mm"}, {"unitId": ref("urn:u")}):
        other = cd(**{"dataType": "BOOLEAN", "preferredName": names, **changed})
        assert codes(validate(env([], [one, other]))["findings"]) == [
            "SEM-CONCEPT-CONFLICT"
        ]


def test_list_rules_for_the_less_common_types():
    def lst(kids, **extra):
        element = el("SubmodelElementList", "l", sid=None, value=kids, **extra)
        return both(validate(env([element])))

    rng_int = el("Range", None, sid=None, valueType="xs:int")
    declared = {"typeValueListElement": "Range"}
    assert lst([rng_int], **declared) == (["SEM-LIST-VALUETYPE-MISSING"], [])
    assert lst([rng_int], **declared, valueTypeListElement="xs:long") == (
        ["SEM-LIST-VALUETYPE-MISMATCH"],
        [],
    )
    blob = el("Blob", None, sid=None)
    event = el("BasicEventElement", None, sid=None)
    assert lst([blob], typeValueListElement="DataElement") == ([], [])
    assert lst([event], typeValueListElement="EventElement") == ([], [])
    assert lst([blob], typeValueListElement="EventElement")[0] == [
        "SEM-LIST-TYPE-MISMATCH"
    ]
    # AASd-107 is about the identifier, not about the kind of reference.
    model = prop(None, semanticId=ref("urn:s", "ModelReference", "ConceptDescription"))
    typed = {"typeValueListElement": "Property", "valueTypeListElement": "xs:string"}
    found = lst([model], **typed, semanticIdListElement=ref("urn:s"))
    assert found == ([], ["UNK-CONCEPT-NOT-FOUND"] * 2)


def test_a_time_concept_admits_only_times():
    assert type_compatibility("TIME", "xs:string") == "incompatible"


def test_a_list_may_cite_the_concept_of_its_entries():
    element = el("SubmodelElementList", "l", value=[])
    assert both(validate(env([element], [cd(dataType="BOOLEAN")]))) == ([], [])


def test_preview_accepts_an_unknown_element_type():
    assert preview("REAL_MEASURE", "") == ([], [])
    assert preview("REAL_MEASURE", None) == ([], [])
