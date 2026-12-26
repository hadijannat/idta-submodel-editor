"""Offline release records and end-to-end contracts for both guided 1.0.1 pins."""

from __future__ import annotations

import base64
import hashlib
import json
from collections import Counter
from copy import deepcopy
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import delivery, model_sources, models, reader
from app.services.studio.models import catalogue, nodes
from scripts.build_studio_catalogue import UPSTREAM, release_table


@pytest.fixture
def client():
    return TestClient(app)


def test_every_current_published_release_has_a_guide_for_its_exact_bytes(client):
    entries = client.get("/api/studio/catalogue").json()["entries"]
    guides = client.get("/api/studio/templates?guides=v6").json()
    current = [e for e in entries if e["status"] == "published"]
    assert len(current) == 75
    assert len(guides) == 77
    matched = set()
    for entry in current:
        release = entry["releases"][0]
        hashes = {f["sha256"] for f in release["files"] if not f["sample"]}
        found = {
            key
            for key, g in guides.items()
            if g["number"] == entry["number"]
            and g["version"] == release["version"]
            and g["sha256"] in hashes
        }
        assert len(found) == (2 if entry["number"] == "02001" else 1), entry["name"]
        assert not matched.intersection(found)
        matched.update(found)
    assert set(guides) - matched == {"02004"}
    assert guides["02004"]["version"] == "2.0.3"


def test_manifest_covers_parts_history_and_exact_guided_sources(client):
    response = client.get("/api/studio/catalogue")
    assert response.status_code == 200 and len(response.content) < 400_000
    manifest = response.json()
    assert manifest["commit"] == UPSTREAM
    lines = manifest["entries"]
    assert Counter(entry["status"] for entry in lines) == {
        "published": 75,
        "deprecated": 9,
    }
    assert len({(e["status"], e["name"]) for e in lines}) == 78
    assert len({e["name"] for e in lines if e["number"] == "02011"}) == 2
    assert any(e["number"] == "02099-1" for e in lines)
    assert sum(e["number"].startswith("02035-") for e in lines) == 7
    folders = set()
    formats = Counter()
    pins = Counter()
    for entry in lines:
        assert entry["releases"]
        versions = [tuple(map(int, r["version"].split("."))) for r in entry["releases"]]
        assert versions == sorted(set(versions), reverse=True)
        assert len({v[:2] for v in versions}) == 1
        for release in entry["releases"]:
            folder = release["path"]
            assert folder not in folders
            folders.add(folder)
            assert folder == "/".join(
                [
                    entry["status"],
                    entry["name"].replace("~", "/"),
                    release["version"].replace(".", "/"),
                ]
            )
            files = release["files"]
            assert release["primary"] in {f["name"] for f in files}
            assert release["checks"]["transfer"] in {
                "blocked",
                "reopened",
                "ineligible",
            }
            assert bool(release["checks"]["blockers"]) == (
                release["checks"]["transfer"] == "blocked"
            )
            if release["checks"]["transfer"] == "reopened":
                assert release["checks"]["exported"]
            for f in files:
                assert 0 < f["bytes"] and len(bytes.fromhex(f["sha256"])) == 32
                assert PurePosixPath(f["name"]).name == f["name"]
                formats[PurePosixPath(f["name"]).suffix.lower()] += 1
            pin = catalogue().get(entry["number"])
            if (
                pin
                and pin["version"] == release["version"]
                and entry["status"] == "published"
            ):
                assert any(
                    f["opens"] and not f["sample"] and f["sha256"] == pin["sha256"]
                    for f in files
                )
                assert pin["semanticId"] == release["checks"]["semanticId"]
                pins[pin["number"]] += 1
    assert len(folders) == 235
    assert formats == {".json": 344, ".aasx": 394}
    assert pins == {code: 1 for code in catalogue()}


def test_release_table_does_not_merge_part_numbers_or_versions():
    sample = b"""
| Published | IDTA 02011 | [BOM (Version 1.1.4)](https://github.com/admin-shell-io/submodel-templates/tree/main/published/BOM/1/1/4) | 1 | 1 | 4 |
| Published | IDTA 02011 | [IEC (Version 1.0.3)](https://github.com/admin-shell-io/submodel-templates/tree/main/published/BOM/Part%20IEC/1/0/3) | 1 | 0 | 3 |
"""
    assert release_table(sample) == {
        "published/BOM/1/1/4": ("02011", "BOM"),
        "published/BOM/Part IEC/1/0/3": ("02011", "IEC"),
    }


