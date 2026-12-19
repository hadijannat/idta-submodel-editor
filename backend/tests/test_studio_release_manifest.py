"""Check the immutable guide manifest and the published release endpoints."""

import gzip
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import (
    model_sources,
    models,
    published,
    releases,
    requirement_fields,
)
from app.services.studio.models import catalogue
import scripts.build_studio_guides as guides
from scripts.build_studio_guides import (
    CLIENT_PINS,
    client_contract,
    compile_client,
)

from .test_studio_published import MEASUREMENT as KEY

FUTURE = "02998@1.0.0"


def test_the_compiler_and_browser_use_the_same_contract():
    contract, pins = client_contract(published.summaries())
    assert CLIENT_PINS.read_text() == pins
    assert CLIENT_PINS.with_name("clientRelease.json").read_text() == contract


def test_the_field_support_report_is_compiled_with_the_contract():
    registry = published.summaries()
    files = compile_client(registry)
    text = files.support
    assert CLIENT_PINS.with_name("buyerFieldSupport.json").read_text() == text
    report = json.loads(text)
    contract = json.loads(files.contract)
    # Same release, same guides in the same order, and the digest of the very
    # field catalogue each count was taken from.
    assert report["version"] == contract["version"] == releases.CURRENT
    assert list(report["guides"]) == list(contract["buyerFields"])
    assert {
        code: guide["fieldsSha256"] for code, guide in report["guides"].items()
    } == contract["buyerFields"]
    assert {code: guide["release"] for code, guide in report["guides"].items()} == {
        code: entry["version"]
        for code, entry in releases.select(
            releases.CURRENT, catalogue(), registry
        ).items()
    }


def test_the_field_support_report_follows_a_changed_field_catalogue(monkeypatch):
    registry = published.summaries()
    before = json.loads(compile_client(registry).support)["guides"]
    compiled = requirement_fields.field_catalogue

    def without_the_last_field(code, entry):
        page = compiled(code, entry)
        return page.model_copy(update={"fields": page.fields[:-1]})

    monkeypatch.setattr(requirement_fields, "field_catalogue", without_the_last_field)
    files = compile_client(registry)
    after = json.loads(files.support)["guides"]
    contract = json.loads(files.contract)["buyerFields"]
    for code, guide in after.items():
        assert guide["fields"] == before[code]["fields"] - 1
        assert guide["fieldsSha256"] != before[code]["fieldsSha256"]
        assert guide["fieldsSha256"] == contract[code]


def _compile_installed_plans(monkeypatch, tmp_path):
    """Point the compiler's entry point at the installed plans and a copy of the client files."""
    outputs = {
        f.name: f.read_bytes() for f in guides.DIRECTORY.iterdir() if f.is_file()
    }
    registry = json.loads(outputs["index.json"])
    sizes = {
        item["key"]: item["bytes"]
        for item in json.loads(
            CLIENT_PINS.with_name("embeddedSources.json").read_text()
        )
    }
    sources = {
        entry["source"]: bytes(sizes[key])
        for key, entry in registry.items()
        if entry.get("embeddedModel")
    }
    monkeypatch.setattr(guides, "repository", lambda checkout: sources)
    monkeypatch.setattr(guides, "build", lambda files: outputs)
    client = tmp_path / "client"
    client.mkdir()
    for name in (
        "clientRelease.json",
        "buyerFieldSupport.json",
        "embeddedSources.json",
        CLIENT_PINS.name,
    ):
        (client / name).write_bytes(CLIENT_PINS.with_name(name).read_bytes())
    monkeypatch.setattr(guides, "CLIENT_PINS", client / CLIENT_PINS.name)
    return client, outputs


def test_compiler_projects_each_guide_once_for_both_client_files(monkeypatch, tmp_path):
    client, _ = _compile_installed_plans(monkeypatch, tmp_path)
    projected = []
    compile_fields = requirement_fields.fields_for_root

    def record_projection(code, entry, root):
        projected.append(code)
        return compile_fields(code, entry, root)

    monkeypatch.setattr(requirement_fields, "fields_for_root", record_projection)
    monkeypatch.setattr("sys.argv", ["build_studio_guides", str(tmp_path), "--check"])
    guides.main()
    contract = json.loads((client / "clientRelease.json").read_bytes())
    assert projected == list(contract["buyerFields"])


