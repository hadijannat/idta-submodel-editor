# SPDX-License-Identifier: MPL-2.0
"""Editing a semantic key must not move values to another position."""

import json

import pytest
from app.services.hydrator import HydratorService
from app.services.validation import validate_form_data
from basyx.aas import model
from tests.test_template_requirements import _build_aasx, _qualifier, _ref


def _part(name):
    return model.Property(name, str, semantic_id=_ref("urn:source:" + name))


def _shape(name):
    return model.SubmodelElementCollection(
        name,
        value=[_part("Diameter"), _part("Length"), _part("StandardReference")],
        qualifier=[
            _qualifier("SMT/Cardinality", "ZeroToOne"),
            _qualifier("SMT/EitherOr", "Shape"),
        ],
    )


def _export(form):
    source = _build_aasx([_shape("Tube"), _shape("Bar")])
    data = HydratorService().hydrate_to_json(source, form, output_kind="instance")
    return json.loads(data)["submodels"][0]["submodelElements"]


def _cleared_bar():
    return {
        "elements": {
            "Tube": {"elements": {"Length": {"value": "3"}}},
            "Bar": {
                "elements": {
                    "Diameter": {"value": "", "semanticId": "urn:source:Diameter"},
                    "Length": {"value": "", "semanticId": "urn:source:Length"},
                    "StandardReference": {"value": "", "occurrences": []},
                }
            },
        }
    }


def test_clear_an_alternative_after_editing_only_its_numeric_fields():
    (kept,) = _export(_cleared_bar())
    assert kept["idShort"] == "Tube"
    assert kept["value"][1]["value"] == "3"


@pytest.mark.parametrize("change", [None, "urn:different"])
def test_a_real_semantic_edit_still_blocks_removal(change):
    form = _cleared_bar()
    form["elements"]["Bar"]["elements"]["Length"]["semanticId"] = change
    with pytest.raises(ValueError, match="metadata"):
        _export(form)


@pytest.mark.parametrize("next_id", ["urn:source:First", "urn:changed", None])
def test_a_sparse_update_keeps_the_order_of_siblings(next_id):
    source = _build_aasx([_part("First"), _part("Second"), _part("Third")])
    form = {"elements": {"First": {"semanticId": next_id, "value": "updated"}}}
    data = HydratorService().hydrate_to_json(source, form, output_kind="instance")
    items = json.loads(data)["submodels"][0]["submodelElements"]
    assert [item["idShort"] for item in items] == ["First", "Second", "Third"]
    assert items[0]["value"] == "updated"
    if next_id is None:
        assert "semanticId" not in items[0]
    else:
        assert items[0]["semanticId"]["keys"][0]["value"] == next_id


@pytest.mark.parametrize("next_id", ["urn:changed", None])
def test_editing_one_annotation_does_not_redirect_the_next_answer(next_id):
    first, second, third = [_part(key) for key in ["First", "Second", "Third"]]
    relation = model.AnnotatedRelationshipElement(
        "Connection",
        first=_ref("urn:start"),
        second=_ref("urn:end"),
        annotation=[first, second, third],
    )
    fields = {
        "annotations": [
            {"semanticId": next_id, "value": "one"},
            {"value": "two"},
            {"value": "three"},
        ]
    }
    HydratorService()._hydrate_single_element(relation, fields)
    assert [first.value, second.value, third.value] == ["one", "two", "three"]
    assert list(relation.annotation) == [first, second, third]
    assert all(item.parent is relation for item in relation.annotation)
    assert first.semantic_id == (_ref(next_id) if next_id else None)


@pytest.mark.parametrize("size", [0, 1])
def test_excess_annotations_report_a_form_error(size):
    relationship = {
        "idShort": "Connection",
        "modelType": "AnnotatedRelationshipElement",
        "cardinality": "[0..1]",
        "annotations": [
            {"idShort": "Initial", "modelType": "Property", "cardinality": "[0..1]"}
        ][:size],
    }
    form = {"elements": {"Connection": {"annotations": [{"value": "extra"}] * (size + 1)}}}
    errors, _ = validate_form_data({"elements": [relationship]}, form)
    assert [(e.field, e.code) for e in errors] == [("Connection.annotations", "max_items")]


@pytest.mark.parametrize("size", [0, 1])
def test_excess_annotations_cannot_be_silently_discarded(size):
    relation = model.AnnotatedRelationshipElement(
        "Connection",
        first=_ref("urn:start"),
        second=_ref("urn:end"),
        annotation=[_part("First")][:size],
    )
    fields = {"first": "urn:changed", "annotations": [{"value": "extra"}] * (size + 1)}
    with pytest.raises(ValueError, match="annotation positions"):
        HydratorService()._hydrate_single_element(relation, fields)
    assert relation.first == _ref("urn:start")
    assert all(item.value is None for item in relation.annotation)
