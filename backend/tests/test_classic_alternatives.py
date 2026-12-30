# SPDX-License-Identifier: MPL-2.0
"""Mutually exclusive Classic choices, from the synthetic profile to read-back."""

import json

import pytest
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from basyx.aas import model
from scripts.audit_template_coverage import build_required_children
from scripts.classic_profiles import FullProfile
from scripts.classic_readback import FieldComparison
from tests.test_template_requirements import _build_aasx, _qualifier, _ref


def _choice():
    return [
        _qualifier("SMT/Cardinality", "ZeroToOne"),
        _qualifier("SMT/EitherOr", "Shape"),
    ]


def _shape(name, value=None):
    return model.SubmodelElementCollection(
        name,
        value=[model.Property("Length", int, value=value)],
        qualifier=_choice(),
    )


def _form(**values):
    return {
        "elements": {
            name: {"elements": {"Length": {"value": value}}} for name, value in values.items()
        }
    }


def _output(source, fields, kind="instance"):
    text = HydratorService().hydrate_to_json(source, fields, output_kind=kind)
    return json.loads(text)["submodels"][0]["submodelElements"]


@pytest.fixture(scope="module")
def source():
    return _build_aasx([_shape("Tube"), _shape("Sheet"), _shape("Bar")])


def _schema(source):
    return ParserService().parse_aasx_to_ui_schema(source)


def test_required_and_full_pick_one_even_with_required_descendants(source):
    shapes = _schema(source)["elements"]
    for first in range(len(shapes)):
        siblings = shapes[first:] + shapes[:first]
        profile = FullProfile("urn:test:choices")
        required = build_required_children(siblings)
        assert list(required) == list(profile.children(siblings)) == [siblings[0]["idShort"]]
        assert len(profile.exclusive) == 2


@pytest.mark.parametrize("selected", ["Tube", "Sheet", "Bar"])
def test_clear_inactive_controls_without_requiring_their_children(source, selected):
    fields = _form(Tube="", Sheet="", Bar="")
    fields["elements"][selected] = _form(Chosen=0)["elements"]["Chosen"]
    assert validate_form_data(_schema(source), fields)[0] == []
    result, = _output(source, fields)
    assert result["idShort"] == selected
    assert result["value"][0]["value"] == "0"


@pytest.mark.parametrize("values", [{}, {"Tube": 4, "Sheet": 3}, {"Tube": 0, "Bar": 2}])
def test_exactly_one_branch_is_required(source, values):
    fields = _form(**values)
    errors, _ = validate_form_data(_schema(source), fields)
    assert [error.code for error in errors] == ["either_or"]
    with pytest.raises(ValueError, match="exactly one"):
        _output(source, fields)


def test_false_is_a_supplied_choice_and_a_singleton_is_not_a_group():
    one = model.Property("Approved", bool, qualifier=_choice())
    two = model.Property("Count", int, qualifier=_choice())
    source = _build_aasx([one, two])
    fields = {"elements": {"Approved": {"value": False}}}
    assert validate_form_data(_schema(source), fields)[0] == []
    item, = _output(source, fields)
    assert (item["idShort"], item["value"]) == ("Approved", "false")
    single = _build_aasx([_shape("Only")])
    assert validate_form_data(_schema(single), {})[0] == []
    assert _output(single, {})[0]["idShort"] == "Only"


def test_repetition_does_not_bypass_the_sibling_limit(source):
    schema = _schema(source)
    shape = schema["elements"][0]
    shape.update(cardinality="[0..*]", repeatable=True)
    fields = _form(Tube=3)
    fields["elements"]["Tube"]["occurrences"] = [_form(Tube=4)["elements"]["Tube"]]
    errors, _ = validate_form_data(schema, fields)
    assert "either_or" in {e.code for e in errors}


def test_incomplete_selected_collection_still_requires_its_children(source):
    schema = _schema(source)
    schema["elements"][0]["elements"].append(
        {"idShort": "Width", "modelType": "Property", "valueType": "xs:int", "cardinality": "[1]"}
    )
    errors, _ = validate_form_data(schema, _form(Tube=3, Bar=""))
    assert [(e.field, e.code) for e in errors] == [("Tube.Width", "required")]


def test_unsubmitted_source_example_survives_until_cleared():
    source = _build_aasx([_shape("Left", 1), _shape("Right", 2)])
    with pytest.raises(ValueError, match="exactly one"):
        _output(source, _form(Left=3))
    kept, = _output(source, _form(Left=3, Right=""))
    assert kept["idShort"] == "Left" and kept["value"][0]["value"] == "3"


def test_metadata_only_edit_cannot_disappear(source):
    fields = _form(Sheet=12, Tube="")
    fields["elements"]["Tube"]["elements"]["Length"]["semanticId"] = "urn:test:new"
    with pytest.raises(ValueError, match="metadata"):
        _output(source, fields)


