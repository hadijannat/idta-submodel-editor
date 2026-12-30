# SPDX-License-Identifier: MPL-2.0
"""AASd-118. Keep a missing edit distinct from an explicit clear."""

import json

import pytest
from app.schemas.form_data import SubmodelFormData
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from basyx.aas import model
from tests.test_template_requirements import _build_aasx, _ref


def _source(supplemental=True):
    field = model.Property(
        "Rating",
        str,
        semantic_id=_ref("urn:rating"),
        supplemental_semantic_id=[_ref("urn:other")] if supplemental else [],
    )
    return _build_aasx([model.SubmodelElementCollection("Details", value=[field])])


def _form(change):
    elements = {"Details": {"elements": {"Rating": {"value": "original", **change}}}}
    return SubmodelFormData.model_validate({"elements": elements}).for_hydration()


def _output(source, change):
    data = HydratorService().hydrate_to_json(source, _form(change), output_kind="instance")
    return json.loads(data)["submodels"][0]["submodelElements"][0]["value"][0]


@pytest.mark.parametrize("blank", [None, "", " \t"])
def test_clear_reports_nested_semantic_id_before_export(blank):
    schema = ParserService().parse_aasx_to_ui_schema(_source())
    errors, _ = validate_form_data(schema, _form({"semanticId": blank}))
    (error,) = errors
    assert error.field == "Details.Rating.semanticId"
    assert error.code == "required_semantic_id"
    assert "AASd-118" in error.message


@pytest.mark.parametrize("blank", [None, "", " \t"])
def test_direct_hydration_cannot_silently_discard_the_edit(blank):
    with pytest.raises(ValueError, match="AASd-118"):
        _output(_source(), {"semanticId": blank})


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({}, "urn:rating"),
        ({"semanticId": "urn:rating"}, "urn:rating"),
        ({"semanticId": "urn:edited"}, "urn:edited"),
    ],
)
def test_omission_round_trip_and_replacement_keep_the_other_id(change, expected):
    source = _source()
    schema = ParserService().parse_aasx_to_ui_schema(source)
    assert not validate_form_data(schema, _form(change))[0]
    output = _output(source, change)
    assert output["semanticId"]["keys"][0]["value"] == expected
    assert output["supplementalSemanticIds"][0]["keys"][0]["value"] == "urn:other"


@pytest.mark.parametrize("blank", [None, "", " \t"])
def test_without_supplemental_ids_the_main_id_can_be_cleared(blank):
    source = _source(supplemental=False)
    schema = ParserService().parse_aasx_to_ui_schema(source)
    assert not validate_form_data(schema, _form({"semanticId": blank}))[0]
    assert "semanticId" not in _output(source, {"semanticId": blank})
