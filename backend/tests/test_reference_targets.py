# SPDX-License-Identifier: MPL-2.0
"""Edit the last reference key according to the shape of the source model."""

from __future__ import annotations

import json

import pytest
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.reference_fields import reference_targets
from app.services.validation import validate_form_data
from basyx.aas import model
from scripts.audit_template_coverage import build_required_element

from tests.test_hydrator_metadata import _create_aasx_from_submodel


def _reference(index="0"):
    return model.ModelReference(
        key=(
            model.Key(model.KeyTypes.SUBMODEL, "urn:test:part"),
            model.Key(model.KeyTypes.SUBMODEL_ELEMENT_LIST, "Positions"),
            model.Key(model.KeyTypes.SUBMODEL_ELEMENT_COLLECTION, index),
        ),
        type_=model.SubmodelElementCollection,
    )


def _schema():
    return {
        "idShort": "Pointer",
        "modelType": "ReferenceElement",
        "cardinality": "[1]",
        **ParserService()._reference_schema(
            model.ReferenceElement(id_short="Pointer", value=_reference())
        ),
    }


@pytest.mark.parametrize(
    "value", ["-1", "urn:example", "0.1", " 1", "１", 0, False, [], {"x": 1}]
)
def test_uri_or_non_decimal_values_are_not_list_positions(value):
    errors, _ = validate_form_data(
        {"elements": [_schema()]}, {"elements": {"Pointer": {"value": value}}}
    )
    assert errors and errors[0].code == "invalid_reference"


def test_required_generator_and_validation_retain_the_original_zero_index():
    field = _schema()
    assert field["referenceTargets"] == {
        "value": {"kind": "list-index", "prefix": ["urn:test:part", "Positions"]}
    }
    data = build_required_element(field)
    assert data == {"value": "0"}
    errors, _ = validate_form_data(
        {"elements": [field]}, {"elements": {"Pointer": data}}
    )
    assert not errors


def test_relationship_endpoints_have_separate_path_constraints():
    other = model.ModelReference(
        key=(
            model.Key(model.KeyTypes.SUBMODEL, "urn:test:part"),
            model.Key(model.KeyTypes.PROPERTY, "Serial"),
        ),
        type_=model.Property,
    )
    relation = model.RelationshipElement(
        id_short="Bound", first=_reference("1"), second=other
    )
    field = {
        "idShort": "Bound",
        "modelType": "RelationshipElement",
        "cardinality": "[1]",
        **ParserService()._relationship_schema(relation),
    }
    sample = build_required_element(field)
    assert sample == {"first": "1", "second": "Serial"}
    errors, _ = validate_form_data(
        {"elements": [field]},
        {"elements": {"Bound": {"first": "urn:ref", "second": "1"}}},
    )
    assert {e.field for e in errors} == {"Bound.first", "Bound.second"}
    assert not validate_form_data(
        {"elements": [field]}, {"elements": {"Bound": sample}}
    )[0]


def test_cloned_references_keep_the_key_prefix_and_follow_the_new_instance():
    positions = model.SubmodelElementList(
        id_short="Positions",
        type_value_list_element=model.SubmodelElementCollection,
        value=[model.SubmodelElementCollection(id_short=None) for _ in range(2)],
    )
    refs = model.SubmodelElementList(
        id_short="Refs",
        type_value_list_element=model.ReferenceElement,
        value=[model.ReferenceElement(id_short=None, value=_reference())],
    )
    submodel = model.Submodel(
        id_="urn:test:part", id_short="Part", submodel_element=[positions, refs]
    )
    source = _create_aasx_from_submodel(submodel)
    data = {
        "metadata": {"submodelId": "urn:test:new"},
        "elements": {"Refs": {"items": [{"value": "1"}, {"value": "0"}, {}]}},
    }
    result = json.loads(HydratorService().hydrate_to_json(source, data))
    records = result["submodels"][0]["submodelElements"][1]["value"]
    assert len(records) == 3
    for item, number in zip(records[:2], ("1", "0")):
        assert item["value"]["type"] == "ModelReference"
        assert [x["value"] for x in item["value"]["keys"]] == [
            "urn:test:new",
            "Positions",
            number,
        ]
    assert "value" not in records[-1]


def test_one_key_and_file_fragments_are_distinct():
    uri = model.ExternalReference(
        (model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:asset:1"),)
    )
    assert not reference_targets(value=uri)
    path = model.ModelReference(
        key=(
            model.Key(model.KeyTypes.SUBMODEL, "urn:test:model"),
            model.Key(model.KeyTypes.FILE, "Manual"),
            model.Key(model.KeyTypes.FRAGMENT_REFERENCE, "page=4"),
        ),
        type_=model.File,
    )
    assert (
        reference_targets(value=path)["referenceTargets"]["value"]["kind"] == "fragment"
    )