def test_value_reference_is_not_a_blank_alternative():
    coded = model.Property("Code", str, value_id=_ref("urn:test:meaning"), qualifier=_choice())
    source = _build_aasx([_shape("Right"), coded])
    with pytest.raises(ValueError, match="exactly one"):
        _output(source, _form(Right=8))


@pytest.mark.parametrize("descendant", [False, True])
def test_link_into_empty_alternative_holds_the_export(descendant):
    keys = [
        model.Key(model.KeyTypes.SUBMODEL, "https://example.org/SubmodelTemplate/Test/1/0"),
        model.Key(model.KeyTypes.SUBMODEL_ELEMENT_COLLECTION, "Bar"),
    ]
    if descendant:
        keys.append(model.Key(model.KeyTypes.PROPERTY, "Length"))
    link = model.ReferenceElement(
        "Target", value=model.ModelReference(tuple(keys), model.SubmodelElement)
    )
    source = _build_aasx([_shape("Tube"), _shape("Bar"), link])
    with pytest.raises(ValueError, match="model link"):
        _output(source, _form(Tube=1))
    kept = _output(source, _form(Bar=9))
    assert {x["idShort"] for x in kept} == {"Bar", "Target"}


def test_template_mode_and_existing_instances_keep_their_other_elements(source):
    assert len(_output(source, _form(Tube=1), "template")) == 3
    instance = _build_aasx([_shape("Tube"), _shape("Bar")], kind=model.ModellingKind.INSTANCE)
    assert len(_output(instance, _form(Bar=3))) == 2


def test_absent_optional_holder_does_not_force_a_business_choice():
    holder = model.SubmodelElementCollection(
        "Specification", value=[_shape("Tube"), _shape("Bar")],
        qualifier=[_qualifier("SMT/Cardinality", "ZeroToOne")],
    )
    source = _build_aasx([holder, model.Property("Name", str, value="Example")])
    assert [item["idShort"] for item in _output(source, {})] == ["Name"]


def test_same_group_in_separate_list_rows_is_independent():
    row = model.SubmodelElementCollection(None, value=[_shape("Tube"), _shape("Bar")])
    rows = model.SubmodelElementList("Rows", model.SubmodelElementCollection, value=[row])
    source = _build_aasx([rows])
    fields = {"elements": {"Rows": {"items": [_form(Bar=7), _form(Tube=2)]}}}
    items = _output(source, fields)[0]["value"]
    assert [[v["idShort"] for v in x["value"]] for x in items] == [["Bar"], ["Tube"]]


def test_read_back_finds_unsubmitted_placeholder_even_when_all_values_match(source):
    fields = _form(Bar=5)
    result = _output(source, fields, "template")
    check = FieldComparison()
    check.named("part", _schema(source)["elements"], fields["elements"], result)
    assert check.issues == ["part (SMT/EitherOr Shape)"]


def test_read_back_allows_an_explicit_clear_but_catches_a_wrong_selection(source):
    fields = _form(Tube="", Bar=5)
    result = _output(source, fields)
    schema = _schema(source)["elements"]
    check = FieldComparison()
    check.named("part", schema, fields["elements"], result)
    assert check.issues == []
    check.named("part", schema, _form(Tube=5)["elements"], result)
    assert "part (SMT/EitherOr Shape)" in check.issues


@pytest.mark.parametrize(
    ("initial", "replacement"),
    [
        (None, "urn:test:new"),
        ("urn:test:old", "urn:test:new"),
        ("urn:test:old", ""),
    ],
)
def test_optional_holder_cannot_discard_edited_metadata(initial, replacement):
    holder = model.SubmodelElementCollection(
        "Specification", value=[_shape("Tube"), _shape("Bar")],
        qualifier=[_qualifier("SMT/Cardinality", "ZeroToOne")],
        semantic_id=_ref(initial) if initial else None,
    )
    source = _build_aasx([holder, model.Property("Name", str, value="Example")])
    blank = {"semanticId": replacement, "elements": {}}
    with pytest.raises(ValueError, match="metadata"):
        _output(source, {"elements": {"Specification": blank}})

    # Repeating the unmodified identifier is a valid empty optional group.
    same = {"semanticId": initial, "elements": {}}
    omitted = _output(source, {"elements": {"Specification": same}})
    assert [item["idShort"] for item in omitted] == ["Name"]

    # Explicit selection keeps the holder, including the edited identifier.
    selected = {**blank, **_form(Tube=3)}
    result = _output(source, {"elements": {"Specification": selected}})
    rendered, = [item for item in result if item["idShort"] == "Specification"]
    assert [x["idShort"] for x in rendered["value"]] == ["Tube"]
    if replacement:
        assert rendered["semanticId"]["keys"][0]["value"] == replacement
    else:
        assert "semanticId" not in rendered
