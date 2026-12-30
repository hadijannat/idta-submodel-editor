# SPDX-License-Identifier: MPL-2.0
"""Omitting a list retains the source rows, including their required fields."""

import json
from copy import deepcopy

import pytest
from app.dependencies import get_fetcher
from app.main import app
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from basyx.aas import model
from fastapi.testclient import TestClient
from scripts.audit_template_coverage import generate_required_form_data
from scripts.classic_readback import field_delta, read_output
from tests.test_template_requirements import _build_aasx, _qualifier, _ref


def value(name="Reading", data=None):
    return {"idShort": name, "modelType": "Property", "value": data, "valueType": "xs:string"}


def row(*children):
    return {"idShort": "Row", "modelType": "SubmodelElementCollection", "elements": list(children)}


def table(*rows, name="Records", cardinality="[0..1]"):
    return {
        "idShort": name,
        "modelType": "SubmodelElementList",
        "items": list(rows),
        "itemTemplate": rows[0],
        "cardinality": cardinality,
    }


def issues(element, fields):
    schema = {"elements": [element]}
    form = {"elements": fields}
    snapshot = deepcopy((schema, form))
    errors, _ = validate_form_data(schema, form)
    assert (schema, form) == snapshot
    return [(e.field, e.code) for e in errors]


@pytest.mark.parametrize("fields", [{}, {"Records": {}}, {"Records": {"items": None}}])
def test_unsubmitted_rows_still_need_required_values(fields):
    assert issues(table(row(value())), fields) == [("Records[0].Reading", "required_value")]


@pytest.mark.parametrize("kind,key", [("SubmodelElementCollection", "elements"), ("Entity", "statements")])
@pytest.mark.parametrize("fields", [{}, {"Holder": {}}])
def test_missing_parent_does_not_hide_retained_rows(kind, key, fields):
    holder = {
        "modelType": kind,
        "idShort": "Holder",
        "cardinality": "ZeroToOne",
        key: [table(row(value()), row(value(data="set")))],
    }
    assert issues(holder, fields) == [("Holder.Records[0].Reading", "required_value")]


@pytest.mark.parametrize("data", [False, 0, "source"])
def test_zero_and_false_are_not_blank(data):
    field = value(data=data)
    field["valueType"] = {bool: "xs:boolean", int: "xs:int", str: "xs:string"}[type(data)]
    assert issues(table(row(field)), {}) == []


def test_explicit_deletion_or_repair_wins():
    records = table(row(value()))
    for items in ([], [{"elements": {"Reading": {"value": "reviewed"}}}]):
        assert issues(records, {"Records": {"items": items}}) == []


def test_a_required_list_can_never_be_satisfied_by_an_implicit_copy():
    records = table(row(value(data="set")), cardinality="[1]")
    assert issues(records, {}) == [("Records", "required")]
    assert issues(records, {"Records": {}}) == [("Records", "min_items")]
    assert issues(records, {"Records": {"items": []}}) == [("Records", "min_items")]
    assert issues(row(table(row(value()))), {}) == [("Row", "required")]


def test_nested_lists_follow_the_source_not_the_display_order():
    records = table(
        row(table(row(value()), name="Nested")),
        row(table(row(value(data="set")), name="Nested")),
    )
    items = [{"sourceItem": i, "elements": {}} for i in [1, 0]]
    assert issues(records, {"Records": {"items": items}}) == [
        ("Records[1].Nested[0].Reading", "required_value")
    ]
    items[1]["elements"]["Nested"] = {"items": []}
    assert issues(records, {"Records": {"items": items}}) == []
    items[1]["sourceItem"] = 1
    assert issues(records, {"Records": {"items": items}}) == [("Records", "list_source")]


def test_new_rows_and_new_occurrences_do_not_inherit():
    records = table(row(table(row(value()), name="Nested")), cardinality="[0..*]")
    data = {"items": [{"sourceItem": "new", "elements": {}}]}
    assert issues(records, {"Records": data}) == []
    assert issues(records, {"Records": {**data, "occurrences": [data]}}) == [
        ("Records.occurrences", "not_repeatable")
    ]
    holder = {**row(records), "cardinality": "[0..*]"}
    first = {"elements": {"Records": data}}
    assert issues(holder, {"Row": {**first, "occurrences": [{"elements": {}}]}}) == []


