# SPDX-License-Identifier: MPL-2.0
"""A well-formed export can still have lost source description text."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from scripts.audit_classic import export_check


def record(*notes):
    return [{"text": text, "language": language} for language, text in notes]


SOURCE = record(("en", "one"), ("de", "zwei"), ("en", "three"))
TARGET = record(("de", "zwei"), ("en", "one\nthree"))


def audit(delivered, *, extra=False):
    item = {
        "modelType": "Property",
        "valueType": "xs:string",
        "idShort": "Label",
        "description": SOURCE,
    }
    source = {"submodels": [{"id": "urn:test:before", "submodelElements": [item]}]}
    data = {"aasId": "urn:test:a", "submodelId": "urn:test:b", "globalAssetId": "urn:test:c"}
    form = {"metadata": data, "elements": {}}
    schema = {"submodelId": "urn:test:before", "elements": []}
    edited = deepcopy(item)
    edited["description"] = delivered
    items = [] if delivered is None else [edited]
    if extra:
        items.insert(0, {**edited, "idShort": "Other", "description": TARGET})
    doc = {"submodels": [{"id": data["submodelId"], "modelType": "Submodel", "submodelElements": items}]}

    class Download:
        @staticmethod
        def post(url, params, json):
            return response

    response = SimpleNamespace(status_code=200, content=json.dumps(doc).encode())
    return export_check(Download(), "json", {}, schema, form, source, {}, {}, cli=False)


def test_all_notes_in_order_are_verified_against_the_raw_input():
    result = audit(TARGET)
    assert result["fields"] == {"checked": 3, "differences": []}
    assert "values" not in result["issues"]


@pytest.mark.parametrize("delivered", [
    None,
    record(("en", "three"), ("de", "zwei")),
    record(("en", "three\none"), ("de", "zwei")),
    record(("en", "one\nthree")),
    record(("en", "one three"), ("de", "zwei")),
    record(("en", "one\nthree"), ("de", "zwei"), ("fr", "un")),
    record(("en", "one\nthree"), ("de", "zwei"), ("de", "zwei")),
])
def test_a_misplaced_or_incomplete_description_breaks_the_audit(delivered):
    result = audit(delivered, extra=True)
    assert "values" in result["issues"]
    assert result["fields"]["differences"] == ["model.Label (source description lines)"]


def test_nested_lists_use_positions_even_when_their_items_have_no_id_short():
    from scripts.classic_readback import field_delta

    def env(identifier, first, second):
        rows = [
            {"modelType": "SubmodelElementCollection", "value": [
                {"modelType": "Entity", "idShort": "Unit", "statements": [
                    {"modelType": "File", "idShort": "Instructions", "description": text}
                ]}
            ]}
            for text in [first, second]
        ]
        return {"submodels": [{
            "id": identifier,
            "submodelElements": [{"idShort": "Rows", "modelType": "SubmodelElementList", "value": rows}],
        }]}

    values = {"elements": {}, "metadata": {"submodelId": "after"}}
    outcome = field_delta(
        {"elements": [], "submodelId": "before"}, values, env("after", TARGET, TARGET[:-1]),
        source=env("before", SOURCE, SOURCE),
    )
    assert outcome == {"checked": 6, "differences": [
        "model.Rows[1].Unit.Instructions (source description lines)"
    ]}


SECOND = record(("en", "two"), ("en", "four"))
JOINED = record(("en", "two\nfour"))
LOSS = record(("en", "two"))


def audit_rows(submitted, delivered, *, omit=False, mandatory_items=False):
    from scripts.classic_readback import field_delta

    def prop(notes):
        return {"modelType": "Property", "valueType": "xs:string", "description": notes}

    def rows(*notes):
        return {
            "modelType": "SubmodelElementList",
            "idShort": "Rows",
            "value": [prop(n) for n in notes],
        }

    def document(identifier, entries):
        return {"submodels": [{"id": identifier, "submodelElements": entries}]}

    entries = [prop(SOURCE)] if mandatory_items else [prop(SOURCE), prop(SECOND)]
    shape = {
        "idShort": "Rows",
        "modelType": "SubmodelElementList",
        "items": entries,
        "itemTemplate": entries[0],
    }
    original = rows(SOURCE) if mandatory_items else rows(SOURCE, SECOND)
    if mandatory_items:
        shape.update(
            cardinality="[0..1]",
            qualifiers=[{"type": "SMT/Cardinality", "value": "ZeroToOne"}],
        )
        entries[0].update(
            cardinality="[1..*]",
            qualifiers=[{"type": "SMT/Cardinality", "value": "OneToMany"}],
        )
        original["description"] = SOURCE
    return field_delta(
        {"elements": [shape], "submodelId": "before", "kind": "Template"},
        {"metadata": {"submodelId": "after"}, "elements": {"Rows": submitted}},
        document("after", [] if omit else [rows(*delivered)]),
        source=document("before", [original]),
    )["differences"]


@pytest.mark.parametrize(
    ("submitted", "delivered"),
    [
        ({}, [TARGET, JOINED]),
        ({"items": []}, []),
        ({"items": [{"sourceItem": 1}]}, [JOINED]),
        ({"items": [{"sourceItem": 1}, {"sourceItem": 0}]}, [JOINED, TARGET]),
        (
            {"items": [{"sourceItem": 1}, {"sourceItem": "new"}, {"sourceItem": 0}]},
            [JOINED, TARGET, TARGET],
        ),
    ],
)
def test_note_plan_tracks_retained_rows_and_order(submitted, delivered):
    assert audit_rows(submitted, delivered) == []


def test_note_plan_keeps_checking_cleared_list_when_the_container_is_required():
    assert "model.Rows (missing)" in audit_rows({"items": []}, [], omit=True)


def test_note_plan_excludes_a_deliberately_omitted_optional_list():
    assert audit_rows({"items": []}, [], omit=True, mandatory_items=True) == []
    assert audit_rows({"items": []}, [], mandatory_items=True) == [
        "model.Rows (cleared optional list)"
    ]


def test_note_plan_retains_unsubmitted_list_members_and_their_notes():
    issues = audit_rows({}, [TARGET])
    assert "model.Rows.count" in issues
    assert "model.Rows[1] (source description lines)" in issues


def test_note_plan_detects_content_at_the_wrong_position_after_a_move():
    form = {"items": [{"sourceItem": 1}, {"sourceItem": 0}]}
    assert audit_rows(form, [TARGET, JOINED]) == [
        "model.Rows[0] (source description lines)",
        "model.Rows[1] (source description lines)",
    ]
    assert audit_rows(form, [LOSS, TARGET]) == [
        "model.Rows[0] (source description lines)"
    ]


def test_note_plan_checks_a_new_row_against_the_first_prototype():
    form = {"items": [{}, {}, {"sourceItem": "new"}]}
    assert audit_rows(form, [TARGET, JOINED, TARGET]) == []
    assert audit_rows(form, [TARGET, JOINED, LOSS]) == [
        "model.Rows[2] (source description lines)"
    ]


def test_note_plan_checks_additional_named_occurrences():
    from scripts.classic_readback import field_delta

    def entry(name, description):
        return {"modelType": "Property", "idShort": name, "description": description}

    def document(identifier, entries):
        return {"submodels": [{"id": identifier, "submodelElements": entries}]}

    result = field_delta(
        {
            "elements": [entry("Label", SOURCE)],
            "submodelId": "before",
            "kind": "Template",
        },
        {
            "metadata": {"submodelId": "after"},
            "elements": {"Label": {"occurrences": [{}]}},
        },
        document("after", [entry("Label", TARGET), entry("Label__01__", LOSS)]),
        source=document("before", [entry("Label", SOURCE)]),
    )
    assert result["differences"] == ["model.Label__01__ (source description lines)"]


def test_note_plan_respects_deliberate_choice_but_reports_missing_selection():
    from scripts.classic_readback import field_delta

    def entry(name, description):
        return {
            "modelType": "Property",
            "idShort": name,
            "description": description,
            "value": "yes",
        }

    alternatives = [entry("Left", SOURCE), entry("Right", SECOND)]
    schema = {
        "elements": [dict(x, eitherOr="Choice") for x in alternatives],
        "submodelId": "before",
        "kind": "Template",
    }
    form = {"metadata": {"submodelId": "after"}, "elements": {"Left": {"value": "yes"}}}
    source = {"submodels": [{"id": "before", "submodelElements": alternatives}]}

    def differences(items):
        return field_delta(
            schema,
            form,
            {"submodels": [{"id": "after", "submodelElements": items}]},
            source=source,
        )["differences"]

    assert differences([entry("Left", TARGET)]) == []
    assert "model.Left (source description lines)" in differences([entry("Left", LOSS)])
    assert "model (SMT/EitherOr Choice)" in differences(
        [entry("Left", TARGET), entry("Right", JOINED)]
    )
