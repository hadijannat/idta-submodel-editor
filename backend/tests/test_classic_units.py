# SPDX-License-Identifier: MPL-2.0
"""A retained IEC 61360 definition must still supply its unit in compatibility mode."""

import json

import pytest
from app.dependencies import get_fetcher
from app.main import app
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from fastapi.testclient import TestClient
from tests.test_concept_inventory import definition, package, ref


def _concept(kind="REAL_MEASURE", name="Capacity", **unit):
    concept = definition(name)
    spec = concept["embeddedDataSpecifications"][0]["dataSpecificationContent"]
    del spec["valueList"]
    spec.update(dataType=kind, **unit)
    return concept


@pytest.mark.parametrize("xml", [True, False])
@pytest.mark.parametrize(
    "kind",
    ["REAL_MEASURE", "INTEGER_MEASURE", "RATIONAL_MEASURE", "INTEGER_CURRENCY", "REAL_CURRENCY"],
)
def test_missing_unit_is_a_hold_even_when_the_reader_preserves_the_concept(xml, kind):
    raw = package(_concept(kind), xml=xml)
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    assert schema.get("incompleteSource")
    notice, = [v for v in schema["readWarnings"] if "AASc-3a-009" in v]
    assert "unit or unit ID" in notice and "Capacity" not in notice
    errors, _ = validate_form_data(schema, {"elements": {"Pick": {"value": "A"}}})
    assert "source_incomplete" in {e.code for e in errors}
    with pytest.raises(ValueError, match="AASc-3a-009"):
        HydratorService().hydrate_to_json(raw, {})


@pytest.mark.parametrize("xml", [True, False])
@pytest.mark.parametrize(
    "kind,unit",
    [
        ("REAL_MEASURE", {"unit": "%"}),
        ("REAL_MEASURE", {"unitId": ref("urn:test:unit")}),
        ("INTEGER_COUNT", {}),
        ("STRING", {}),
    ],
)
def test_units_references_and_unmeasured_properties_are_preserved(xml, kind, unit):
    concept = _concept(kind, **unit)
    raw = package(concept, xml=xml)
    assert not ParserService().parse_aasx_to_ui_schema(raw).get("incompleteSource")
    result = json.loads(HydratorService().hydrate_to_json(raw, {}))
    assert result["conceptDescriptions"] == [concept]


@pytest.mark.parametrize("xml", [True, False])
def test_export_checks_only_the_selected_definition(xml):
    good = _concept(name="Mass", unit="kg")
    raw = package(_concept(), good, xml=xml)
    parser = ParserService()
    initial = parser.parse_aasx_to_ui_schema(raw)
    assert not initial.get("incompleteSource")
    choice, = initial["conceptChoices"]
    for option in choice["options"]:
        keep = option["definition"] == good
        selection = {choice["key"]: option["sha256"]}
        form = {"metadata": {"conceptSelections": selection}}
        decoded = parser.parse_aasx_to_ui_schema(raw, concept_selections=selection)
        assert bool(decoded.get("incompleteSource")) is not keep
        if keep:
            result = json.loads(HydratorService().hydrate_to_json(raw, form))
            assert result["conceptDescriptions"] == [good]
        else:
            with pytest.raises(ValueError, match="AASc-3a-009"):
                HydratorService().hydrate_to_json(raw, form)


@pytest.mark.parametrize("xml", [True, False])
def test_all_formats_reject_partial_repairs_before_writing(xml, monkeypatch):
    raw = package(_concept(), xml=xml)

    class Fetcher:
        async def fetch_template_aasx(self, path):
            return raw

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Fetcher)
    client = TestClient(app)
    body = {"elements": {"Pick": {"value": "A"}}}
    for fmt in ("json", "json-3.1", "aasx", "aasx-json-3.1", "aasx-xml"):
        response = client.post("/api/export/pinned", params={"format": fmt}, json=body)
        assert response.status_code == 422 and "source_incomplete" in response.text
