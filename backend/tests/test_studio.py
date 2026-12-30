"""Supplier Studio contracts exercised through the stateless FastAPI boundary."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zlib
from copy import deepcopy
from importlib.metadata import PackageNotFoundError
from urllib.parse import quote
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image, ImageFile, PngImagePlugin

from app.main import app
from app.services.studio import delivery, reader
from app.services.studio.models import (
    IEC61360_ALIASES,
    IEC61360_ID,
    catalogue,
    legacy_iec_count,
    field,
    nodes,
    parse_model,
    verify_model,
)
from app.services.studio.package import Part, archive, pack, unpack
from app.services.studio.safety import StudioError, read_json
from app.services.studio.sources import source

OPEN = "/api/studio/open"
REVIEW = "/api/studio/review"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><rect height="2" width="2"/></svg>'


@pytest.fixture
def client():
    # The templates are pinned in the repository. No server, worker or network needed.
    return TestClient(app)


def unit(suffix: str = "01") -> dict:
    obj = deepcopy(catalogue()["02006"]["environment"])
    shell = obj["assetAdministrationShells"][0]
    sub = obj["submodels"][0]
    shell["id"] = f"urn:example:shell:{suffix}"
    shell["assetInformation"]["globalAssetId"] = f"urn:example:asset:{suffix}"
    sub["id"] = f"urn:example:submodel:{suffix}"
    shell["submodels"][0]["keys"][0]["value"] = sub["id"]
    sub["kind"] = "Instance"
    sub["submodelElements"].remove(field(sub, "Markings"))
    for _, item in nodes(sub):
        item.pop("qualifiers", None)
    for name, value in (("ManufacturerName", "Test"), ("CityName", "Jena")):
        field(sub, name)["value"] = [{"language": "en", "text": value}]
    field(sub, "PostalCode")["value"] = "07743"
    field(sub, "CountryCode")["value"] = "DE"
    return {"label": "Motor " + suffix, "environment": obj, "files": []}


def buyer(*rules: str) -> dict:
    return {
        "schemaVersion": 1,
        "name": "Fictional buyer",
        "version": "2",
        "template": "02006-4.0",
        "target": "3.1",
        "format": "aasx-json",
        "languages": [],
        "require": list(rules),
    }


def upload(client, filename, data, purpose="open"):
    return client.post(
        OPEN, params={"purpose": purpose}, files={"file": (filename, data)}
    )


def submit(client: TestClient, payload: dict) -> dict:
    result = client.post(REVIEW, json=payload)
    assert result.status_code == 200, result.text[:300]
    assert result.headers["cache-control"] == "no-store"
    return result.json()


def test_cached_clients_keep_their_original_guides_after_a_service_update(client):
    url = "/api/studio/templates"
    original = client.get(url).json()
    assert set(original) == {"02006", "02003", "02004"}
    current = client.get(url, params={"guides": "v2"}).json()
    assert set(current) == {*original, "02034", "02066"}
    assert {key: current[key] for key in original} == original
    assert client.get(url).json() == original
    assert client.get(url, params={"guides": "v1"}).json() == original
    assert client.get(url, params={"guides": "unknown"}).status_code == 422


def test_templates_are_pinned_to_original_source_bytes(client):
    templates = client.get("/api/studio/templates?guides=v2").json()
    assert {k: v["sha256"] for k, v in templates.items()} == {
        "02006": "92e1f46a36d37ed6393ee882700b6d3163c61031d8d28097ba046db3b7f2dd3d",
        "02003": "e4b08344b587053dff4dc5095966b1d32ba91b5f97a0769d4cb59e8f48631327",
        "02004": "ddf667485194f4e1bc5acb1ff53beee93de823c73a97ff7f717a0d14277c10ef",
        "02034": "e1c0b33b33a487d590920afc22ea9b6cfba56a63cd61703745f3f7d2cb548db6",
        "02066": "88f597bef847d0b6d64b2e01bc9cd9200ff60d8d8d426d4185781f16b7f0d795",
    }
    template = templates["02006"]["environment"]
    files = [node for _, node in nodes(template) if node["modelType"] == "File"]
    assert {item["idShort"] for item in files} == {"CompanyLogo", "MarkingFile"}
    assert all("contentType" not in item and "value" not in item for item in files)
    report = submit(client, {"environment": template})
    assert not report["ready"]
    assert {"shell", "asset", "submodels[0].id"} <= {
        i["path"] for i in report["issues"] if i["group"] == "identity"
    }


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml", "json", "xml"])
def test_delivery_reopens_the_exact_model_with_all_35_definitions(client, fmt):
    payload = {**unit(), "format": fmt}
    result = submit(client, payload)
    assert result["ready"] and result["roundtrip"] and result["issues"] == []
    data = base64.b64decode(result["data"])
    assert hashlib.sha256(data).hexdigest() == result["sha256"]
    assert result["templateSources"][0]["version"] == "4.0"
    assert result["templateSources"][0]["sha256"] == catalogue()["02006"]["sha256"]
    assert result["size"] == len(data)
    reopened = upload(client, "sample." + fmt.split("-")[0], data)
    assert reopened.status_code == 200
    assert reopened.json()["environment"] == payload["environment"]
    assert reopened.json()["source"]["issues"] == []
    assert reopened.json()["source"]["legacyIec61360"] == result["legacyIec61360"] == 1
    definitions = reopened.json()["environment"]["conceptDescriptions"]
    assert len(definitions) == 35
    assert (
        max(
            len(name["text"])
            for cd in definitions
            for name in cd.get("displayName", [])
        )
        == 74
    )
    if fmt.startswith("aasx"):
        assert result["reader"]["status"] == "passed"
        assert result["reader"]["modelMatches"]
        assert result["reader"]["identifiables"] == 37
        assert submit(client, payload)["data"] == result["data"]
    else:
        assert result["reader"]["status"] == "not-tested"


@pytest.mark.parametrize("first", [True, False])
def test_buyer_serial_must_belong_to_the_product(client, first):
    data = {**unit(), "buyer": buyer("serial")}
    sub = data["environment"]["submodels"][0]
    elements = sub["submodelElements"]
    serial = field(sub, "SerialNumber")
    serial.pop("value", None)
    spare = {
        "modelType": "SubmodelElementCollection",
        "idShort": "SparePart",
        "value": [{**deepcopy(serial), "value": "SPARE-7"}],
    }
    elements.insert(0 if first else len(elements), spare)
    for missing in (False, True):
        if missing:
            elements.remove(serial)
        result = submit(client, data)
        assert not result["ready"]
        assert any(
            i["group"] == "buyer" and i["path"] == "SerialNumber"
            for i in result["issues"]
        )
    elements.append({**serial, "value": "PRODUCT-1"})
    assert submit(client, data)["ready"]


def test_empty_file_respects_selected_metamodel_without_inventing_a_mime_type(client):
    payload = unit()
    result = submit(client, payload)
    model, fmt, _, _ = unpack(base64.b64decode(result["data"]))
    env, _ = parse_model(model, fmt)
    assert "contentType" not in field(env["submodels"][0], "CompanyLogo")
    payload["target"] = "3.0"
    refused = submit(client, payload)
    assert not refused["ready"] and "data" not in refused
    assert refused["issues"][0]["path"].endswith("submodelElements[19]")
    assert "AAS 3.0" in refused["issues"][0]["message"]
    sub = payload["environment"]["submodels"][0]
    sub["submodelElements"].remove(field(sub, "CompanyLogo"))
    accepted = submit(client, payload)
    assert accepted["ready"] and accepted["reader"]["modelMatches"]
    assert accepted["target"] == "3.0"
    xml = submit(client, {**payload, "format": "xml"})
    legacy = upload(client, "legacy.xml", base64.b64decode(xml["data"])).json()
    assert legacy["source"]["target"] == "3.0"
    assert legacy["environment"] == payload["environment"]


def test_file_hashes_paths_and_media_types_are_bound_to_actual_bytes(client):
    payload = unit()
    item = upload(client, "Prüf Bild.svg", SVG, "attachment").json()
    assert item["media"] == "image/svg+xml"
    assert item["sha256"] == hashlib.sha256(SVG).hexdigest()
    logo = field(payload["environment"]["submodels"][0], "CompanyLogo")
    logo.update(value=quote(item["path"]), contentType=item["media"])
    assert not submit(client, payload)["ready"]
    payload["files"] = [item]
    result = submit(client, payload)
    assert result["ready"] and result["reader"]["attachmentsMatch"]
    assert result["reader"]["attachments"] == 1
    reopened = upload(client, "test.aasx", base64.b64decode(result["data"])).json()
    assert reopened["files"] == [item]
    assert reopened["environment"] == payload["environment"]
    assert not submit(client, {**payload, "format": "json"})["ready"]
    logo["contentType"] = "image/png"
    assert not submit(client, payload)["ready"]
    item["sha256"] = "0" * 64
    assert client.post(REVIEW, json=payload).status_code == 422


def test_extensionless_logo_is_verified_on_import_review_and_delivery(client):
    payload = unit()
    payload["buyer"] = buyer("logo", "embedded", "reader")
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(buf, format="PNG")
    path = "/aasx/files/logo"
    valid = Part(path, "image/png", buf.getvalue())
    logo = field(payload["environment"]["submodels"][0], "CompanyLogo")
    logo.update(value=path, contentType=valid.media)
    payload["files"] = [valid.as_json()]
    report = submit(client, payload)
    assert report["ready"] and not report["issues"]
    assert report["reader"]["status"] == "passed"
    package = base64.b64decode(report["data"])
    opened = upload(client, "original.aasx", package).json()
    assert opened["files"] == payload["files"]
    body, fmt, _, _ = unpack(package)
    release = payload | {"expectedSha256": report["sha256"]}
    assert client.post(REVIEW + "?kind=delivery", json=release).status_code == 200

    for mime in ("image/png", "IMAGE/PNG", "image/png; charset=utf-8"):
        unreadable = Part(path, mime, b"placeholder")
        assert (
            upload(client, "bad.aasx", pack(body, fmt, [unreadable])).status_code == 422
        )
        release["files"] = [unreadable.as_json()]
        rejected = client.post(REVIEW, json=release)
        assert rejected.status_code == 422
        blocked = client.post(REVIEW + "?kind=delivery", json=release)
        assert blocked.status_code == 422
        assert blocked.json()["message"] == rejected.json()["message"]


@pytest.mark.parametrize("permissive_decoder", [False, True])
def test_png_metadata_limit_rejects_one_product_without_losing_the_batch(
    client, monkeypatch, permissive_decoder
):
    # Exercise Pillow's own metadata guard with a small limit for this test only.
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", permissive_decoder)
    monkeypatch.setattr(PngImagePlugin, "MAX_TEXT_CHUNK", 64)

    def logo(length: int) -> Part:
        info = PngImagePlugin.PngInfo()
        info.add_text("Description", "x" * length, zip=True)
        buffer = io.BytesIO()
        Image.new("RGB", (1, 1)).save(buffer, "PNG", pnginfo=info)
        return Part("/aasx/files/logo", "image/png", buffer.getvalue())

    valid, excessive = logo(32), logo(128)
    payload = unit()
    field(payload["environment"]["submodels"][0], "CompanyLogo").update(
        value=valid.path, contentType=valid.media
    )
    report = submit(client, payload | {"files": [valid.as_json()]})
    assert report["ready"]
    body, fmt, _, _ = unpack(base64.b64decode(report["data"]))
    rejected = payload | {
        "files": [excessive.as_json()],
        "expectedSha256": report["sha256"],
    }
    for response in (
        upload(client, "logo.aasx", pack(body, fmt, [excessive])),
        client.post(REVIEW, json=rejected),
        client.post(REVIEW + "?kind=delivery", json=rejected),
    ):
        assert response.status_code == 422
        assert "image could not be verified" in response.json()["message"]

    batch = client.post(
        REVIEW + "?kind=batch", json={"rows": [unit("02"), rejected]}
    ).json()
    assert batch["count"] == 1
    assert batch["products"][0]["report"]["ready"]
    bad = batch["products"][1]["report"]
    assert (
        not bad["ready"]
        and "image could not be verified" in bad["issues"][0]["message"]
    )


@pytest.mark.parametrize("metadata", ["international", "profile"])
def test_png_metadata_has_the_same_limit_in_permissive_mode(
    client, monkeypatch, metadata
):
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)
    monkeypatch.setattr(PngImagePlugin, "MAX_TEXT_CHUNK", 64)
    for length, expected in ((64, 200), (65, 422)):
        info = PngImagePlugin.PngInfo()
        options = {}
        if metadata == "international":
            info.add_itxt("Notes", "x" * length, lang="de", tkey="Notizen", zip=True)
        else:
            options["icc_profile"] = b"x" * length
        buffer = io.BytesIO()
        Image.new("RGB", (1, 1)).save(buffer, "PNG", pnginfo=info, **options)
        assert (
            upload(client, "logo.png", buffer.getvalue(), "attachment").status_code
            == expected
        )
        assert ImageFile.LOAD_TRUNCATED_IMAGES is True


def test_png_metadata_aggregate_and_plain_text_boundaries(client, monkeypatch):
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)
    monkeypatch.setattr(PngImagePlugin, "MAX_TEXT_MEMORY", 64)
    for count, expected in ((32, 200), (33, 422)):
        info = PngImagePlugin.PngInfo()
        info.add_itxt("Notes", "z" * 32)
        info.add_text("Description", "y" * count)
        buffer = io.BytesIO()
        Image.new("RGB", (1, 1)).save(buffer, "PNG", pnginfo=info)
        assert (
            upload(client, "logo.png", buffer.getvalue(), "attachment").status_code
            == expected
        )


def test_opaque_supplement_is_preserved_but_cannot_prove_a_required_logo(client):
    payload = unit()
    part = Part("/aasx/files/extra.bin", "application/octet-stream", b"raw bytes")
    payload["files"] = [part.as_json()]
    report = submit(client, payload)
    assert report["ready"]
    assert any("not inspected" in finding["message"] for finding in report["issues"])
    opened = upload(client, "copy.aasx", base64.b64decode(report["data"])).json()
    assert opened["files"] == payload["files"]
    logo = field(payload["environment"]["submodels"][0], "CompanyLogo")
    logo.update(value=part.path, contentType=part.media)
    result = submit(client, payload | {"buyer": buyer("logo", "embedded")})
    assert not result["ready"]
    assert any(
        i["group"] == "buyer" and i["path"] == "CompanyLogo" for i in result["issues"]
    )


def test_every_required_marking_file_must_be_checkable(client):
    payload = unit()
    payload["buyer"] = buyer("marking", "embedded")
    sm = payload["environment"]["submodels"][0]
    markings = deepcopy(
        field(catalogue()["02006"]["environment"]["submodels"][0], "Markings")
    )
    for _, node in nodes(markings):
        node.pop("qualifiers", None)
    row = markings["value"][0]
    row.pop("idShort", None)
    first = Part("/aasx/files/mark", "image/svg+xml", SVG)
    second = Part("/aasx/files/other", "application/octet-stream", b"raw")
    for item in row["value"]:
        if item["idShort"] == "TypeOfConformityRegulation":
            item["value"] = "Example"
        if item["idShort"] == "MarkingFile":
            item.update(value=first.path, contentType=first.media)
    sm["submodelElements"].append(markings)
    payload["files"] = [first.as_json()]
    assert submit(client, payload)["ready"]
    other = deepcopy(row)
    for item in other["value"]:
        if item["idShort"] == "MarkingFile":
            item.update(value=second.path, contentType=second.media)
    markings["value"].append(other)
    payload["files"].append(second.as_json())
    result = submit(client, payload)
    assert not result["ready"] and "data" not in result
    assert [i["path"] for i in result["issues"] if i["group"] == "buyer"] == [
        "submodels[0].Markings[1].MarkingFile"
    ]

    # Shared file bytes still need a separate repair link for each occurrence.
    obj = payload["environment"]
    extra_id = "urn:example:submodel:additional"
    obj["submodels"].insert(0, {"modelType": "Submodel", "id": extra_id})
    link = deepcopy(obj["assetAdministrationShells"][0]["submodels"][0])
    link["keys"][0]["value"] = extra_id
    obj["assetAdministrationShells"][0]["submodels"].insert(0, link)
    markings["value"].insert(0, deepcopy(other))
    result = submit(client, payload)
    assert not result["ready"] and "data" not in result
    assert [i["path"] for i in result["issues"] if i["group"] == "buyer"] == [
        "submodels[1].Markings[0].MarkingFile",
        "submodels[1].Markings[2].MarkingFile",
    ]


def test_link_is_never_fetched_and_embedded_rule_is_enforced(client):
    payload = unit()
    logo = field(payload["environment"]["submodels"][0], "CompanyLogo")
    logo["value"] = "https://example.invalid/logo.png"
    report = submit(client, payload)
    assert report["ready"]
    assert report["issues"][0]["severity"] == "warning"
    assert "not retrieved" in report["issues"][0]["message"]
    strict = submit(client, {**payload, "buyer": buyer("embedded")})
    assert not strict["ready"] and strict["issues"][0]["group"] == "buyer"
    logo["value"] = "file:///logo.png"
    assert not submit(client, payload)["ready"]


def test_buyer_rules_apply_only_to_the_requested_product_and_revision(client):
    payload = unit()
    sub = payload["environment"]["submodels"][0]
    field(sub, "TypeNameOfProduct")["value"] = [{"language": "en", "text": "Motor"}]
    a = {**buyer("reader"), "languages": ["en"]}
    b = {**a, "version": "3", "languages": ["en", "de"]}
    assert submit(client, {**payload, "buyer": a})["ready"]
    fail = submit(client, {**payload, "buyer": b})
    assert [i["path"] for i in fail["issues"]] == ["TypeNameOfProduct.de"]
    assert fail["buyer"] == b and not fail["ready"]
    assert submit(client, {**payload, "buyer": a})["ready"]
    assert upload(client, "request.json", json.dumps(b).encode(), "request").json() == b
    assert (
        upload(
            client,
            "request.json",
            json.dumps({**b, "hiddenRule": True}).encode(),
            "request",
        ).status_code
        == 422
    )


def test_strict_definitions_and_required_submodels_do_not_overwrite_data(client):
    payload = unit()
    payload["environment"]["conceptDescriptions"].pop()
    assert submit(client, payload)["ready"]
    report = submit(
        client, {**payload, "buyer": buyer("definitions", "technical", "handover")}
    )
    assert {i["path"] for i in report["issues"]} == {"definitions", "02003", "02004"}
    assert not report["ready"]


def test_reader_mismatch_blocks_a_strict_profile_and_is_visible_otherwise(
    client, monkeypatch
):
    def altered(*args):
        return {
            "status": "different",
            "firstDifference": "environment.submodels[0].idShort",
        }

    monkeypatch.setattr(reader, "independent", altered)
    warn = submit(client, unit())
    assert warn["ready"] and warn["issues"][0]["severity"] == "warning"
    assert warn["issues"][0]["path"].endswith(".idShort")
    fail = submit(client, {**unit(), "buyer": buyer("reader")})
    assert not fail["ready"] and "data" not in fail and fail["roundtrip"]


def test_reader_metadata_failure_obeys_the_buyer_policy(client, monkeypatch):
    def unavailable(_package):
        raise PackageNotFoundError("local installation detail")

    monkeypatch.setattr(reader, "version", unavailable)
    optional = submit(client, unit())
    strict = submit(client, {**unit(), "buyer": buyer("reader")})
    assert optional["ready"] and optional["data"]
    assert not strict["ready"] and "data" not in strict
    for report, severity in [(optional, "warning"), (strict, "error")]:
        assert report["roundtrip"]
        assert report["reader"]["status"] == "unreadable"
        assert report["reader"]["reason"] == "PackageNotFoundError"
        assert report["issues"][0]["severity"] == severity
        assert "local installation detail" not in json.dumps(report)


def test_comparison_preserves_value_order_and_all_reference_keys():
    left = {
        "modelType": "SubmodelElementList",
        "value": [{"value": "A"}, {"value": "B"}],
    }
    assert reader.comparison_view(left) == reader.comparison_view(
        {**left, "orderRelevant": True}
    )
    right = {**left, "value": list(reversed(left["value"]))}
    assert reader.comparison_view(left) != reader.comparison_view(right)
    different = reader.first_change(left, right)
    assert different == "environment.value[0].value"
    refs = {"keys": [{"value": "urn:a"}, {"value": "urn:b"}]}
    assert reader.comparison_view(refs) != reader.comparison_view(
        {"keys": list(reversed(refs["keys"]))}
    )


def test_large_identifier_limit_rejects_the_entire_request_with_recovery_advice(client):
    product = unit()
    peers = [f"urn:peer:{i}" for i in range(5000)]
    assert submit(client, {**product, "otherIds": peers})["ready"]
    peers.append(product["environment"]["assetAdministrationShells"][0]["id"])
    rejected = client.post(REVIEW, json=product | {"otherIds": peers})
    assert rejected.status_code == 422
    assert "fewer products" in rejected.json()["message"]
    # Oversized input must stop at the size guard even if the first entry is invalid.
    mixed = client.post(REVIEW, json=product | {"otherIds": [None, *peers[1:]]})
    assert mixed.status_code == 422
    assert mixed.json()["message"] == rejected.json()["message"]
    for malformed in ("urn:peer", [None]):
        invalid = client.post(REVIEW, json=product | {"otherIds": malformed})
        assert invalid.status_code == 422
        assert "list of existing catalogue identifiers" in invalid.json()["message"]


def test_each_submodel_requires_one_matching_reference_and_distinct_id(client):
    product = unit()
    env = product["environment"]
    shell = env["assetAdministrationShells"][0]
    result = submit(client, {**product, "otherIds": [shell["id"]]})
    assert not result["ready"] and result["issues"][0]["path"] == "shell"
    shell["submodels"][0]["keys"][0]["value"] = "urn:elsewhere"
    assert any(
        "matching shell reference" in i["message"]
        for i in submit(client, product)["issues"]
    )
    assert not submit(client, {**unit(), "unresolvedInput": True})["ready"]


def test_disconnected_catalogue_stops_before_next_product(client, monkeypatch):
    from fastapi import Request

    calls = []
    original = delivery.review

    def counted(row, peers, **options):
        calls.append(row["label"])
        return original(row, peers, **options)

    async def disconnected(_request):
        return bool(calls)

    monkeypatch.setattr(delivery, "review", counted)
    monkeypatch.setattr(Request, "is_disconnected", disconnected)
    response = client.post(
        REVIEW + "?kind=batch", json={"rows": [unit("1"), unit("2")]}
    )
    assert response.status_code == 499
    assert calls == ["Motor 1"]


def test_catalogue_capacity_is_released_after_failed_review(client, monkeypatch):
    from threading import BoundedSemaphore

    from app.routers import studio

    slots = BoundedSemaphore(1)
    monkeypatch.setattr(studio, "_batch_slots", slots)
    with slots:
        response = client.post(REVIEW + "?kind=batch", json={"rows": [unit()]})
        assert response.status_code == 429
        assert response.headers["retry-after"] == "5"
        assert submit(client, unit())["ready"]
    assert client.post(REVIEW + "?kind=batch", json={"rows": []}).status_code == 422
    retry = client.post(REVIEW + "?kind=batch", json={"rows": [unit()]})
    assert retry.status_code == 200 and retry.json()["count"] == 1


def test_catalogue_manifest_accounts_for_both_sides_of_collisions_and_invalid_rows(
    client,
):
    rows = [unit(str(i)) for i in range(5)]
    for i, row in enumerate(rows):
        row["sourceRow"] = i + 2
    rows[2]["environment"]["assetAdministrationShells"][0]["id"] = rows[1][
        "environment"
    ]["assetAdministrationShells"][0]["id"]
    del field(rows[3]["environment"]["submodels"][0], "PostalCode")["value"]
    rows[4]["unresolvedInput"] = True
    result = client.post(REVIEW + "?kind=batch", json={"rows": rows}).json()
    assert result["count"] == 1
    assert [v["sourceRow"] for v in result["products"]] == [2, 3, 4, 5, 6]
    assert [r["report"]["issues"][0]["group"] for r in result["products"][1:]] == [
        "identity",
        "identity",
        "template",
        "input",
    ]
    package = base64.b64decode(result["data"])
    assert hashlib.sha256(package).hexdigest() == result["sha256"]
    with ZipFile(io.BytesIO(package)) as archive_file:
        assert len(archive_file.namelist()) == 2
        manifest = json.loads(archive_file.read("manifest.json"))
        assert manifest["products"] == result["products"]
        entry = result["products"][0]
        model_file = archive_file.read(entry["file"])
        assert hashlib.sha256(model_file).hexdigest() == entry["report"]["sha256"]
        obj, _ = parse_model(*unpack(model_file)[:2])
        assert verify_model(obj, "3.1") == []


@pytest.mark.parametrize(
    "value",
    [
        b'{"k":1,"k":2}',
        b'{"a":1e999}',
        b'{"b":NaN}',
        rb'{"v":"\ud800"}',
        b'{"n":' + b"8" * 5000 + b"}",
        b'{"x":' + b"[" * 67 + b"]" * 67 + b"}",
    ],
)
def test_json_ambiguity_and_unrepresentable_values_are_rejected(value):
    with pytest.raises(StudioError):
        read_json(value)


@pytest.mark.parametrize(
    "name,data",
    [
        ("unsupported.aasx", archive({"../file": b"bad"})),
        ("broken.aasx", b"not an archive"),
        ("duplicate.aasx", archive({"A": b"1", "a": b"2"})),
        ("ambiguous.aasx", archive({"aasx%2Ffiles/a.png": b"1"})),
        ("unknown.json", b'{"notAModel":true}'),
        ("unsupported.xml", b"<!DOCTYPE test><test/>"),
        ("wrong.xml", b"<environment/>"),
    ],
)
def test_bad_files_return_validation_errors(client, name, data):
    r = upload(client, name, data)
    assert r.status_code == 422 and r.json()["message"]


def test_unsupported_or_external_relationships_are_never_silently_discarded(client):
    data = base64.b64decode(submit(client, unit())["data"])
    with ZipFile(io.BytesIO(data)) as original:
        parts = {name: original.read(name) for name in original.namelist()}
    bad = archive({**parts, "other.txt": b"would get lost"})
    assert upload(client, "unlinked.aasx", bad).status_code == 422
    parts["_rels/.rels"] = parts["_rels/.rels"].replace(
        b'Id="r0"', b'Id="r0" TargetMode="External"'
    )
    assert upload(client, "external.aasx", archive(parts)).status_code == 422


@pytest.mark.parametrize(
    "filename,content",
    [
        ("logo.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>'),
        ("logo.png", SVG),
        ("empty.pdf", b"%PDF-1.6"),
        ("unsupported.txt", b"sample"),
    ],
)
def test_media_must_be_supported_and_match_its_name(client, filename, content):
    assert upload(client, filename, content, "attachment").status_code == 422


@pytest.mark.parametrize("permissive_decoder", [False, True])
def test_buyer_logo_requires_readable_png_pixels(
    client, monkeypatch, permissive_decoder
):
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", permissive_decoder)
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(buf, format="PNG")
    png = buf.getvalue()
    item = upload(client, "logo.png", png, "attachment").json()
    payload = unit()
    payload.update(files=[item], buyer=buyer("logo", "embedded", "reader"))
    logo = field(payload["environment"]["submodels"][0], "CompanyLogo")
    logo.update(value=item["path"], contentType=item["media"])
    assert submit(client, payload)["ready"]

    # All chunks have correct CRCs. The compressed data must still decode into
    # the specified rows of pixels, each with a legal filter byte.
    start = png.index(b"IDAT") - 4
    end = start + 12 + int.from_bytes(png[start : start + 4], "big")
    for pixels in (
        b"unreadable",
        zlib.compress(b"\x00" * 49),
        zlib.compress((b"\x07" + b"\x00" * 48) * 16),
    ):
        chunk = b"IDAT" + pixels
        corrupt = (
            png[:start]
            + len(pixels).to_bytes(4, "big")
            + chunk
            + zlib.crc32(chunk).to_bytes(4, "big")
            + png[end:]
        )
        with Image.open(io.BytesIO(corrupt)) as image:
            image.verify()
        assert upload(client, "logo.png", corrupt, "attachment").status_code == 422
        item.update(
            data=base64.b64encode(corrupt).decode(),
            size=len(corrupt),
            sha256=hashlib.sha256(corrupt).hexdigest(),
        )
        rejected = client.post(REVIEW, json=payload)
        assert rejected.status_code == 422
        delivery_attempt = client.post(REVIEW + "?kind=delivery", json=payload)
        assert delivery_attempt.status_code == 422
        assert delivery_attempt.json()["message"] == rejected.json()["message"]
    assert ImageFile.LOAD_TRUNCATED_IMAGES is permissive_decoder


def test_interlaced_png_and_wide_scanlines_are_checked_in_bounded_blocks(client):
    def chunk(tag, data):
        return (
            len(data).to_bytes(4, "big")
            + tag
            + data
            + zlib.crc32(tag + data).to_bytes(4, "big")
        )

    # For 3x3 grayscale Adam7 the five nonempty passes have widths
    # 1, 1, 2, 1 (two rows), 3. Zeroes encode unfiltered black pixels.
    pixels = zlib.compress(bytes(15))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", bytes.fromhex("00000003 00000003 08 00 00 00 01"))
        + chunk(b"IDAT", pixels[:5])
        + chunk(b"IDAT", pixels[5:])
        + chunk(b"IEND", b"")
    )
    assert upload(client, "interlaced.png", png, "attachment").status_code == 200
    buf = io.BytesIO()
    Image.new("RGBA", (17003, 3), "white").save(buf, format="PNG")
    assert upload(client, "wide.png", buf.getvalue(), "attachment").status_code == 200


def test_valid_image_and_pdf_are_processed_locally(client):
    image = Image.new("RGB", (5, 5), "white")
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    assert (
        upload(client, "logo.png", buf.getvalue(), "attachment").json()["media"]
        == "image/png"
    )
    import pymupdf

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 50), "Serial: 00341")
        raw = pdf.tobytes()
    result = upload(client, "input.pdf", raw, "source").json()
    assert result["pages"] == [{"page": 1, "text": "Serial: 00341"}]
    assert result["sha256"] == hashlib.sha256(raw).hexdigest()


def workbook(change=None):
    book = Workbook()
    sheet = book.active
    sheet.append(["Product", "PostalCode"])
    sheet.append(["Motor", 123])
    sheet["B2"].number_format = "00000"
    if change:
        change(book, sheet)
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def test_spreadsheet_import_preserves_leading_zeroes_line_numbers_and_blank_rows():
    assert source(workbook(), "xlsx")["rows"] == [["Motor", "00123"]]
    result = source(b"\xef\xbb\xbfProduct;Code\nMotor;0123\n\nPump;0010\n", "csv")
    assert result["columns"] == ["Product", "Code"]
    assert result["rows"] == [["Motor", "0123"], ["", ""], ["Pump", "0010"]]


@pytest.mark.parametrize(
    "change",
    [
        lambda book, sheet: sheet.cell(row=2, column=3, value="=1+1"),
        lambda book, sheet: book.create_sheet("hidden"),
        lambda book, sheet: sheet.cell(row=2, column=100, value="distant data"),
        lambda book, sheet: sheet.cell(row=500, column=1, value="distant row"),
    ],
)
def test_workbook_limits_fail_closed_instead_of_truncating(change):
    with pytest.raises(StudioError):
        source(workbook(change), "xlsx")


@pytest.mark.parametrize(
    "data", [b"\nA,B", b"SKU,sku\n1,2", b"one,two\n1,2,3", b"X,Y\n" + b"A,B\n" * 101]
)
def test_invalid_csv_is_actionable(data):
    with pytest.raises(StudioError):
        source(data, "csv")


def test_working_copy_can_restore_incomplete_values_but_not_a_verdict(client):
    data = unit()
    sub = data["environment"]["submodels"][0]
    field(sub, "PostalCode").pop("value")
    img = upload(client, "pump.svg", SVG, "attachment").json()
    field(sub, "CompanyLogo").update(value=img["path"], contentType=img["media"])
    data.update(
        studioDraft=1,
        files=[img],
        buyer=buyer("reader"),
        target="3.0",
        format="xml",
        citations=[
            {
                "key": "CityName.en",
                "value": "Jena",
                "file": "supplier.csv",
                "text": "City · Jena",
                "sha256": "a" * 64,
                "row": 3,
                "restored": False,
            }
        ],
        sourceRow={
            "name": "supplier.csv",
            "row": 3,
            "columns": ["City"],
            "cells": ["Jena"],
            "sha256": "a" * 64,
        },
        history=[{"at": 1700000000000, "action": "Imported"}],
        importIssues=["Check the source data."],
    )

    def restore(d):
        return upload(client, "unit.studio.json", json.dumps(d).encode(), "draft")

    restored = restore(data)
    assert restored.status_code == 200, restored.text[:300]
    copy = restored.json()
    assert copy["backupSha256"] == hashlib.sha256(json.dumps(data).encode()).hexdigest()
    assert copy["citations"][0]["restored"] is True
    assert all(
        copy[key] == data[key]
        for key in (
            "environment",
            "files",
            "history",
            "label",
            "buyer",
            "sourceRow",
            "importIssues",
            "format",
            "target",
        )
    )
    assert not submit(client, copy)["ready"]
    assert restore({**data, "ready": True}).status_code == 422
    assert restore({**data, "files": [{**img, "sha256": "0" * 64}]}).status_code == 422
    assert restore({**data, "files": [{**img, "size": 2}]}).status_code == 422
    assert restore({**data, "id": "existing product"}).status_code == 422
    assert (
        restore({**data, "sourceRow": {**data["sourceRow"], "cells": []}}).status_code
        == 422
    )
    assert (
        restore(
            {**data, "buyer": {**data["buyer"], "require": ["unsupported"]}}
        ).status_code
        == 422
    )
    assert (
        restore(
            {**data, "environment": catalogue()["02006"]["environment"]}
        ).status_code
        == 422
    )


@pytest.mark.parametrize(
    "value",
    [
        "https://user@site.test/part",
        "https://site.test:bad",
        "https://site.test:99999",
        "https://site.test/a b",
        "https://site.test\\other",
    ],
)
def test_delivery_flags_malformed_links_without_fetching_anything(client, value):
    data = unit()
    data["buyer"] = buyer("link")
    sub = data["environment"]["submodels"][0]
    field(sub, "UniqueProductIdentifier")["value"] = value
    field(sub, "CompanyLogo")["value"] = value
    result = submit(client, data)
    assert not result["ready"]
    assert {"buyer", "files"} <= {i["group"] for i in result["issues"]}


def test_rejects_mismatched_declarations_and_full_semantic_key_paths(client):
    data = unit()
    sub = data["environment"]["submodels"][0]
    sub["administration"]["templateId"] = "https://admin-shell.io/idta-02006-3-0"
    field(sub, "CountryCode")["semanticId"]["keys"].append(
        {"type": "FragmentReference", "value": "different"}
    )
    result = submit(client, data)
    assert not result["ready"]
    assert {
        "submodels[0].administration.templateId",
        "submodels[0].AddressInformation.CountryCode",
    } <= {p["path"] for p in result["issues"] if p["group"] == "template"}


def test_wrong_product_field_shapes_get_a_useful_issue_instead_of_a_server_error(
    client,
):
    data = unit()
    sub = data["environment"]["submodels"][0]
    country = field(sub, "CountryCode")
    country.pop("valueType")
    country.update(
        modelType="MultiLanguageProperty",
        value=[{"language": "en", "text": "DE"}, {"language": "de", "text": "DE"}],
    )
    name = field(sub, "TypeNameOfProduct")
    name.update(modelType="Property", valueType="xs:string", value="Test")
    link = field(sub, "UniqueProductIdentifier")
    link.pop("valueType")
    link.update(
        modelType="MultiLanguageProperty",
        value=[{"language": "en", "text": "https://example.com"}],
    )
    result = submit(client, {**data, "buyer": {**buyer("link"), "languages": ["en"]}})
    assert not result["ready"]
    assert {"buyer", "template"} <= {p["group"] for p in result["issues"]}
    opened = upload(client, "incomplete.json", json.dumps(data["environment"]).encode())
    assert opened.status_code == 200
    assert any(p["group"] == "template" for p in opened.json()["source"]["issues"])


def test_one_nameplate_required_when_the_buyer_requests_it(client):
    data = unit()
    second = unit("02")["environment"]
    data["environment"]["submodels"].extend(second["submodels"])
    data["environment"]["assetAdministrationShells"][0]["submodels"].extend(
        second["assetAdministrationShells"][0]["submodels"]
    )
    result = submit(client, {**data, "buyer": buyer()})
    assert not result["ready"]
    assert any(
        p["group"] == "buyer" and "expects one" in p["message"]
        for p in result["issues"]
    )


def test_pdf_signature_alone_does_not_count_as_a_valid_attachment(client):
    assert (
        upload(
            client, "bad.pdf", b"%PDF-1.6\nno document\n%%EOF", "attachment"
        ).status_code
        == 422
    )


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml", "json", "xml"])
def test_buyer_zip_contains_only_the_checked_model_and_shareable_review(client, fmt):
    data = unit()
    data.update(
        buyer={**buyer(), "format": fmt},
        label="Private internal label",
        sourceRow=43,
        history=["Private draft edit"],
        citations=["Private PDF note"],
        otherIds=["urn:private:peer"],
    )
    expected = submit(client, data)
    result = client.post(
        REVIEW + "?kind=delivery", json={**data, "expectedSha256": expected["sha256"]}
    )
    assert result.status_code == 200, result.text[:180]
    record = result.json()
    raw = base64.b64decode(record["data"])
    assert hashlib.sha256(raw).hexdigest() == record["sha256"]
    name = "product." + fmt.split("-")[0]
    with ZipFile(io.BytesIO(raw)) as z:
        assert set(z.namelist()) == {
            name,
            "checks.json",
            "Review.txt",
            "buyer.request.json",
        }
        content = {key: z.read(key) for key in z.namelist()}
    assert content[name] == base64.b64decode(expected["data"])
    assert record["fileSha256"] == expected["sha256"]
    receipt = json.loads(content["checks.json"])
    assert receipt["report"]["sha256"] == expected["sha256"]
    assert receipt["report"]["buyer"] == json.loads(content["buyer.request.json"])
    for private in [
        b"Private internal label",
        b"Private draft edit",
        b"Private PDF note",
        b"urn:private:peer",
        b"sourceRow",
    ]:
        assert private not in b"".join(content.values())
    reopened = upload(client, "unit-delivery.zip", raw, "delivery")
    assert reopened.status_code == 200
    assert reopened.json()["environment"] == data["environment"]
    assert reopened.json()["delivery"]["archiveSha256"] == record["sha256"]
    assert reopened.json()["delivery"]["buyer"] == data["buyer"]
    for change in [
        {name: content[name] + b" "},
        {"buyer.request.json": b"{}"},
        {"unlisted.txt": b"extra"},
        {"checks.json": b"{}"},
    ]:
        bad = archive({**content, **change})
        assert upload(client, "unit-delivery.zip", bad, "delivery").status_code == 422


def _review_findings(monkeypatch, count, *, blocking=False):
    warnings = [
        delivery.issue("template", f"Warning {i}", warning=True) for i in range(count)
    ]
    findings = warnings + (
        [delivery.issue("template", "Last error")] if blocking else []
    )
    evaluate = delivery.evaluate_product

    def replacement(*args):
        evaluate(*args)
        return findings.copy()

    monkeypatch.setattr(delivery, "evaluate_product", replacement)
    return findings


@pytest.mark.parametrize("count", [149, 150, 151, 218])
def test_report_limit_counts_only_omitted_warnings(client, monkeypatch, count):
    payload = {**unit(), "format": "json"}
    before = submit(client, payload)
    findings = _review_findings(monkeypatch, count)
    report = submit(client, payload)
    assert report["ready"] and report["data"] == before["data"]
    assert report["issues"] == findings[:150]
    if count <= 150:
        assert "omittedIssues" not in report
    else:
        assert report["omittedIssues"] == count - 150


def test_report_limit_preserves_late_errors_in_review_batch_and_source(
    client, monkeypatch
):
    payload = {**unit(), "format": "json"}
    raw = base64.b64decode(submit(client, payload)["data"])
    findings = _review_findings(monkeypatch, 151, blocking=True)
    monkeypatch.setattr(delivery, "package_issues", lambda *args: findings.copy())
    source = upload(client, "product.json", raw).json()["source"]
    single = submit(client, payload)
    batch = client.post(REVIEW + "?kind=batch", json={"rows": [payload]}).json()
    assert not batch["count"] and not single["ready"] and "data" not in single
    for report in [source, single, batch["products"][0]["report"]]:
        assert report["issues"] == [findings[-1], *findings[:149]]
        assert report["omittedIssues"] == 2


@pytest.mark.parametrize("strict", [False, True])
def test_report_limit_keeps_reader_outcome_in_the_last_slot(
    client, monkeypatch, strict
):
    data = unit()
    if strict:
        data["buyer"] = buyer("reader")
    findings = _review_findings(monkeypatch, 150)
    check = delivery.read_back
    monkeypatch.setattr(delivery, "read_back", lambda *args: check(*args, probe=None))
    report = submit(client, data)
    assert report["ready"] is not strict
    assert report["reader"]["status"] == "unreadable"
    assert report["issues"][:-1] == findings[:149]
    assert report["issues"][-1]["severity"] == ("error" if strict else "warning")
    assert report["issues"][-1]["path"] == "reader"
    assert report["omittedIssues"] == 1
    if strict:
        assert "data" not in report
        return
    record = client.post(
        REVIEW + "?kind=delivery", json={**data, "expectedSha256": report["sha256"]}
    ).json()
    with ZipFile(io.BytesIO(base64.b64decode(record["data"]))) as z:
        saved = json.loads(z.read("checks.json"))["report"]
        assert saved["omittedIssues"] == 1 and saved["issues"] == report["issues"]
        assert (
            "Additional warnings omitted from this report · 1"
            in z.read("Review.txt").decode()
        )


def test_delivery_zip_requires_an_unchanged_review_and_rechecks_ids(client):
    data = unit()
    expected = submit(client, data)
    payload = {**data, "expectedSha256": expected["sha256"]}
    link = REVIEW + "?kind=delivery"
    assert (
        client.post(
            link, json={**payload, "otherIds": [expected["ids"][0]]}
        ).status_code
        == 422
    )
    result = client.post(link, json=payload)
    assert result.status_code == 200
    with ZipFile(io.BytesIO(base64.b64decode(result.json()["data"]))) as z:
        assert "buyer.request.json" not in z.namelist()
    field(data["environment"]["submodels"][0], "PostalCode")["value"] = "10115"
    assert client.post(link, json=payload).status_code == 422


def test_legacy_references_are_not_rewritten_and_original_buyer_rules_still_apply(
    client,
):
    payload = unit()
    env = payload["environment"]
    payload["buyer"] = buyer("definitions")
    result = submit(client, payload)
    assert result["ready"] and result["legacyIec61360"] == 1
    assert legacy_iec_count(env, "3.0") == 0
    assert legacy_iec_count(catalogue()["02003"]["environment"], "3.1") == 28
    assert legacy_iec_count(catalogue()["02004"]["environment"], "3.1") == 34
    entry = env["conceptDescriptions"][34]["embeddedDataSpecifications"][0]
    key = entry["dataSpecification"]["keys"][0]
    assert key["value"] == IEC61360_ID + "/0"
    assert len(IEC61360_ALIASES) == 4
    for alias in IEC61360_ALIASES:
        key["value"] = alias
        assert legacy_iec_count(env, "3.1") == 1
    key["value"] = IEC61360_ID + "/0/other"
    assert legacy_iec_count(env, "3.1") == 0
    key["value"] = IEC61360_ID
    result = submit(client, payload)
    assert not result["ready"] and result["legacyIec61360"] == 0
    assert result["issues"][0]["path"] == "definitions"
    payload["buyer"] = None
    result = submit(client, payload)
    assert result["ready"] and result["reader"]["modelMatches"]
    assert result["legacyIec61360"] == 0


def test_csv_requires_explicit_choice_when_valid_separators_disagree(client):
    ambiguous = b"Product;Name, model\nA;Pump, centrifugal"
    res = upload(client, "products.csv", ambiguous, "source")
    assert res.status_code == 422 and "separator" in res.text
    for sep, expected in [
        ("semicolon", ["A", "Pump, centrifugal"]),
        ("comma", ["A;Pump", "centrifugal"]),
    ]:
        result = client.post(
            OPEN,
            params={"purpose": "source", "separator": sep},
            files={"file": ("products.csv", ambiguous)},
        )
        assert result.status_code == 200 and result.json()["rows"] == [expected]
    assert source(b'Product;Code\n"Pump, centrifugal";0090', "csv")["rows"] == [
        ["Pump, centrifugal", "0090"]
    ]


def test_open_caps_multipart_before_spooling_and_rejects_multiple_files(client):
    limit = 64 * 1024
    response = upload(client, "buyer.json", b"x" * (limit + 1), "request")
    assert response.status_code == 413
    assert (
        client.post(
            OPEN,
            files=[("file", ("one.json", b"{}")), ("file", ("two.json", b"{}"))],
        ).status_code
        == 400
    )
    assert client.post(OPEN, json={}).status_code == 415
    schema = app.openapi()["paths"][OPEN]["post"]["requestBody"]
    assert schema["content"]["multipart/form-data"]["schema"]["required"] == ["file"]


@pytest.mark.asyncio
async def test_stream_limit_handles_declared_and_chunked_uploads():
    from fastapi import HTTPException, Request

    from app.routers.studio import _limited_stream

    for header in ([], [(b"content-length", b"100000")]):
        calls = 0

        async def receive():
            nonlocal calls
            calls += 1
            return {
                "type": "http.request",
                "body": b"x" * 10000,
                "more_body": calls < 5,
            }

        req = Request({"type": "http", "headers": header}, receive)
        with pytest.raises(HTTPException) as exc:
            _ = [chunk async for chunk in _limited_stream(req, 1000)]
        assert exc.value.status_code == 413
        assert calls == (0 if header else 2)


def test_attachment_byte_boundary_and_non_ascii_input():
    from app.services.studio.safety import MAX_FILE, unb64

    data = b"x" * MAX_FILE
    assert unb64(base64.b64encode(data).decode()) == data
    with pytest.raises(StudioError, match="8 MiB"):
        unb64(base64.b64encode(data + b"x").decode())
    with pytest.raises(StudioError, match="base64"):
        unb64("é===")


@pytest.mark.parametrize("permissive_decoder", [False, True])
def test_static_gradients_and_complete_jpeg_are_supported(
    client, monkeypatch, permissive_decoder
):
    # Other application components, including the PDF renderer, can enable this.
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", permissive_decoder)
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="t"/></defs><rect fill="url( #t)"/></svg>'
    assert upload(client, "art.svg", svg, "attachment").status_code == 200
    assert (
        upload(
            client, "art.svg", svg.replace(b"#t", b"other.svg#t"), "attachment"
        ).status_code
        == 422
    )
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(buf, format="JPEG")
    assert upload(client, "art.jpg", buf.getvalue(), "attachment").status_code == 200
    assert (
        upload(client, "art.jpg", buf.getvalue()[:-2], "attachment").status_code == 422
    )
    assert ImageFile.LOAD_TRUNCATED_IMAGES is permissive_decoder


def test_relative_relationships_from_a_root_level_origin():
    from app.services.studio.package import _relationships, _rels

    entries = {"/_rels/aasx-origin.rels": _rels([("spec", "data.json")])}
    assert _relationships(entries, "/aasx-origin", set()) == [("spec", "/data.json")]


def test_import_distinguishes_check_target_from_source_version(client):
    data = unit()
    result = submit(client, {**data, "format": "json"})
    imported = upload(client, "unit.json", base64.b64decode(result["data"])).json()
    assert imported["source"]["targetBasis"] == "default"
    assert imported["source"]["target"] == "3.1"
    xml = submit(client, {**data, "format": "xml"})
    imported = upload(client, "unit.xml", base64.b64decode(xml["data"])).json()
    assert imported["source"]["targetBasis"] == "xml-namespace"
