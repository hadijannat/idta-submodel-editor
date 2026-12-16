"""Protect saved drafts when installed guide resources change between releases."""

import base64
import gzip
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import models, published, releases
from app.services.studio.models import catalogue
from scripts.build_studio_guides import CLIENT_PINS, client_contract

from .test_studio import REVIEW, buyer, submit, unit, upload
from .test_studio_published import product

KEY = "02029-1@1.0.2"
FUTURE = "02998@1.0.0"


def test_the_compiler_and_browser_use_the_same_contract():
    contract, pins = client_contract(published.summaries())
    assert CLIENT_PINS.read_text() == pins
    assert CLIENT_PINS.with_name("clientRelease.json").read_text() == contract


def test_v1_does_not_depend_on_quick_starts_added_in_v2(monkeypatch):
    title, version, _ = models.TEMPLATES["02066"]
    monkeypatch.setitem(
        models.TEMPLATES, "02066", (title, version, "unavailable.json.gz")
    )
    models._quick_start.cache_clear()
    client = TestClient(app)
    try:
        assert client.get("/api/studio/templates?guides=v2").status_code == 503
        response = client.get("/api/studio/templates")
        assert response.status_code == 200
        assert set(response.json()) == {"02006", "02003", "02004"}
    finally:
        models._quick_start.cache_clear()


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (None, "cannot be read"),
        (b"damaged", "cannot be read"),
        (gzip.compress(b"{}"), "does not match"),
    ],
)
def test_missing_or_changed_plan_file_has_a_retryable_service_error(
    monkeypatch, tmp_path, payload, message
):
    published.summaries()
    published.plan_bytes.cache_clear()
    monkeypatch.setattr(published, "DIRECTORY", tmp_path)
    if payload is not None:
        (tmp_path / (KEY + ".json.gz")).write_bytes(payload)
    response = TestClient(app).get("/api/studio/guides/" + KEY)
    assert response.status_code == 503
    assert message in response.text and str(tmp_path) not in response.text


def test_a_staged_guide_does_not_change_any_released_client(monkeypatch, tmp_path):
    entries = published.summaries()
    client = TestClient(app)
    path = "/api/studio/templates"
    baseline = {
        version: client.get(path, params={"guides": version}).content
        for version in ("v1", "v2", "v3", "v4", "v5", "v6")
    }
    staged = {**entries, FUTURE: {**entries[KEY], "key": FUTURE, "number": "02998"}}
    with pytest.raises(releases.ReleaseMismatch, match="new client release"):
        client_contract(staged)
    (tmp_path / "index.json").write_text(json.dumps(staged))
    monkeypatch.setattr(published, "DIRECTORY", tmp_path)
    published._index.cache_clear()
    try:
        for version, original in baseline.items():
            response = client.get(path, params={"guides": version})
            assert response.status_code == 200
            assert response.content == original
        assert client.get("/api/studio/guides/" + FUTURE).status_code == 404
        assert FUTURE not in published.summaries()
    finally:
        published._index.cache_clear()


@pytest.mark.parametrize("damage", ["missing", "key", "digest"])
def test_a_changed_plan_never_replaces_the_released_one(monkeypatch, damage):
    entries = published.summaries().copy()
    if damage == "missing":
        del entries[KEY]
    else:
        changes = {"key": FUTURE} if damage == "key" else {"planSha256": "0" * 64}
        entries[KEY] = {**entries[KEY], **changes}
    with pytest.raises(releases.ReleaseMismatch):
        client_contract(entries)
    monkeypatch.setattr(published, "summaries", lambda: entries)
    published.plan_bytes.cache_clear()
    client = TestClient(app)
    assert client.get("/api/studio/templates?guides=v2").status_code == 200
    for version in ("v3", "v6"):
        assert client.get(f"/api/studio/templates?guides={version}").status_code == 503
    response = client.get("/api/studio/guides/" + KEY)
    assert response.status_code == (404 if damage == "missing" else 503)


def test_quick_starts_and_previously_released_keys_cannot_be_substituted(
    monkeypatch, tmp_path: Path
):
    quick = {**catalogue(), "02066": {**catalogue()["02066"], "sha256": "0" * 64}}
    assert "02066" not in releases.select("v1", quick, {})
    with pytest.raises(releases.ReleaseMismatch, match="quick start"):
        releases.select("v2", quick, {})
    mislabeled = {**catalogue(), "02066": {**catalogue()["02066"], "version": "2.0"}}
    with pytest.raises(releases.ReleaseMismatch, match="quick start"):
        releases.select("v2", mislabeled, {})
    manifest = json.loads(releases.MANIFEST.read_bytes())
    manifest["v6"][KEY] = "0" * 64
    file = tmp_path / "releases.json"
    file.write_text(json.dumps(manifest))
    monkeypatch.setattr(releases, "MANIFEST", file)
    releases._contracts.cache_clear()
    try:
        with pytest.raises(releases.ReleaseMismatch, match="repeats"):
            releases.pins("v6")
    finally:
        releases._contracts.cache_clear()