def product(number: str, *requirements: str) -> dict:
    obj = deepcopy(catalogue()[number]["environment"])
    sub = obj["submodels"][0]
    sub["kind"] = "Instance"
    sub["id"] = "urn:example:sub:" + number
    obj["assetAdministrationShells"] = [
        {
            "modelType": "AssetAdministrationShell",
            "id": "urn:example:product",
            "assetInformation": {
                "assetKind": "Instance",
                "globalAssetId": "urn:example:asset",
            },
            "submodels": [
                {
                    "type": "ModelReference",
                    "keys": [{"type": "Submodel", "value": sub["id"]}],
                }
            ],
        }
    ]
    for _, node in nodes(sub):
        node.pop("qualifiers", None)
        if (
            node["modelType"] in {"Property", "MultiLanguageProperty"}
            and node["idShort"] != "key"
        ):
            node.pop("value", None)
    if number == "02066":
        units = iter(("NUM", "KiloGM", "M2", "M", "L", "M3"))
        for group in sub["submodelElements"]:
            _, current, comment = group["value"]
            current["value"] = (
                "PT1H30M" if current["valueType"] == "xs:duration" else "0"
            )
            if current["valueType"] == "xs:decimal":
                current["supplementalSemanticIds"] = [
                    {
                        "type": "ExternalReference",
                        "keys": [
                            {
                                "type": "GlobalReference",
                                "value": "http://qudt.org/vocab/unit/" + next(units),
                            }
                        ],
                    }
                ]
            comment["value"] = [{"language": "de", "text": "Schicht 2"}]
        sub["submodelElements"][0]["value"][1]["value"] = "P0D"
    else:
        props = sub["submodelElements"][0]["value"]
        next(f for f in props if f["idShort"] == "MaterialNumber")["value"] = "000704"
    return dict(
        environment=obj,
        files=[],
        buyer=dict(
            schemaVersion=1,
            name="Review",
            version="1",
            template="any",
            target="3.1",
            format="aasx-json",
            languages=[],
            require=list(requirements),
        ),
    )


def review(client, payload):
    response = client.post("/api/studio/review", json=payload)
    assert response.status_code == 200, response.text[:300]
    return response.json()


@pytest.mark.parametrize(
    "number,rule", [("02034", "materials"), ("02066", "manufacturing")]
)
@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_accepts_complete_guides_with_strict_buyer_zip(client, number, rule, fmt):
    payload = product(number, rule, "reader", "definitions")
    payload["buyer"]["format"] = fmt
    result = review(client, payload)
    assert result["ready"] and result["roundtrip"], result["issues"][:4]
    assert result["reader"]["status"] == "passed"
    assert result["templates"] == [number]
    assert result["templateSources"][0]["sha256"] == catalogue()[number]["sha256"]
    assert (
        result["sha256"] == hashlib.sha256(base64.b64decode(result["data"])).hexdigest()
    )
    archive = client.post(
        "/api/studio/review?kind=delivery",
        json=dict(payload, expectedSha256=result["sha256"]),
    )
    assert archive.status_code == 200, archive.text[:160]
    raw = base64.b64decode(archive.json()["data"])
    opened = client.post(
        "/api/studio/open?purpose=delivery", files={"file": ("sample.zip", raw)}
    )
    assert opened.status_code == 200, opened.text[:180]
    assert opened.json()["environment"] == payload["environment"]
    assert opened.json()["delivery"]["buyer"] == payload["buyer"]
    with ZipFile(BytesIO(raw)) as package:
        receipt = json.loads(package.read("checks.json"))["report"]
        text = package.read("Review.txt").decode()
    for report in (result, receipt, opened.json()["source"]):
        assert report["materialIdDifferences"] == (
            MATERIAL_ID_DIFFERENCES if number == "02034" else []
        )
    assert ("IDTA 02034" in text) == (number == "02034")
    if number == "02034":
        for row in MATERIAL_ID_DIFFERENCES:
            assert f"Template 1.0.1   {row['template']}\n" in text
            assert f"PDF   {row['pdf']}\n" in text


