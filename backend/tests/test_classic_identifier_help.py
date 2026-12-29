# SPDX-License-Identifier: MPL-2.0
"""Warn about single-letter source names without rewriting them."""

import json

import pytest
from app.schemas.ui_schema import SubmodelUISchema
from app.services.classic_model_check import ModelExportError
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from basyx.aas import model

from tests.test_concept_inventory import definition, package


@pytest.mark.parametrize("as_xml", [True, False])
def test_one_letter_in_a_concept_is_visible_and_remains_in_the_default_model(as_xml):
    source = package(definition("X"), xml=as_xml)
    reader = ParserService()
    schema = reader.parse_aasx_to_ui_schema(source)
    parsed = SubmodelUISchema.model_validate(schema)
    assert parsed.singleLetterIdShorts == 1
    service = HydratorService()
    text = service.hydrate_to_json(source, {"elements": {}})
    assert json.loads(text)["conceptDescriptions"][0]["idShort"] == "X"
    with pytest.raises(ModelExportError, match="AASd-002"):
        service.hydrate_to_json(source, {"elements": {}}, verify_json=True)
    with pytest.raises(ModelExportError, match="AASd-002"):
        service.hydrate_submodel(source, {"elements": {}}, write_json=False)


def test_all_submodels_count_and_unnamed_list_children_do_not():
    from app.services.parser import single_letter_ids

    row = model.SubmodelElementCollection(None, value=[model.Property("Z", str, "S")])
    elements = model.SubmodelElementList(
        "Values", model.SubmodelElementCollection, [row]
    )
    original = model.Submodel("urn:sm:one", submodel_element=[elements], id_short="AB")
    second = model.Submodel(
        "urn:sm:two",
        id_short="C",
        submodel_element=[
            model.SubmodelElementCollection(
                "Details", value=[model.Property("d", str, "D")]
            ),
        ],
    )
    store = model.DictObjectStore(
        [original, second, model.ConceptDescription("urn:cd", id_short="F")]
    )
    assert single_letter_ids(store) == 4
    assert {e.id_short for e in row.value} == {"Z"}


def test_long_names_do_not_show_a_false_warning():
    schema = ParserService().parse_aasx_to_ui_schema(package(definition("XY")))
    assert not schema.get("singleLetterIdShorts")
