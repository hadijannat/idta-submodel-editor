"""Check the immutable guide manifest and the published release endpoints."""

import gzip
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import model_sources, models, published, releases
from app.services.studio.models import catalogue
from scripts.build_studio_guides import CLIENT_PINS, client_contract

from .test_studio_published import MEASUREMENT as KEY

FUTURE = "02998@1.0.0"


def test_the_compiler_and_browser_use_the_same_contract():
    contract, pins = client_contract(published.summaries())
    assert CLIENT_PINS.read_text() == pins
    assert CLIENT_PINS.with_name("clientRelease.json").read_text() == contract


def test_a_staged_plan_must_match_its_own_index_before_pinning_fields():
    registry = published.summaries()
    staged = {code + ".json.gz": gzip.compress(b"{}") for code in registry}
    with pytest.raises(releases.ReleaseMismatch, match="Staged plan"):
        client_contract(registry, staged)


def test_v1_does_not_depend_on_quick_starts_added_in_v2(monkeypatch):
    title, version, _ = models.TEMPLATES["02066"]
    monkeypatch.setitem(
        models.TEMPLATES, "02066", (title, version, "unavailable.json.gz")
    )
    model_sources.quick_start.cache_clear()
    client = TestClient(app)
    try:
        assert client.get("/api/studio/templates?guides=v2").status_code == 503
        response = client.get("/api/studio/templates")
        assert response.status_code == 200
        assert set(response.json()) == {"02006", "02003", "02004"}
    finally:
        model_sources.quick_start.cache_clear()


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
