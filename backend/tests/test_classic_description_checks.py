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