def test_required_exercise_fills_missing_fields_without_replacing_existing_answers():
    records = table(row(value(), value("Note", "kept")), row(value(data="record two")))
    before = deepcopy(records)
    fields = generate_required_form_data({"elements": [records]})["elements"]
    assert records == before
    assert not issues(records, fields)
    items = fields["Records"]["items"]
    assert len(items) == 2
    assert items[0]["elements"]["Reading"]["value"]
    assert items[0]["elements"]["Note"]["value"] == "kept"
    assert items[1]["elements"]["Reading"]["value"] == "record two"


@pytest.mark.parametrize(
    "item, expected",
    [
        ({"modelType": "ReferenceElement"}, {"value": "urn:example"}),
        ({"modelType": "File"}, {"value": "file://example.txt", "contentType": "text/plain"}),
        (
            {"modelType": "MultiLanguageProperty", "requiredLanguages": ["de", "en"]},
            {"value": {"de": "Example", "en": "Example"}},
        ),
        ({"modelType": "Range", "valueType": "xs:int", "min": 0}, {"min": 0, "max": 0}),
        ({"modelType": "Range", "valueType": "xs:int", "max": -2}, {"min": -2, "max": -2}),
    ],
)
def test_retained_row_examples_cover_all_required_controls(item, expected):
    records = table(row(dict(item, idShort="Item"), value("Kept", "source")))
    before = deepcopy(records)
    assert issues(records, {})
    fields = generate_required_form_data({"elements": [records]})["elements"]
    assert records == before
    assert not issues(records, fields)
    values = fields["Records"]["items"][0]["elements"]
    assert expected.items() <= values["Item"].items()
    assert values["Kept"]["value"] == "source"


def test_required_exercise_does_not_expand_a_valid_optional_list():
    records = table(row(value(data="already set")))
    assert generate_required_form_data({"elements": [records]}) == {"elements": {}}


@pytest.fixture
def client(monkeypatch):
    example = model.SubmodelElementCollection(None, value=[model.Property("Reading", str)])
    source = _build_aasx([
        model.Property("Serial", str, value="A"),
        model.SubmodelElementList(
            "Records",
            model.SubmodelElementCollection,
            value=[example],
            qualifier=[_qualifier("SMT/Cardinality", "ZeroToOne")],
        ),
    ])

    class Source:
        async def fetch_template_aasx(self, path):
            return source

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Source)
    return TestClient(app)


@pytest.mark.parametrize("fmt", ["json", "aasx", "aasx-xml"])
def test_api_refuses_to_download_incomplete_retained_rows(client, fmt):
    url = f"/api/export/Readings?format={fmt}"
    elements = {"Serial": {"value": "A"}}
    payload = {"metadata": {"submodelId": "urn:test:reading"}, "elements": elements}
    response = client.post(url, json=payload)
    assert response.status_code == 422
    assert "Records[0].Reading" in response.text
    for items in ([], [{"elements": {"Reading": {"value": "approved"}}}]):
        elements["Records"] = {"items": items}
        fixed = client.post(url, json=payload)
        assert fixed.status_code == 200, fixed.text[:250]


def optional_list(row_count="OneToMany", list_count="ZeroToOne", row_type="SMT/Cardinality"):
    prototype = model.Property(
        None, str, value="Example",
        qualifier=[] if not row_count else [_qualifier(row_type, row_count)],
    )
    return model.SubmodelElementList(
        "Contacts", model.Property, value=[prototype], value_type_list_element=str,
        semantic_id=_ref("urn:contacts"),
        qualifier=[_qualifier("SMT/Cardinality", list_count)],
    )


def clear_contacts(**extra):
    return {
        "metadata": {"submodelId": "urn:delivery:contacts"},
        "elements": {"Contacts": {"items": [], **extra}},
    }