@pytest.mark.parametrize(
    "number,rule", [("02034", "materials"), ("02066", "manufacturing")]
)
def test_unpopulated_is_advisory_unless_buyer_requires_data(client, number, rule):
    payload = product(number)
    sm = payload["environment"]["submodels"][0]
    if number == "02034":
        del sm["submodelElements"][0]["value"]
    else:
        del sm["submodelElements"]
    result = review(client, payload)
    assert result["ready"], result["issues"][:2]
    assert any(
        x["severity"] == "warning" and x["group"] == "template"
        for x in result["issues"]
    )
    payload["buyer"]["require"] = [rule]
    result = review(client, payload)
    assert not result["ready"] and "data" not in result
    assert any(
        x["group"] == "buyer" and x["path"] == "submodels[0]" for x in result["issues"]
    )
    if number == "02034":
        del sm["submodelElements"]
        assert any(
            x["path"].endswith("MaterialSystemProperties") and x["severity"] == "error"
            for x in review(client, payload)["issues"]
        )


def test_material_root_keeps_required_name(client):
    payload = product("02034")
    payload["environment"]["submodels"][0]["idShort"] = "Misnamed"
    result = review(client, payload)
    assert not result["ready"] and "data" not in result
    assert any(
        item["group"] == "template" and item["path"] == "submodels[0].idShort"
        for item in result["issues"]
    )


def test_unrelated_values_do_not_satisfy_material_request(client):
    payload = product("02034", "materials", "manufacturing")
    sm = payload["environment"]["submodels"][0]
    group = sm["submodelElements"][0]
    for el in group["value"]:
        el.pop("value", None)
    group["value"].append(
        {
            "modelType": "Property",
            "idShort": "Other",
            "valueType": "xs:string",
            "value": "0",
        }
    )
    result = review(client, payload)
    assert not result["ready"]
    assert {x["path"] for x in result["issues"] if x["group"] == "buyer"} == {
        "02066",
        "submodels[0]",
    }


@pytest.mark.parametrize(
    "variable,field,bad,reason",
    [
        ("ActualProductionTime", "key", "PQ", "template"),
        ("ActualProductionTime", "currentValue", "90 minutes", "model"),
        ("ProducedQuantity", "currentValue", "12,5", "model"),
        ("ProducedQuantity", "comment", [{"language": "en", "text": "  "}], "template"),
        ("ProducedQuantity", "key", None, "template"),
    ],
)
def test_variable_errors_do_not_get_repaired_silently(
    client, variable, field, bad, reason
):
    payload = product("02066", "manufacturing")
    groups = payload["environment"]["submodels"][0]["submodelElements"]
    members = next(g for g in groups if g["idShort"] == variable)["value"]
    item = next(f for f in members if f["idShort"] == field)
    if bad is None:
        members.remove(item)
    else:
        item["value"] = bad
    result = review(client, payload)
    assert not result["ready"] and "data" not in result
    errors = [x for x in result["issues"] if x["group"] == reason]
    assert errors, result["issues"][:2]
    if reason == "template":
        assert errors[0]["path"] == f"submodels[0].{variable}.{field}"
    if bad == "PQ":
        assert "APT" in errors[0]["message"]


@pytest.mark.parametrize("fmt", ["json", "xml", "aasx-json", "aasx-xml"])
def test_duration_precision_belongs_to_the_template_even_without_reader(client, fmt):
    payload = product("02066", "manufacturing")
    payload["buyer"]["format"] = fmt
    current = payload["environment"]["submodels"][0]["submodelElements"][0]["value"][1]
    current["value"] = "PT0.123456789012S"
    assert review(client, payload)["ready"]
    current["value"] = "PT0.1234567890123S"
    refused = review(client, payload)
    assert not refused["ready"] and "data" not in refused
    assert any(
        i["group"] == "template"
        and i["path"] == "submodels[0].ActualPersonnelWorkTime.currentValue"
        and "12 fractional digits" in i["message"]
        for i in refused["issues"]
    )


@pytest.mark.parametrize("original", ["PT0S", "PT60M"])
def test_strict_reader_blocks_and_locates_changed_duration(client, original):
    payload = product("02066", "manufacturing", "reader")
    current = payload["environment"]["submodels"][0]["submodelElements"][0]["value"][1]
    current["value"] = original
    report = review(client, payload)
    assert not report["ready"] and report["roundtrip"] and "data" not in report
    path = "environment.submodels[0].submodelElements[0].value[1].value"
    assert report["reader"]["firstDifference"] == path
    assert any(
        i["path"] == path and "P0D" in i["message"] and "PT1H" in i["message"]
        for i in report["issues"]
    )