@pytest.fixture
def isolated_review_index():
    """Simulate a fresh service process with a different set of resources."""

    def reset():
        published._index.cache_clear()
        published.guide.cache_clear()
        published.plan_bytes.cache_clear()
        models._guide_index.cache_clear()
        models._quick_start.cache_clear()

    reset()
    yield reset
    reset()


def test_staged_template_cannot_pass_as_an_unknown_extension(
    monkeypatch, tmp_path, isolated_review_index
):
    client = TestClient(app)
    payload = {**unit(), "buyer": {**buyer("definitions"), "template": "any"}}
    payload["environment"].pop("conceptDescriptions", None)
    reference = payload["environment"]["submodels"][0]["semanticId"]
    reference["keys"][0]["value"] = "urn:example:staged-guide"
    previous = submit(client, payload)
    assert previous["ready"]
    payload["expectedSha256"] = previous["sha256"]
    assert client.post(REVIEW + "?kind=delivery", json=payload).status_code == 200
    staged = {
        **published.summaries()[KEY],
        "number": "02998",
        "key": FUTURE,
        "reference": reference,
        "semanticId": reference["keys"][0]["value"],
    }
    (tmp_path / "index.json").write_text(
        json.dumps({**published.summaries(), FUTURE: staged})
    )
    monkeypatch.setattr(published, "DIRECTORY", tmp_path)
    isolated_review_index()
    report = submit(client, payload)
    assert not report["ready"] and "data" not in report
    assert any(
        i["severity"] == "error" and "unreleased" in i["message"]
        for i in report["issues"]
    )
    batch = client.post(REVIEW + "?kind=batch", json={"rows": [payload]})
    assert batch.status_code == 200 and batch.json()["count"] == 0
    assert not batch.json()["products"][0]["report"]["ready"]
    assert client.post(REVIEW + "?kind=delivery", json=payload).status_code == 422
    reference["keys"][0]["value"] = "urn:example:unknown-extension"
    unknown = submit(client, payload)
    assert unknown["ready"]
    assert any("No pinned template" in i["message"] for i in unknown["issues"])


@pytest.mark.parametrize("damage", ["quick-source", "missing-guide"])
def test_direct_review_rejects_an_incomplete_release(
    monkeypatch, tmp_path, isolated_review_index, damage
):
    client = TestClient(app)
    payload = {**unit(), "buyer": buyer("definitions")}
    original = submit(client, payload)
    assert original["ready"]
    payload["expectedSha256"] = original["sha256"]
    if damage == "quick-source":
        title, version, source = models.TEMPLATES["02003"]
        raw = gzip.decompress((models.RESOURCES / source).read_bytes())
        replacement = tmp_path / source
        replacement.write_bytes(gzip.compress(raw + b"\n"))
        monkeypatch.setitem(
            models.TEMPLATES, "02003", (title, version, str(replacement))
        )
    else:
        entries = published.summaries().copy()
        del entries[KEY]
        (tmp_path / "index.json").write_text(json.dumps(entries))
        monkeypatch.setattr(published, "DIRECTORY", tmp_path)
    isolated_review_index()
    for kind in ("product", "delivery", "batch"):
        body = {"rows": [payload]} if kind == "batch" else payload
        result = client.post(REVIEW + "?kind=" + kind, json=body)
        assert result.status_code == 503 and "data" not in result.json()
        assert str(tmp_path) not in result.text
    opened = upload(client, "product.json", json.dumps(payload["environment"]).encode())
    assert opened.status_code == 503
    assert client.get("/api/studio/templates?guides=v6").status_code == 503


