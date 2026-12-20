# SPDX-License-Identifier: MPL-2.0
"""Only a matching catalogue archive can select an overlapping guide."""

import hashlib
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_fetcher, get_hydrator, get_parser
from app.main import create_application

from app.errors import APIError
from app.schemas.pcf import PCFValidateRequest
from app.services import template_profiles as tp
from app.services.export_validation import validate_export
from app.services.pcf import is_pcf_template, validate_pcf
from app.services.pdf_conformance import generate_conformance_summary


def h(b):
    return hashlib.sha256(b).hexdigest()


PCF, BAT3, BAT2, GENERAL, SHARED = b"pcf", b"bat-3", b"bat-2", b"handover", b"shared"


def entry(number, version, data, primary=True, sha=None, file=None):
    name = file or f"IDTA_{number}_{version}.aasx"
    release = {
        "version": version,
        "primary": name if primary else "other.aasx",
        "files": [{"sha256": sha or h(data), "name": name, "bytes": len(data)}],
    }
    return {"number": number, "releases": [release]}


@pytest.fixture(autouse=True)
def _clear_index():
    tp._index.cache_clear()
    yield
    tp._index.cache_clear()


@pytest.fixture
def catalogue(tmp_path, monkeypatch):
    def write(*entries):
        path = tmp_path / "catalogue.json"
        path.write_text(json.dumps({"entries": entries}))
        monkeypatch.setattr(tp, "CATALOGUE", path)
        tp._index.cache_clear()

    return write


def test_same_bytes_two_versions_of_one_guide_vs_unique(catalogue):
    catalogue(
        entry("02023", "1.0", PCF),
        entry("02023", "1.0.1", PCF),
        entry("02035-3", "1.0", BAT3),
    )
    assert tp.identify_template(PCF) == {
        "number": "02023",
        "versions": ["1.0", "1.0.1"],
        "sha256": h(PCF),
    }
    assert tp.identify_template(BAT3) == {
        "number": "02035-3",
        "versions": ["1.0"],
        "sha256": h(BAT3),
    }


def test_shared_semantic_ids_resolved_by_bytes_only(catalogue):
    catalogue(entry("02004", "1.0", GENERAL), entry("02035-2", "1.0", BAT2))
    assert tp.identify_template(GENERAL)["number"] == "02004"
    assert tp.identify_template(BAT2)["number"] == "02035-2"


def test_collision_across_distinct_guides_is_ambiguous(catalogue):
    catalogue(entry("02004", "1.0", SHARED), entry("02035-2", "1.0", SHARED))
    assert tp.identify_template(SHARED) is None


@pytest.mark.parametrize("bad", ["abc", h(PCF) + "0", h(PCF)[:-1]])
def test_wrong_length_digest_ignored(catalogue, bad):
    catalogue(entry("02023", "1.0", PCF, sha=bad))
    assert tp.identify_template(PCF) is None


def test_unknown_hash(catalogue):
    catalogue(entry("02023", "1.0", PCF))
    assert tp.identify_template(b"other") is None


def test_nonprimary_not_identified(catalogue):
    catalogue(entry("02023", "1.0", PCF, primary=False))
    assert tp.identify_template(PCF) is None


def test_spoofed_filename_does_not_identify(catalogue):
    spoof = b"IDTA_02023_1.0.aasx"
    catalogue(entry("02023", "1.0", PCF, file=spoof.decode()))
    assert tp.identify_template(spoof) is None


def test_length_must_agree(catalogue):
    record = entry("02035-3", "1.0", BAT3)
    record["releases"][0]["files"][0]["bytes"] += 1
    catalogue(record)
    assert tp.identify_template(BAT3) is None


def carbon(source):
    return {
        "idShort": "CarbonFootprint",
        "semanticId": "https://admin-shell.io/idta/CarbonFootprint/CarbonFootprint/1/0",
        "validationProfile": tp.identify_template(source),
        "elements": [],
    }