@pytest.mark.parametrize(
    "variable,field,value",
    [
        ("ActualProductionTime", "key", "PQ"),
        ("ActualPersonnelWorkTime", "currentValue", "PT0S"),
        ("ActualPersonnelWorkTime", "currentValue", "PT60M"),
        ("ActualProductionTime", "currentValue", "PT0S"),
        ("ActualProductionTime", "currentValue", "PT60M"),
    ],
)
def test_rejected_review_leaves_supplier_input_unchanged(variable, field, value):
    payload = product("02066", "manufacturing", "reader")
    groups = payload["environment"]["submodels"][0]["submodelElements"]
    group = next(g for g in groups if g["idShort"] == variable)
    member = next(m for m in group["value"] if m["idShort"] == field)
    member["value"] = value
    original = deepcopy(payload)

    # Pass the same object to the service. An HTTP round trip would give it a copy.
    report, data = delivery.review(payload, set())

    assert not report["ready"] and data is None and "data" not in report
    reason = "template" if field == "key" else "buyer"
    assert any(
        i["group"] == reason and i["severity"] == "error" for i in report["issues"]
    )
    assert payload == original


def test_reader_diagnostics_use_the_supplier_order_after_set_comparison():
    first = {"id": "urn:z", "idShort": "Z"}
    second = {"id": "urn:a", "idShort": "A"}
    source = {"submodels": [first, second]}
    observed = {"submodels": [dict(second), first]}
    assert reader.source_difference(source, observed) is None
    observed["submodels"][0]["idShort"] = "Updated"
    assert (
        reader.source_difference(source, observed) == "environment.submodels[1].idShort"
    )


MATERIAL_BASE = "https://admin-shell.io/idta/BackendSpecificMaterialInformation"
UNIT = f"{MATERIAL_BASE}/MaterialSystemProperties/BaseUnitOfMeasure/1/0"
INDUSTRY = f"{MATERIAL_BASE}/MaterialSystemProperties/Industry/1/0"
MATERIAL_ID_DIFFERENCES = [
    {
        "element": "BackendSpecificMaterialInformation",
        "template": f"{MATERIAL_BASE}/1/0",
        "pdf": f"{MATERIAL_BASE}/1/0/",
    },
    {"element": "BaseUnitOfMeasure", "template": UNIT[1:], "pdf": UNIT},
    {"element": "Industry", "template": INDUSTRY * 2, "pdf": INDUSTRY},
]


def test_mapping_note_only_covers_present_references_and_is_not_an_alias(client):
    payload = product("02034")
    sm = payload["environment"]["submodels"][0]
    group = sm["submodelElements"][0]
    fields = {child["idShort"]: child for child in group["value"]}
    del fields["Industry"]
    group["value"] = list(fields.values())
    result = review(client, payload)
    assert (
        result["ready"]
        and result["materialIdDifferences"] == MATERIAL_ID_DIFFERENCES[:2]
    )

    fields["BaseUnitOfMeasure"]["semanticId"]["keys"][0]["value"] = UNIT
    result = review(client, payload)
    assert (
        not result["ready"]
        and result["materialIdDifferences"] == MATERIAL_ID_DIFFERENCES[:1]
    )
    assert any(
        item["severity"] == "error" and item["path"].endswith(".BaseUnitOfMeasure")
        for item in result["issues"]
    )

    sm["semanticId"]["keys"][0]["value"] = MATERIAL_BASE + "/1/0/"
    assert review(client, payload)["materialIdDifferences"] == []


def test_mapping_note_ignores_nested_extensions_and_wrong_collection(client):
    payload = product("02034")
    sm = payload["environment"]["submodels"][0]
    group = sm["submodelElements"][0]
    extension = deepcopy(group)
    extension["idShort"] = "ManufacturerExtension"
    sm["submodelElements"].append(extension)
    group["value"] = [c for c in group["value"] if c["idShort"] == "MaterialNumber"]
    assert (
        review(client, payload)["materialIdDifferences"] == MATERIAL_ID_DIFFERENCES[:1]
    )

    group["value"] = deepcopy(extension["value"])
    group["semanticId"]["keys"][0]["value"] = "urn:example:different"
    result = review(client, payload)
    assert (
        not result["ready"]
        and result["materialIdDifferences"] == MATERIAL_ID_DIFFERENCES[:1]
    )


