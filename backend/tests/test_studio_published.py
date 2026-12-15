"""Synthetic authoring data for each installed plan, independent of the UI."""

from __future__ import annotations

import base64
import hashlib
import json
from copy import deepcopy
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import delivery, handoff, published
from app.services.studio.models import RESOURCES, catalogue, nodes, template_checks
from app.services.studio.safety import StudioError
from scripts.build_studio_catalogue import UPSTREAM

MEASUREMENT = "02029-1@1.0.2"
DPP = "02099-1@1.0.2"
RUN = "02031-2@1.0"
GUIDES = sorted(published.summaries())
SAMPLES = {
    "xs:string": "Synthetic test",
    "xs:date": "2026-03-16",
    "xs:dateTime": "2026-03-16T08:30:00+00:00",
    "xs:time": "08:30:00",
    "xs:boolean": "false",
    "xs:duration": "PT1H",
    "xs:gYear": "2026",
    "xs:anyURI": "https://example.org/data",
    "xs:double": "1.5",
    "xs:float": "1.5",
    "xs:decimal": "1.5",
}


def fill(field: dict, ordinal: int = 1) -> dict:
    item = deepcopy(field["element"])
    kind = item["modelType"]
    if "stem" in field and (item["idShort"].endswith("__") or ordinal > 1):
        item["idShort"] = field["stem"] + str(ordinal).zfill(field["digits"])
    if kind in published.CHILDREN:
        members = [
            fill(child, i + 1)
            for child in field["children"]
            for i in range(max(1, child["minimum"]))
        ]
        if members:
            item[published.CHILDREN[kind]] = members
    elif kind == "File":
        item["value"] = (
            "https://raw.githubusercontent.com/admin-shell-io/submodel-templates/"
            + UPSTREAM
            + "/LICENSE.txt"
        )
        item["contentType"] = "text/plain"
    elif kind == "MultiLanguageProperty":
        item["value"] = [{"language": "en", "text": "Test"}]
    elif kind == "Range":
        item["min"], item["max"] = "1.5", "2.5"
    else:
        assert kind == "Property"
        item["value"] = (field.get("choices") or [SAMPLES.get(item["valueType"], "1")])[
            0
        ]
        for pair in field.get("valuePairs", []):
            if pair["value"] == item["value"]:
                item["valueId"] = deepcopy(pair["valueId"])
    return item


def product(code: str, fmt: str = "aasx-json") -> dict:
    guide = published.guide(code)
    sm = fill(guide["root"])
    sm["id"] = "urn:example:submodel"
    env = {
        "assetAdministrationShells": [
            {
                "modelType": "AssetAdministrationShell",
                "id": "urn:example:shell",
                "idShort": "Product",
                "assetInformation": {
                    "assetKind": "Instance",
                    "globalAssetId": "urn:example:asset",
                },
                "submodels": [
                    {
                        "type": "ModelReference",
                        "keys": [{"type": "Submodel", "value": sm["id"]}],
                    }
                ],
            }
        ],
        "submodels": [sm],
    }
    if guide["conceptDescriptions"]:
        env["conceptDescriptions"] = deepcopy(guide["conceptDescriptions"])
    return {
        "environment": env,
        "buyer": {
            "schemaVersion": 1,
            "name": "Strict reader",
            "version": "1",
            "target": "3.1",
            "languages": [],
            "template": "any",
            "format": fmt,
            "require": ["definitions", "reader"],
        },
    }


def test_only_selected_guides_ship_for_each_client():
    client = TestClient(app)
    path = "/api/studio/templates"
    assert set(client.get(path).json()) == {"02006", "02003", "02004"}
    v2 = client.get(path + "?guides=v2")
    assert set(v2.json()) == set(catalogue())
    current = client.get(path + "?guides=v3")
    assert len(current.content) - len(v2.content) < 150_000
    assert len(GUIDES) == 12
    assert set(current.json()) == set(catalogue()) | set(GUIDES)
    assert client.get(path + "?guides=bogus").status_code == 422
    for name in ("index.json", "02099-1", "02002@0.0.0", "index%2F..%2Findex.json"):
        assert client.get("/api/studio/guides/" + name).status_code == 404