@pytest.mark.parametrize("fmt", ["json", "json-3.1", "aasx", "aasx-json-3.1", "aasx-xml"])
def test_cleared_optional_list_with_required_rows_is_absent_in_instances(fmt, monkeypatch):
    source = _build_aasx([
        model.Property("Left", str, value="first"),
        optional_list(row_type="SMT/Multiplicity1" if fmt == "json" else "SMT/Cardinality"),
        model.Property("Right", str, value="last"),
    ])

    class Source:
        async def fetch_template_aasx(self, path):
            return source

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Source)
    client = TestClient(app)
    form = clear_contacts(semanticId="urn:contacts")
    form["elements"].update(Left={"value": "first"}, Right={"value": "last"})
    result = client.post(f"/api/export/Release?format={fmt}", json=form)
    assert result.status_code == 200, result.text[:150]
    encoding = {"aasx-json-3.1": "aasx", "json-3.1": "json"}.get(fmt, fmt)
    actual, errors, _ = read_output(result.content, encoding)
    assert not errors
    children = actual["submodels"][0]["submodelElements"]
    assert [row["idShort"] for row in children] == ["Left", "Right"]
    schema = ParserService().parse_aasx_to_ui_schema(source)
    assert not field_delta(schema, form, actual)["differences"]
    children.append({"idShort": "Contacts", "modelType": "SubmodelElementList"})
    assert field_delta(schema, form, actual)["differences"] == [
        "model.Contacts (cleared optional list)"
    ]


@pytest.mark.parametrize("count", ["One", "OneToMany", "TwoToMany", "Three"])
def test_clearing_nested_optional_list_removes_only_its_container(count):
    row = model.SubmodelElementCollection(None, value=[
        model.Property("Note", str, value="keep"), optional_list(count)
    ])
    source = _build_aasx([model.SubmodelElementList(
        "Rows", model.SubmodelElementCollection, value=[row]
    )])
    form = {"elements": {"Rows": {"items": [{"elements": clear_contacts()["elements"]}]}}}
    doc = json.loads(HydratorService().hydrate_to_json(source, form))
    nested = doc["submodels"][0]["submodelElements"][0]["value"][0]["value"]
    assert [item["idShort"] for item in nested] == ["Note"]


@pytest.mark.parametrize("count", [None, "ZeroToOne", "ZeroToMany", "[3..1]"])
def test_clearing_keeps_a_list_without_an_explicit_member_minimum(count):
    source = _build_aasx([optional_list(count)])
    doc = json.loads(HydratorService().hydrate_to_json(source, clear_contacts()))
    item, = doc["submodels"][0]["submodelElements"]
    assert item["idShort"] == "Contacts" and not item.get("value")
    schema = ParserService().parse_aasx_to_ui_schema(source)
    assert not field_delta(schema, clear_contacts(), doc)["differences"]


@pytest.mark.parametrize("edit", ["semanticId", "semanticIdListElement"])
def test_clearing_an_optional_list_cannot_discard_semantic_edits(edit):
    source = _build_aasx([optional_list()])
    with pytest.raises(ValueError, match="changed identifiers"):
        HydratorService().hydrate_to_json(source, clear_contacts(**{edit: "urn:other"}))


def test_keep_existing_model_link_to_empty_optional_list_on_rename():
    keys = (
        model.Key(model.KeyTypes.SUBMODEL, "https://example.org/SubmodelTemplate/Test/1/0"),
        model.Key(model.KeyTypes.SUBMODEL_ELEMENT_LIST, "Contacts"),
    )
    target = model.ReferenceElement(
        "Target", value=model.ModelReference(keys, model.SubmodelElementList)
    )
    source = _build_aasx([optional_list(), target])
    with pytest.raises(ValueError, match="model link targets a cleared optional list"):
        HydratorService().hydrate_to_json(source, clear_contacts())


def test_omitting_the_list_in_the_request_retains_its_row_and_template_mode_keeps_the_list():
    source = _build_aasx([optional_list()])
    service = HydratorService()
    retained = json.loads(service.hydrate_to_json(source, {"elements": {}}))
    saved = retained["submodels"][0]["submodelElements"][0]
    assert saved["idShort"] == "Contacts" and saved["value"][0]["value"] == "Example"
    template = json.loads(service.hydrate_to_json(source, clear_contacts(), output_kind="template"))
    item, = template["submodels"][0]["submodelElements"]
    assert item["idShort"] == "Contacts" and not item.get("value")


def test_clearing_an_optional_list_in_an_existing_instance_keeps_the_container():
    source = _build_aasx([optional_list()], kind=model.ModellingKind.INSTANCE)
    doc = json.loads(HydratorService().hydrate_to_json(source, clear_contacts()))
    item, = doc["submodels"][0]["submodelElements"]
    assert item["idShort"] == "Contacts" and not item.get("value")