def test_empty_publication_date_blocks_general_and_unknown_but_not_part_3(catalogue):
    catalogue(entry("02023", "1.0", PCF), entry("02035-3", "1.0", BAT3))
    form = {
        "elements": {
            "PcfCO2eq": {"value": "10.5"},
            "ReferenceImpactUnitForCalculation": {"value": "kg"},
            "QuantityOfMeasureForCalculation": {"value": "1"},
            "LifeCyclePhases": {"items": [{"value": "A1"}]},
        }
    }
    battery = carbon(BAT3)
    assert not is_pcf_template(battery)
    errors, _ = validate_export(battery, form)
    assert not errors
    summary = generate_conformance_summary(battery, form)
    assert not any("02023" in c.name for c in summary.checks)
    for source in (PCF, BAT3 + b"altered"):
        general = carbon(source)
        assert is_pcf_template(general)
        with pytest.raises(APIError) as exc:
            validate_export(general, form, template_name="02035-3")
        assert [e["field"] for e in exc.value.detail["errors"]] == ["PublicationDate"]
        summary = generate_conformance_summary(general, form)
        assert any("02023" in c.name and c.status == "fail" for c in summary.checks)

    # The explicit /pcf/validate operation still validates 02023 even if an
    # untrusted caller includes a battery validationProfile in the schema.
    result = validate_pcf(PCFValidateRequest(template_schema=battery, form_data=form))
    assert not result.valid and [error.field for error in result.errors] == [
        "PublicationDate"
    ]
    form["elements"]["PublicationDate"] = {"value": "2024-01-15"}
    assert not validate_export(carbon(PCF), form)[0]


@pytest.mark.parametrize(
    "name", ["PerformanceClass", "WebLinkToPublicCarbonFootprintStudy"]
)
def test_profile_preserves_the_templates_mandatory_fields(catalogue, name):
    catalogue(entry("02035-3", "1.0", BAT3))
    battery = carbon(BAT3)
    battery["elements"] = [
        {"idShort": name, "modelType": "Property", "cardinality": "[1]"}
    ]
    with pytest.raises(APIError) as exc:
        validate_export(battery, {"elements": {}})
    assert name in str(exc.value.detail["errors"])


def assert_publication_date_error(response):
    assert response.status_code == 422, response.text
    errors = response.json()["detail"]["errors"]
    assert [e["field"] for e in errors] == ["PublicationDate"]


def test_http_routes_use_server_schema_and_block_missing_publication_date(catalogue):
    catalogue(entry("02023", "1.0", PCF), entry("02035-3", "1.0", BAT3))
    app = create_application()
    fetcher, hydrator, parser = MagicMock(), MagicMock(), MagicMock()
    fetcher.fetch_template_aasx = AsyncMock(return_value=PCF)
    parser.parse_aasx_to_ui_schema.side_effect = carbon
    app.dependency_overrides.update(
        {
            get_fetcher: lambda: fetcher,
            get_hydrator: lambda: hydrator,
            get_parser: lambda: parser,
        }
    )
    client = TestClient(app)
    battery_schema = carbon(BAT3)
    form = {
        "validationProfile": battery_schema["validationProfile"],
        "metadata": {"validationProfile": battery_schema["validationProfile"]},
        "elements": {
            "PcfCO2eq": {"value": "10.5"},
            "ReferenceImpactUnitForCalculation": {"value": "kg"},
            "QuantityOfMeasureForCalculation": {"value": "1"},
            "LifeCyclePhases": {"items": [{"value": "A1"}]},
        },
    }
    response = client.post(
        "/api/pcf/validate",
        json={"template_schema": battery_schema, "form_data": form},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["valid"] is False
    assert [e["field"] for e in body["errors"]] == ["PublicationDate"]

    response = client.post(
        "/api/conformance/check/form",
        json={
            "template_name": "02035-3",
            "template_status": "published",
            "format_name": "aasx",
            "form_data": form,
        },
    )
    assert_publication_date_error(response)

    response = client.post(
        "/api/export/02035-3",
        params={"format": "json"},
        json=form,
    )
    assert_publication_date_error(response)

    assert parser.parse_aasx_to_ui_schema.call_count == 2
    for call in parser.parse_aasx_to_ui_schema.call_args_list:
        assert call.args == (PCF,)
    hydrator.hydrate_submodel.assert_not_called()
    hydrator.hydrate_to_json.assert_not_called()