def test_compiler_writes_field_support_from_staged_plans(monkeypatch, tmp_path):
    client, outputs = _compile_installed_plans(monkeypatch, tmp_path)
    report = client / "buyerFieldSupport.json"
    installed = json.loads(report.read_bytes())["guides"][KEY]
    # Stage a different plan and its matching release pin, leaving the installed
    # files alone. Removing one leaf must also change the field list digest.
    name = KEY + ".json.gz"
    plan = json.loads(gzip.decompress(outputs[name]))
    children = plan["root"]["children"]
    leaf = next(
        c for c in children if c["element"]["idShort"] == "MeasurementTimestamp"
    )
    assert not leaf.get("children")
    children.remove(leaf)
    raw = models.compact(plan)
    outputs[name] = gzip.compress(raw)
    registry = json.loads(outputs["index.json"])
    registry[KEY]["planSha256"] = guides.digest(raw)
    outputs["index.json"] = models.compact(registry)
    # Keep the installed version readable under its original pin. If the
    # compiler falls back to it, the counts below must catch the stale leaf.
    read_guide = published.guide
    installed_guide = read_guide(KEY)
    monkeypatch.setattr(
        published,
        "guide",
        lambda code: installed_guide if code == KEY else read_guide(code),
    )
    pins = dict(releases.pins(releases.CURRENT))
    pins[KEY] = releases.release_pin(registry[KEY])
    monkeypatch.setattr(releases, "pins", lambda version: pins)
    monkeypatch.setattr(guides, "DIRECTORY", tmp_path / "plans")
    monkeypatch.setattr("sys.argv", ["build_studio_guides", str(tmp_path)])
    guides.main()

    staged = json.loads(report.read_bytes())["guides"][KEY]
    contract = json.loads((client / "clientRelease.json").read_bytes())
    assert staged["fields"] == installed["fields"] - 1
    assert staged["usable"] == installed["usable"] - 1
    assert staged["fieldsSha256"] != installed["fieldsSha256"]
    assert staged["fieldsSha256"] == contract["buyerFields"][KEY]


def test_compiler_check_requires_the_field_support_report(monkeypatch, tmp_path):
    client, _ = _compile_installed_plans(monkeypatch, tmp_path)
    report = client / "buyerFieldSupport.json"
    report.unlink()
    monkeypatch.setattr("sys.argv", ["build_studio_guides", str(tmp_path), "--check"])
    with pytest.raises(FileNotFoundError) as missing:
        guides.main()
    assert Path(missing.value.filename) == report
    assert not report.exists()


def test_the_compiler_check_refuses_a_field_support_report_that_differs(
    monkeypatch, tmp_path
):
    client, _ = _compile_installed_plans(monkeypatch, tmp_path)
    monkeypatch.setattr("sys.argv", ["build_studio_guides", str(tmp_path), "--check"])
    guides.main()
    report = client / "buyerFieldSupport.json"
    installed = report.read_text()
    changed = json.loads(installed)
    changed["guides"]["02021@1.0.3"]["usable"] += 1
    report.write_text(json.dumps(changed, indent=2) + "\n")
    with pytest.raises(SystemExit, match="buyer field support report differs"):
        guides.main()
    # Mirror the consistent edit accepted by fieldSupport in libraryIndex.test.ts.
    changed = json.loads(installed)
    entry = changed["guides"]["02021@1.0.3"]
    entry["operators"]["equals"] -= 1
    entry["excluded"][0]["reason"] = "typeMismatch"
    report.write_text(json.dumps(changed, indent=2) + "\n")
    with pytest.raises(SystemExit, match="buyer field support report differs"):
        guides.main()
    # Without --check the report is written again from the compiled fields.
    monkeypatch.setattr(guides, "DIRECTORY", tmp_path / "plans")
    monkeypatch.setattr("sys.argv", ["build_studio_guides", str(tmp_path)])
    guides.main()
    assert report.read_text() == installed
    assert (client / "clientRelease.json").read_bytes() == CLIENT_PINS.with_name(
        "clientRelease.json"
    ).read_bytes()


def test_a_staged_plan_must_match_its_own_index_before_pinning_fields():
    registry = published.summaries()
    staged = {code + ".json.gz": gzip.compress(b"{}") for code in registry}
    with pytest.raises(releases.ReleaseMismatch, match="Staged plan"):
        client_contract(registry, staged)
    with pytest.raises(releases.ReleaseMismatch, match="Staged plan"):
        compile_client(registry, staged)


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