@pytest.mark.parametrize("other_has_same_id", [False, True])
def test_shared_released_guides_require_one_exact_declared_id(
    monkeypatch, isolated_review_index, other_has_same_id
):
    client = TestClient(app)
    payload = {**unit(), "buyer": buyer("definitions")}
    original = submit(client, payload)
    assert original["ready"]
    sm = payload["environment"]["submodels"][0]
    declared = sm["administration"]["templateId"]
    # Model a later client release with a second fully pinned guide. The
    # alternate plan must never be needed to decide the product's identity.
    other = {
        **published.summaries()[KEY],
        "key": FUTURE,
        "number": "02998",
        "version": "1.0.0",
        "semanticId": models.semantic(sm),
        "reference": sm["semanticId"],
        "templateId": declared if other_has_same_id else None,
    }
    installed = {**published.summaries(), FUTURE: other}
    pins = releases.pins
    current = {**pins(releases.CURRENT), FUTURE: releases.release_pin(other)}
    monkeypatch.setattr(
        releases,
        "pins",
        lambda version: current if version == releases.CURRENT else pins(version),
    )
    monkeypatch.setattr(published, "summaries", lambda: installed)
    isolated_review_index()

    if other_has_same_id:
        assert models.template_of(sm) is None
        assert not submit(client, payload)["ready"]
    else:
        assert models.template_of(sm) == "02006"
        report = submit(client, payload)
        assert report["ready"] and report["sha256"] == original["sha256"]
        payload["expectedSha256"] = original["sha256"]
        assert client.post(REVIEW + "?kind=delivery", json=payload).status_code == 200
        batch = client.post(REVIEW + "?kind=batch", json={"rows": [payload]})
        assert batch.json()["count"] == 1
        opened = upload(client, "saved.aasx", base64.b64decode(original["data"]))
        assert not [
            i for i in opened.json()["source"]["issues"] if i["severity"] == "error"
        ]

    sm["administration"]["templateId"] = "urn:example:unrelated"
    assert models.template_of(sm) is None
    assert not submit(client, payload)["ready"]
    del sm["administration"]["templateId"]
    assert models.template_of(sm) is None
    assert not submit(client, payload)["ready"]


@pytest.mark.parametrize("declared", [True, False])
def test_staged_identity_cannot_silently_select_a_released_guide(
    monkeypatch, tmp_path, isolated_review_index, declared
):
    client = TestClient(app)
    payload = {**unit(), "buyer": buyer("definitions")}
    sm = payload["environment"]["submodels"][0]
    template_id = sm["administration"]["templateId"]
    if not declared:
        del sm["administration"]["templateId"]
    previous = submit(client, payload)
    assert previous["ready"]
    payload["expectedSha256"] = previous["sha256"]
    assert client.post(REVIEW + "?kind=delivery", json=payload).status_code == 200
    staged = {
        **published.summaries()[KEY],
        "number": "02998",
        "key": FUTURE,
        "reference": sm["semanticId"],
        "semanticId": models.semantic(sm),
        "templateId": template_id if declared else "urn:future:template",
    }
    (tmp_path / "index.json").write_text(
        json.dumps({**published.summaries(), FUTURE: staged})
    )
    monkeypatch.setattr(published, "DIRECTORY", tmp_path)
    isolated_review_index()

    # There is no staged plan on disk. A matching identity alone must block
    # delivery without fetching that plan or revealing the staged source.
    assert FUTURE not in published.summaries()
    assert client.get("/api/studio/guides/" + FUTURE).status_code == 404
    report = submit(client, payload)
    assert not report["ready"] and "data" not in report
    assert FUTURE not in json.dumps(report)
    assert any(
        item["path"] == "submodels[0].administration.templateId"
        and item["severity"] == "error"
        for item in report["issues"]
    )
    batch = client.post(REVIEW + "?kind=batch", json={"rows": [payload]})
    assert batch.status_code == 200 and batch.json()["count"] == 0
    assert client.post(REVIEW + "?kind=delivery", json=payload).status_code == 422
    inspection = upload(client, "old.aasx", base64.b64decode(previous["data"]))
    assert inspection.status_code == 200
    assert any(
        item["path"] == "submodels[0].administration.templateId"
        and item["severity"] == "error"
        for item in inspection.json()["source"]["issues"]
    )
    if not declared:
        # A supplied template ID distinguishes the two otherwise identical
        # references. Only the released identity may proceed.
        sm["administration"]["templateId"] = template_id
        assert submit(client, payload)["ready"]
        sm["administration"]["templateId"] = "urn:future:template"
        assert not submit(client, payload)["ready"]


def test_staged_candidates_respect_the_full_reference_and_all_matching_entries(
    monkeypatch, tmp_path, isolated_review_index
):
    released = published.summaries()
    entry = released[KEY]
    reference = entry["reference"]
    assert entry["templateId"] is None
    sm = {"semanticId": reference}
    alternate = {
        "type": "ModelReference",
        "keys": [{"type": "Submodel", "value": entry["semanticId"]}],
    }
    assert alternate != reference

    def staged(key, ref):
        return {**entry, "number": key.split("@")[0], "key": key, "reference": ref}

    index = {**released, FUTURE: staged(FUTURE, alternate)}
    path = tmp_path / "index.json"
    path.write_text(json.dumps(index))
    monkeypatch.setattr(published, "DIRECTORY", tmp_path)
    isolated_review_index()
    assert models.template_of(sm) == KEY
    declared = {**sm, "administration": {"templateId": "urn:example:supplier"}}
    assert models.template_of(declared) == KEY
    assert models.template_of({"semanticId": alternate}) is None

    second = "02998@1.0.1"
    index[second] = staged(second, reference)
    path.write_text(json.dumps(index))
    isolated_review_index()
    assert models.template_of(sm) is None
    assert models.template_of(declared) is None
    assert published.summaries() == released