@pytest.mark.parametrize("code", GUIDES)
def test_guide_matches_one_published_file_and_contains_no_example_data(code):
    entry = published.summaries()[code]
    assert "plan" not in entry and "environment" not in entry
    assert entry["key"] == code == entry["number"] + "@" + entry["version"]
    assert entry["commit"] == UPSTREAM
    manifest = json.loads((RESOURCES / "idta-catalogue.json").read_bytes())
    matches = [
        f
        for line in manifest["entries"]
        if line["status"] == "published" and line["number"] == entry["number"]
        for release in line["releases"]
        if release["version"] == entry["version"]
        for f in release["files"]
        if entry["source"] == release["path"] + "/" + f["name"]
    ]
    assert len(matches) == 1
    assert not matches[0]["sample"] and matches[0]["sha256"] == entry["sha256"]
    result = TestClient(app).get("/api/studio/guides/" + quote(code))
    assert result.status_code == 200
    assert hashlib.sha256(result.content).hexdigest() == entry["planSha256"]
    plan = result.json()
    assert plan == published.guide(code)
    assert plan["root"]["element"]["semanticId"] == entry["reference"]
    for _, row in nodes(plan["root"]):
        assert not row.keys() & {
            "value",
            "valueId",
            "contentType",
            "min",
            "max",
            "qualifiers",
        }


def test_mismatched_installed_guide_is_rejected(monkeypatch, tmp_path):
    import gzip

    monkeypatch.setattr(published, "DIRECTORY", tmp_path)
    (tmp_path / (MEASUREMENT + ".json.gz")).write_bytes(gzip.compress(b"{}"))
    published.plan_bytes.cache_clear()
    with pytest.raises(StudioError, match="does not match"):
        published.plan_bytes(MEASUREMENT)


@pytest.mark.parametrize("code", GUIDES)
@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_full_example_reopens_with_exact_receipt_and_independent_reader(code, fmt):
    payload = product(code, fmt)
    result, data = delivery.review(payload, set())
    assert result["ready"] and result["roundtrip"] and data, result["issues"][:4]
    assert result["reader"]["status"] == "passed"
    meta = published.summaries()[code]
    assert result["templates"] == [meta["number"]]
    assert result["templateSources"] == [
        {
            "submodel": 0,
            **{
                k: meta[k]
                for k in ("number", "title", "version", "semanticId", "sha256")
            },
        }
    ]
    package = handoff.deliver(dict(payload, expectedSha256=result["sha256"]), set())
    reopened = handoff.open_delivery(base64.b64decode(package["data"]))
    assert reopened["environment"] == payload["environment"]
    assert reopened["source"]["sha256"] == hashlib.sha256(data).hexdigest()


def test_a_required_value_must_be_in_its_declared_scope():
    env = product(MEASUREMENT)["environment"]
    members = env["submodels"][0]["submodelElements"]
    group = next(row for row in members if row["idShort"] == "MeasuredValue")
    value = next(row for row in group["value"] if row["idShort"] == "Value")
    group["value"].remove(value)
    members.append(value)
    assert any("Add Value" in issue["message"] for issue in template_checks(env))
    group["value"].append(members.pop())
    value["valueType"] = "xs:boolean"
    assert any("Check the type" in issue["message"] for issue in template_checks(env))


def test_repeated_groups_checked_individually_and_vendor_fields_preserved():
    env = product(RUN)["environment"]
    rows = env["submodels"][0]["submodelElements"]
    first = next(row for row in rows if row["idShort"] == "Run01")
    second = deepcopy(first)
    second["idShort"] = "Run02"
    rows.extend(
        [
            {"modelType": "Property", "idShort": "RunNote", "valueType": "xs:string"},
            second,
        ]
    )
    assert not template_checks(env)
    second.pop("value")
    issues = template_checks(env)
    assert len(issues) == 1 and "RunResult" in issues[0]["message"]
    assert f"submodelElements[{len(rows) - 1}]" in issues[0]["path"]