def test_mixed_batch_manifest_keeps_material_ids_with_their_own_product(client):
    material = product("02034", "materials")
    process = product("02066", "manufacturing")
    shell = process["environment"]["assetAdministrationShells"][0]
    shell["id"] = "urn:example:machine"
    shell["assetInformation"]["globalAssetId"] = "urn:example:line"
    response = client.post(
        "/api/studio/review?kind=batch", json={"rows": [process, material]}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    with ZipFile(BytesIO(base64.b64decode(body["data"]))) as package:
        rows = json.loads(package.read("manifest.json"))["products"]
        assert rows == body["products"]
        for row, number, ids in zip(
            rows, ["02066", "02034"], [[], MATERIAL_ID_DIFFERENCES], strict=True
        ):
            report = row["report"]
            assert report["templates"] == [number]
            assert report["materialIdDifferences"] == ids
            assert (
                hashlib.sha256(package.read(row["file"])).hexdigest()
                == report["sha256"]
            )


def test_field_type_and_semantic_identity_remain_strict(client):
    payload = product("02066")
    groups = payload["environment"]["submodels"][0]["submodelElements"]
    groups[0]["value"][1]["valueType"] = "xs:string"
    groups[1]["semanticId"]["keys"][0]["value"] = "urn:example:wrong"
    issues = review(client, payload)["issues"]
    assert {i["path"] for i in issues if i["group"] == "template"} >= {
        "submodels[0].ActualPersonnelWorkTime.currentValue",
        "submodels[0].ActualUnitProcessingTime",
    }


@pytest.mark.parametrize("filled_index", [0, 1, None])
def test_buyer_uses_each_material_occurrence_in_supplier_order(client, filled_index):
    payload = product("02034", "materials", "definitions")
    obj = payload["environment"]
    shell = obj["assetAdministrationShells"][0]
    second = deepcopy(obj["submodels"][0])
    second["id"] = "urn:example:sub:second"
    obj["submodels"].append(second)
    link = deepcopy(shell["submodels"][0])
    link["keys"][0]["value"] = second["id"]
    shell["submodels"].append(link)
    for index, submodel in enumerate(obj["submodels"]):
        if index != filled_index:
            del submodel["submodelElements"][0]["value"]
    result = review(client, payload)
    assert result["templates"] == ["02034", "02034"]
    assert [row["submodel"] for row in result["templateSources"]] == [0, 1]
    assert result["ready"] is (filled_index is not None), result["issues"]
    assert [row["path"] for row in result["issues"] if row["group"] == "buyer"] == (
        ["submodels[0]"] if filled_index is None else []
    )
    obj["conceptDescriptions"].pop()
    invalid = review(client, payload)
    assert not invalid["ready"]
    assert sum(i["path"] == "definitions" for i in invalid["issues"]) == 1


def test_a_strict_review_resolves_each_occurrence_once_without_editing_input():
    payload = product("02034", "materials", "definitions", "reader")
    source = deepcopy(payload)
    # The cache counts every index lookup, whichever module made it.
    model_sources._guide_index()
    before = model_sources._guide_index.cache_info()
    report, data = delivery.review(payload, set())
    after = model_sources._guide_index.cache_info()
    assert report["ready"] and data
    assert after.misses == before.misses
    assert after.hits - before.hits == len(source["environment"]["submodels"])
    assert payload == source


def test_resolving_a_known_source_does_not_rebuild_the_quick_start_catalogue(
    monkeypatch,
):
    # The release check may build the index once. Looking up individual
    # candidates after that should not enumerate every quick start again.
    entry = catalogue()["02004"]
    handover = entry["environment"]["submodels"][0]
    assert models.template_of(handover) == "02004"

    def unexpected_catalogue():
        pytest.fail("A warm lookup rebuilt the full quick-start catalogue")

    monkeypatch.setattr(model_sources, "catalogue", unexpected_catalogue)
    assert models.template_of(handover) == "02004"
    assert models.source_for("02004") == entry
    assert (
        models.definitions_for("02004") == entry["environment"]["conceptDescriptions"]
    )
    assert models.source_for("02004@2.0.4")["version"] == "2.0.4"


def test_replay_diagnoses_moved_passes_even_if_the_total_did_not_change():
    from scripts.build_studio_catalogue import drift_report

    releases = [
        {"version": v, "path": v, "checks": {"buyer": ok, "opens": True}}
        for v, ok in [("2.0.4", True), ("2.0.3", False)]
    ]
    catalogue = {"entries": [{"number": "02004", "releases": releases}]}
    original = json.dumps(catalogue).encode()
    for release in releases:
        release["checks"]["buyer"] = not release["checks"]["buyer"]
    report = drift_report(original, catalogue)
    assert "2 changed releases" in report
    assert "02004@2.0.4 (buyer)" in report
    assert "02004@2.0.3 (buyer)" in report
    assert "opens" not in report
    releases.pop()
    assert "02004@2.0.3 (removed)" in drift_report(original, catalogue)
