# SPDX-License-Identifier: MPL-2.0
"""Explicit row and sibling bounds used in the published 3D and capability templates."""

from copy import deepcopy

import pytest
from app.services.template_constraints import normalize_cardinality
from app.services.validation import validate_form_data
from scripts.audit_template_coverage import generate_required_form_data, parse_cardinality
from scripts.classic_profiles import FullProfile


def _link(bound="TwoToMany"):
    return {
        "idShort": "CapabilityComposedOf",
        "modelType": "RelationshipElement",
        "repeatable": True,
        "cardinality": bound,
    }


def _relationship(number=1):
    return {"first": "urn:example:parent", "second": f"urn:example:part:{number}"}


def _row(n=0):
    return {"elements": {"X": {"value": n}}}


def _vectors(bound="Three", optional=True):
    item = {
        "idShort": "Vector",
        "modelType": "SubmodelElementCollection",
        "cardinality": bound,
        "elements": [
            {
                "idShort": "X",
                "cardinality": "[1]",
                "modelType": "Property",
                "valueType": "xs:double",
                "value": 0.0,
            }
        ],
    }
    return {
        "idShort": "Vectors",
        "modelType": "SubmodelElementList",
        "cardinality": "[0..1]" if optional else "[1]",
        "itemTemplate": item,
        "items": [deepcopy(item)],
    }


def _issues(item, values):
    schema = {"elements": [item]}
    data = {"elements": values}
    before = deepcopy((schema, data))
    errors, _ = validate_form_data(schema, data)
    assert (schema, data) == before
    return [(e.field, e.code) for e in errors]


@pytest.mark.parametrize(
    ("text", "normal", "expected"),
    [
        ("TwoToMany", "[2..*]", (2, None)),
        ("Three", "[3]", (3, 3)),
        ("Three ", "[3]", (3, 3)),
        ("[2..4]", "[2..4]", (2, 4)),
        ("OneToMany", "[1..*]", (1, None)),
    ],
)
def test_published_counts(text, normal, expected):
    assert normalize_cardinality(text) == normal
    assert parse_cardinality(text) == expected
    assert parse_cardinality(normal) == expected


@pytest.mark.parametrize("bound", ["TwoToMany", "[2..*]", "[2..3]"])
def test_require_two_links_even_without_an_occurrences_key(bound):
    name = "CapabilityComposedOf"
    link = _link(bound)
    for value in (_relationship(), dict(_relationship(), occurrences=[])):
        assert _issues(link, {name: value}) == [(name + ".occurrences", "min_items")]
    assert _issues(link, {}) == [(name, "required")]


@pytest.mark.parametrize("count", [2, 3, 4])
def test_two_or_more_links_allow_distinct_targets(count):
    more = [_relationship(i + 1) for i in range(1, count)]
    item = dict(_relationship(), occurrences=more)
    assert _issues(_link(), {"CapabilityComposedOf": item}) == []


def test_a_second_link_needs_both_ends():
    form = dict(_relationship(), occurrences=[{"first": "urn:example:parent"}])
    assert _issues(_link(), {"CapabilityComposedOf": form}) == [
        ("CapabilityComposedOf.occurrences[0]", "required_value")
    ]


def test_every_parent_has_its_own_relationship_minimum():
    parent = {
        "idShort": "Parent",
        "modelType": "SubmodelElementCollection",
        "cardinality": "[1..*]",
        "elements": [_link("[2..*]")],
    }
    child = {"elements": {"CapabilityComposedOf": _relationship()}}
    data = deepcopy(child)
    data["elements"]["CapabilityComposedOf"]["occurrences"] = [_relationship(2)]
    data["occurrences"] = [child]
    assert _issues(parent, {"Parent": data}) == [
        ("Parent.occurrences[0].CapabilityComposedOf.occurrences", "min_items")
    ]


@pytest.mark.parametrize("bound", ["Three", "[3]"])
@pytest.mark.parametrize("count", [0, 1, 2, 3, 4])
def test_a_populated_optional_list_has_exactly_three_rows(bound, count):
    request = {"Vectors": {"items": [_row(i) for i in range(count)]}}
    code = "min_items" if count < 3 else "max_items"
    assert _issues(_vectors(bound), request) == (
        [] if count in (0, 3) else [("Vectors", code)]
    )


def test_retention_rechecks_the_one_original_row():
    assert _issues(_vectors(), {}) == [("Vectors", "min_items")]


@pytest.mark.parametrize("count", [0, 1, 2])
def test_a_required_vector_list_cannot_be_empty_or_partial(count):
    assert _issues(_vectors(optional=False), {"Vectors": {"items": [_row()] * count}}) == [
        ("Vectors", "min_items")
    ]


@pytest.mark.parametrize("profile", ["required", "full"])
@pytest.mark.parametrize("optional", [False, True])
def test_both_audit_profiles_exercise_the_published_bounds(profile, optional):
    shapes = [_link(), _vectors(optional=optional)]
    if profile == "required":
        data = generate_required_form_data({"elements": shapes})["elements"]
    else:
        data = FullProfile("urn:example").children(shapes)
    values = data["Vectors"]["items"]
    assert len(values) == 3 and len({id(v) for v in values}) == 3
    more = data["CapabilityComposedOf"]["occurrences"]
    assert len(more) == 1
    assert more[0] is not data["CapabilityComposedOf"]
    for shape in shapes:
        assert _issues(shape, data) == []


def test_list_presence_does_not_limit_the_item_count():
    data = {"Vectors": {"items": [_row()] * 6}}
    assert not _issues(_vectors("[1]"), data)
    assert not _issues(_vectors("[0..*]"), data)
