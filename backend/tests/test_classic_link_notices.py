# SPDX-License-Identifier: MPL-2.0
"""Conditional source advice for model keys. No network resolution or changes."""

import pytest
from app.services.parser import ParserService
from basyx.aas import model

from tests.test_hydrator_metadata import _create_aasx_from_submodel


def _root(key="urn:local:meaning", kind=model.KeyTypes.SUBMODEL):
    if kind == model.KeyTypes.GLOBAL_REFERENCE:
        return model.ExternalReference((model.Key(kind, key),))
    return model.ModelReference(
        (model.Key(kind, key),),
        type_=model.Submodel if kind == model.KeyTypes.SUBMODEL else model.ConceptDescription,
    )


def _endpoint(root, collection, name):
    return model.ModelReference(
        key=(
            model.Key(model.KeyTypes.SUBMODEL, root),
            model.Key(model.KeyTypes.SUBMODEL_ELEMENT_COLLECTION, collection),
            model.Key(model.KeyTypes.PROPERTY, name),
        ),
        type_=model.Property,
    )


def _source(what="semantic", ref=None, target="FlowRate", parent="Group", root="urn:local:model"):
    local = model.Submodel(id_="urn:local:model", id_short="Machine")
    if what == "semantic":
        local.semantic_id = ref
    elif what == "value":
        for key in ["Original", "Backup"]:
            local.submodel_element.add(
                model.Property(
                    id_short=key,
                    value_type=model.datatypes.String,
                    value="demo",
                    value_id=ref,
                )
            )
    else:
        group = model.SubmodelElementCollection(id_short="Group")
        group.value.add(model.Property(id_short="FlowRate", value_type=model.datatypes.String))
        local.submodel_element.add(group)
        good = _endpoint(local.id, "Group", "FlowRate")
        other = _endpoint(root, parent, target)
        local.submodel_element.add(
            model.RelationshipElement(
                id_short="Link",
                first=other if what == "first" else good,
                second=other if what == "second" else good,
            )
        )
    concept = model.ConceptDescription(id_="urn:local:meaning", id_short="Meaning")
    package = _create_aasx_from_submodel(local, concept)
    schema = ParserService().parse_aasx_to_ui_schema(package)
    assert not schema.get("incompleteSource")
    return schema


@pytest.mark.parametrize("what", ["semantic", "value"])
def test_alert_only_for_a_matching_local_concept(what):
    parsed = _source(what, _root())
    messages = [m for m in parsed["readWarnings"] if "key type" in m]
    assert len(messages) == 1
    assert "ConceptDescription" in messages[0] and "Submodel" in messages[0]
    assert "urn:" not in messages[0]
    if what == "value":
        assert "2 source" in messages[0]
        assert [x["valueId"] for x in parsed["elements"]] == ["urn:local:meaning"] * 2
    else:
        assert parsed["semanticId"] == "urn:local:meaning"


@pytest.mark.parametrize("what", ["first", "second"])
def test_alert_only_for_a_case_difference_within_the_same_parent(what):
    parsed = _source(what, target="flowRate")
    assert len([m for m in parsed["readWarnings"] if "letter case" in m]) == 1
    row = next(x for x in parsed["elements"] if x["idShort"] == "Link")
    assert row[what] == "flowRate"
    assert row["referenceTargets"][what]["prefix"] == ["urn:local:model", "Group"]


@pytest.mark.parametrize("what", ["semantic", "value"])
@pytest.mark.parametrize(
    "ref",
    [
        _root("urn:remote:model"),
        _root("urn:local:model"),
        _root(kind=model.KeyTypes.CONCEPT_DESCRIPTION),
        _root(kind=model.KeyTypes.GLOBAL_REFERENCE),
        None,
    ],
)
def test_no_local_type_conclusion_without_a_mismatch(what, ref):
    assert not any("key type" in m for m in _source(what, ref)["readWarnings"])


@pytest.mark.parametrize(
    "values",
    [
        {"target": "FlowRate"},
        {"target": "Temperature"},
        {"target": "flowRate", "parent": "AnotherGroup"},
        {"target": "flowRate", "root": "urn:remote:other"},
    ],
)
def test_unrelated_or_external_paths_are_out_of_scope(values):
    assert not any("letter case" in m for m in _source("second", **values)["readWarnings"])