@pytest.mark.parametrize("damage", ["missing", "corrupt", "substituted"])
def test_failed_plan_keeps_other_checked_products_and_batch_manifest(
    monkeypatch, tmp_path, isolated_review_index, damage
):
    client = TestClient(app)
    affected = product(KEY)
    assert submit(client, affected)["ready"]
    rows = [unit("before"), affected, unit("after")]
    (tmp_path / "index.json").write_text(json.dumps(published.summaries()))
    if damage != "missing":
        bad = b"damaged" if damage == "corrupt" else gzip.compress(b"{}")
        (tmp_path / (KEY + ".json.gz")).write_bytes(bad)
    monkeypatch.setattr(published, "DIRECTORY", tmp_path)
    isolated_review_index()

    assert client.post(REVIEW, json=affected).status_code == 503
    response = client.post(REVIEW + "?kind=batch", json={"rows": rows})
    assert response.status_code == 200 and str(tmp_path) not in response.text
    result = response.json()
    assert result["count"] == 2
    before, failed, after = result["products"]
    assert failed["index"] == 2 and "file" not in failed
    assert not failed["report"]["ready"]
    problem = failed["report"]["issues"][0]
    assert problem["severity"] == "error" and problem["group"] == "template"
    assert "guide" in problem["message"] and str(tmp_path) not in problem["message"]
    with ZipFile(io.BytesIO(base64.b64decode(result["data"]))) as package:
        assert set(package.namelist()) == {
            "manifest.json",
            before["file"],
            after["file"],
        }
        assert (
            json.loads(package.read("manifest.json"))["products"] == result["products"]
        )
        for entry in (before, after):
            data = package.read(entry["file"])
            assert entry["report"]["ready"]
            assert hashlib.sha256(data).hexdigest() == entry["report"]["sha256"]


@pytest.mark.parametrize(
    "change",
    [
        {"semanticId": "urn:example:different-source"},
        {"reference": {"keys": []}},
        {"templateId": "urn:example:different-template"},
        {"sourceId": "urn:example:different-reserved-id"},
        {"sha256": "0" * 64},
        {"omittedDefinitions": ["urn:example:definition"]},
    ],
)
def test_a_changed_identity_cannot_bypass_a_released_plan(
    monkeypatch, isolated_review_index, change
):
    client = TestClient(app)
    affected = product(KEY)
    affected.pop("buyer")
    del affected["environment"]["submodels"][0]["submodelElements"]
    report = submit(client, affected)
    assert not report["ready"]
    assert any("MeasuredValue" in i["message"] for i in report["issues"])
    entries = published.summaries().copy()
    entries[KEY] = {**entries[KEY], **change}
    monkeypatch.setattr(published, "summaries", lambda: entries)
    isolated_review_index()
    response = client.post(REVIEW, json=affected)
    assert response.status_code == 503 and "data" not in response.json()
    assert client.get("/api/studio/templates?guides=v2").status_code == 200
    assert client.get("/api/studio/templates?guides=v6").status_code == 503
    assert client.get("/api/studio/guides/" + KEY).status_code == 503
    opened = upload(
        client, "incomplete.json", json.dumps(affected["environment"]).encode()
    )
    assert opened.status_code == 503
    with pytest.raises(releases.ReleaseMismatch):
        client_contract(entries)


def test_missing_source_id_cannot_crash_inspection(monkeypatch, isolated_review_index):
    entries = published.summaries().copy()
    entries[KEY] = entries[KEY].copy()
    del entries[KEY]["sourceId"]
    monkeypatch.setattr(published, "summaries", lambda: entries)
    data = json.dumps(unit()["environment"]).encode()
    client = TestClient(app)
    assert upload(client, "nameplate.json", data).status_code == 503


def test_display_copy_and_index_order_are_independent_of_plan_identity():
    original = published.summaries()[KEY]
    revised = dict(reversed(list(original.items())))
    revised["titleDe"] = "Messwert"
    revised["start"] = ["New text", "Neuer Text"]
    assert releases.release_pin(revised) == releases.release_pin(original)