def test_invalid_choice_and_inconsistent_identifier_block_delivery():
    payload = product(DPP)
    rows = payload["environment"]["submodels"][0]["submodelElements"]
    choice = next(row for row in rows if row["idShort"] == "granularity")
    for value, error in (("bad", "listed value"), ("Item", "coded value reference")):
        choice["value"] = value
        result, data = delivery.review(payload, set())
        assert not result["ready"] and not data
        assert any(error in issue["message"] for issue in result["issues"])


def test_installed_source_ids_are_reserved_and_strict_definitions_must_match():
    payload = product(DPP)
    env = payload["environment"]
    sm = env["submodels"][0]
    sm["id"] = published.summaries()[DPP]["sourceId"]
    env["assetAdministrationShells"][0]["submodels"][0]["keys"][0]["value"] = sm["id"]
    env["conceptDescriptions"].pop()
    result, _ = delivery.review(payload, set())
    assert not result["ready"]
    assert any("template" in issue["message"].lower() for issue in result["issues"])
    assert any("missing or changed" in issue["message"] for issue in result["issues"])


def test_value_reference_pairs_are_a_set_but_integrity_of_each_pair_is_required():
    a, b = (
        {"value": "a", "valueId": {"keys": [{"value": "A"}]}},
        {"value": "b", "valueId": {"keys": [{"value": "B"}]}},
    )

    def view(*rows):
        return delivery._comparison_view({"valueReferencePairs": list(rows)})

    assert view(a, b) == view(b, a)
    assert view(a, b) != view(a)
    assert view(a, b) != view(a, a, b)
    assert view(a, b) != view(dict(a, value="x"), b)
    assert view(a, b) != view(
        dict(a, valueId=b["valueId"]), dict(b, valueId=a["valueId"])
    )
    assert delivery._comparison_view({"keys": [a, b]}) != delivery._comparison_view(
        {"keys": [b, a]}
    )


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("Value", "0", "0.0"),
        ("MeasurementTimestamp", "2026-03-16T08:30:00Z", "+00:00"),
    ],
)
def test_numeric_and_timestamp_reader_differences_are_actionable_and_still_block(
    name, value, message
):
    payload = product(MEASUREMENT)
    _, row = next(
        (path, r)
        for path, r in nodes(payload["environment"])
        if r.get("idShort") == name
    )
    row["value"] = value
    result, data = delivery.review(payload, set())
    assert (
        result["reader"]["status"] == "different" and not data and not result["ready"]
    )
    assert row["value"] == value
    assert any(
        message in i["message"] and i["severity"] == "error" for i in result["issues"]
    )


def test_wrong_release_declaration_and_invalid_list_members_block_review():
    model = product("02031-1@1.0")["environment"]
    model["submodels"][0]["administration"]["templateId"] = "urn:example:different"
    assert any("declared template ID" in i["message"] for i in template_checks(model))
    model = product(DPP)["environment"]
    spec = next(
        row
        for _, row in nodes(model)
        if row.get("idShort") == "contentSpecificationIds"
    )
    spec["value"][0].pop("value")
    assert any("Enter list item" in i["message"] for i in template_checks(model))
    spec["value"][0]["valueType"] = "xs:boolean"
    assert any("Check the type" in i["message"] for i in template_checks(model))


@pytest.mark.parametrize(
    ("code", "name", "expected"),
    [
        ("02046@1.0.2", "WorkstationConfigurationRecords", True),
        (DPP, "contentSpecificationIds", False),
    ],
)
def test_list_ordering_compares_effective_flags_without_mutating_the_import(
    code, name, expected
):
    payload = product(code)
    row = next(r for _, r in nodes(payload["environment"]) if r.get("idShort") == name)
    assert row["orderRelevant"] is expected
    row["orderRelevant"] = not expected
    result, data = delivery.review(payload, set())
    assert not result["ready"] and not data
    assert any("orderRelevant" in i["message"] for i in result["issues"])
    row.pop("orderRelevant")
    result, data = delivery.review(payload, set())
    assert result["ready"] is expected
    assert bool(data) is expected
    assert "orderRelevant" not in row
