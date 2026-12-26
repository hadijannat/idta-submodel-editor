# SPDX-License-Identifier: MPL-2.0
"""List edits must preserve both the chosen row and its model links."""

import json
from io import BytesIO

import pytest
from app.schemas.form_data import SubmodelFormData
from app.services.hydrator import HydratorService
from app.services.list_items import list_sources
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from app.utils.aasx_reader import construct_template_list, specialize_text_list
from basyx.aas import model
from basyx.aas.adapter import aasx

from tests.test_aasx_reader_templates import _environment_xml, _package
from tests.test_hydrator_metadata import _create_aasx_from_submodel
from tests.test_reference_targets import _reference


def _abstract(kind="SubmodelElement"):
    return _package(
        _environment_xml(
            f"<submodelElementList><idShort>Values</idShort>"
            f"<typeValueListElement>{kind}</typeValueListElement></submodelElementList>"
        )
    )


def form(*items):
    return SubmodelFormData(elements={"Values": {"items": list(items)}}).for_hydration()


@pytest.mark.parametrize("kind", ["SubmodelElement", "DataElement"])
@pytest.mark.parametrize("write_json", [True, False])
def test_open_list_is_concretely_typed_and_every_row_is_reopened(kind, write_json):
    package = _abstract(kind)
    schema = ParserService().parse_aasx_to_ui_schema(package)
    definition = schema["elements"][0]
    assert definition["typeValueListElement"] == kind
    assert definition["itemTemplate"]["modelType"] == "Property"
    assert definition["itemTemplate"]["valueType"] == "xs:string"
    data = form({"value": "007"}, {"value": "Größe", "sourceItem": "new"})
    assert not validate_form_data(schema, data)[0]
    result = HydratorService().hydrate_submodel(package, data, write_json=write_json)
    store = model.DictIdentifiableStore()
    with aasx.AASXReader(BytesIO(result), failsafe=False) as reader:
        reader.read_into(store, aasx.DictSupplementaryFileContainer())
    values = next(
        obj for obj in store if isinstance(obj, model.Submodel)
    ).get_referable("Values")
    assert values.type_value_list_element is model.Property
    assert values.value_type_list_element is model.datatypes.String
    assert [row.value for row in values.value] == ["007", "Größe"]


def test_empty_list_keeps_abstract_type_and_text_list_rejects_other_types():
    result = HydratorService().hydrate_to_json(_abstract(), form())
    item = json.loads(result)["submodels"][0]["submodelElements"][0]
    assert item["typeValueListElement"] == "SubmodelElement"
    items = construct_template_list(
        "Values", type_value_list_element=model.SubmodelElement
    )
    specialize_text_list(items)
    with pytest.raises(model.AASConstraintViolation):
        items.value.add(model.Range(None, str))
    with pytest.raises(model.AASConstraintViolation):
        items.value.add(model.Property(None, model.datatypes.Int))


@pytest.mark.parametrize(
    "item",
    [
        {"modelType": "File", "value": "name"},
        {"valueType": "xs:int", "value": "123"},
        {"value": {"de": "Wert"}},
        {"value": "x", "min": "1"},
        {"value": "x", "elements": {"Unknown": {"value": "abc"}}},
    ],
)
def test_incompatible_item_is_never_coerced_to_text(item):
    schema = ParserService().parse_aasx_to_ui_schema(_abstract())
    errors, _ = validate_form_data(schema, form(item))
    assert [(e.field, e.code) for e in errors] == [("Values[0]", "list_shape")]


def test_an_unconstructable_item_stops_export():
    with pytest.raises(ValueError, match="Cannot construct row 1"):
        HydratorService().hydrate_to_json(
            _abstract("EventElement"), form({"value": "x"})
        )


@pytest.mark.parametrize("source", [-1, 2, 1.0, False, "0", "duplicate", [], {}])
def test_invalid_or_repeated_row_source_is_refused(source):
    with pytest.raises(ValueError, match="source position"):
        list_sources([{"sourceItem": source}], 2)
    with pytest.raises(ValueError, match="repeated"):
        list_sources([{"sourceItem": 1}, {"sourceItem": 1}], 2)


def _rows(linked=False):
    positions = model.SubmodelElementList(
        id_short="Positions",
        type_value_list_element=model.SubmodelElementCollection,
        value=[
            model.SubmodelElementCollection(
                id_short=None, value=[model.Property(name, str, value=example)]
            )
            for name, example in (("Vendor", "A"), ("Product", "B"))
        ],
    )
    elements = [positions]
    if linked:
        elements.append(model.ReferenceElement("Pointer", value=_reference()))
    return _create_aasx_from_submodel(
        model.Submodel(id_="urn:test:part", id_short="Part", submodel_element=elements)
    )


def _row(source, name, value):
    return {"sourceItem": source, "elements": {name: {"value": value}}}


def _data(*items):
    return {"elements": {"Positions": {"items": list(items)}}}


def _export(data, linked=False):
    result = json.loads(HydratorService().hydrate_to_json(_rows(linked), data))
    return result["submodels"][0]["submodelElements"]


def test_originals_have_distinct_validation_and_can_be_reordered_and_replaced():
    schema = ParserService().parse_aasx_to_ui_schema(_rows())
    data = _data(_row(1, "Product", "0004"), _row(0, "Vendor", "Berlin"))
    assert not validate_form_data(schema, data)[0]
    rows = _export(data)[0]["value"]
    assert [(r["value"][0]["idShort"], r["value"][0]["value"]) for r in rows] == [
        ("Product", "0004"),
        ("Vendor", "Berlin"),
    ]
    edited = _data(_row(1, "Product", "0042"), _row("new", "Vendor", "New"))
    assert not validate_form_data(schema, edited)[0]
    assert [r["value"][0]["value"] for r in _export(edited)[0]["value"]] == [
        "0042",
        "New",
    ]
    assert (
        _export(_data(_row(1, "Product", "0042")))[0]["value"][0]["value"][0]["value"]
        == "0042"
    )


def test_invalid_legacy_shape_and_duplicate_rows_fail_at_the_field():
    schema = ParserService().parse_aasx_to_ui_schema(_rows())
    bad = {"elements": {"Product": {"value": "X"}}}
    assert validate_form_data(schema, _data(bad))[0][0].code == "list_shape"
    other = _row(1, "Product", "X")
    assert validate_form_data(schema, _data(other, other))[0][0].code == "list_source"


@pytest.mark.parametrize("new_positions", [[1, 0], [1], []])
def test_retained_positional_reference_cannot_silently_change_target(new_positions):
    data = _data(*[{"sourceItem": i} for i in new_positions])
    with pytest.raises(ValueError, match="existing model link"):
        _export(data, linked=True)


def test_user_can_update_the_pointer_to_the_moved_row():
    data = _data({"sourceItem": 1}, {"sourceItem": 0})
    data["elements"]["Pointer"] = {"value": "1"}
    result = _export(data, linked=True)
    assert result[1]["value"]["keys"][-1]["value"] == "1"
    assert result[0]["value"][1]["value"][0]["idShort"] == "Vendor"
