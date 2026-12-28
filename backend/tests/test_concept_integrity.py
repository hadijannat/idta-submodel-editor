# SPDX-License-Identifier: MPL-2.0
"""A dropped definition must never pass review, even with colliding IDs."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from app.dependencies import get_fetcher
from app.main import app
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from fastapi.testclient import TestClient
from scripts.build_studio_catalogue import probe

from tests.test_concept_inventory import definition, package


def source(xml: bool, issue: str) -> bytes:
    cd = definition("Original", "urn:test:concept")
    content = cd["embeddedDataSpecifications"][0]["dataSpecificationContent"]
    content["definition"][0]["text"] = "Review the original capacity before replacement"
    if issue == "name":
        content["preferredName"][0]["text"] = ""
    if issue == "symbol":
        content["symbol"] = ""
    if issue == "language":
        content["preferredName"].append({"language": "en", "text": "Replacement"})
    if issue == "choice":
        content["preferredName"].append({"language": "en", "text": "Replacement"})
        return package(definition("First"), cd, xml=xml)
    return package(cd, xml=xml)


@pytest.mark.parametrize(
    ("xml", "issue"),
    [
        (True, "name"),
        (True, "symbol"),
        (True, "language"),
        (False, "language"),
        (True, "choice"),
        (False, "choice"),
    ],
)
def test_changed_definition_allows_inspection_and_blocks_direct_export(xml, issue):
    raw = source(xml, issue)
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    assert schema.get("incompleteSource"), (xml, issue)
    position = 2 if issue == "choice" else 1
    assert any(f"position {position} " in w for w in schema["readWarnings"])
    form = {"elements": {"Pick": {"value": "A"}}}
    assert "source_incomplete" in {e.code for e in validate_form_data(schema, form)[0]}
    with pytest.raises(ValueError, match="concept description"):
        HydratorService().hydrate_to_json(raw, form)


@pytest.mark.parametrize("xml", [True, False])
def test_export_routes_require_a_source_that_preserves_concepts(xml, monkeypatch):
    raw = source(xml, "language")

    class Fetcher:
        async def fetch_template_aasx(self, path):
            return raw

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Fetcher)
    client = TestClient(app)
    schema = client.get("/api/editor/templates/pinned/schema").json()
    assert schema["incompleteSource"] and schema["elements"]
    assert "review the original capacity" not in str(schema["readWarnings"]).lower()
    body = {"elements": {"Pick": {"value": "A"}}}
    for fmt in ("json", "aasx", "aasx-xml"):
        result = client.post("/api/export/pinned", params={"format": fmt}, json=body)
        assert result.status_code == 422 and "source_incomplete" in result.text


@pytest.mark.asyncio
@pytest.mark.parametrize("xml", [True, False])
async def test_catalogue_distinguishes_inspection_from_a_faithful_export(xml):
    held = await probe(source(xml, "language"))
    assert held["schema"] and held["readWarnings"]
    assert not held["preserved"] and not held["exported"] and not held["reopened"]
    assert held["transfer"] == "ineligible"

    clean = await probe(source(xml, "good"))
    assert clean["schema"] and not clean["readWarnings"]
    assert clean["preserved"] and clean["exported"] and clean["reopened"]


@pytest.mark.parametrize("xml", [True, False])
def test_safe_duplicate_can_still_be_exported_once(xml):
    cd = definition("Good")
    raw = package(cd, cd, xml=xml)
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    assert not schema.get("incompleteSource")
    assert any("identical" in w for w in schema["readWarnings"])
    result = json.loads(HydratorService().hydrate_to_json(raw, {}))
    assert result["conceptDescriptions"] == [cd]


def test_simultaneous_losses_never_affect_another_source():
    def inspect(i):
        raw = source(i % 2 == 0, "language" if i % 3 == 0 else "good")
        return (
            ParserService().parse_aasx_to_ui_schema(raw).get("incompleteSource", False)
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(inspect, range(16))) == [i % 3 == 0 for i in range(16)]


def test_json_symbol_is_preserved_when_the_reader_can_represent_it():
    raw = source(False, "symbol")
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    assert not schema.get("incompleteSource")
    (cd,) = json.loads(HydratorService().hydrate_to_json(raw, {}))[
        "conceptDescriptions"
    ]
    assert (
        cd["embeddedDataSpecifications"][0]["dataSpecificationContent"]["symbol"] == ""
    )


def test_a_rejected_json_name_cannot_be_exported_either():
    with pytest.raises(ValueError):
        HydratorService().hydrate_to_json(source(False, "name"), {})


@pytest.mark.parametrize("xml", [True, False])
def test_the_warning_has_bounded_positions_and_no_private_text(xml):
    concepts = []
    for i in range(7):
        cd = definition("SensitiveName", f"urn:private:{i}")
        spec = cd["embeddedDataSpecifications"][0]["dataSpecificationContent"]
        spec["preferredName"].append({"language": "en", "text": "Replacement"})
        concepts.append(cd)
    raw = package(*concepts, xml=xml)
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    (issue,) = [w for w in schema["readWarnings"] if "concept description" in w]
    assert "1, 2, 3, 4, 5 and 2 more" in issue
    assert "SensitiveName" not in issue and "urn:private" not in issue
