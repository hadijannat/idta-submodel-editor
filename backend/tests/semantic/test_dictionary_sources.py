# SPDX-License-Identifier: MPL-2.0
"""Dictionary source handling for SemanticService (settings patched, no env)."""

from __future__ import annotations

import asyncio
import json
import sqlite3

import pytest

from app.config import get_settings
from app.services.semantic import service as svc_mod
from app.services.semantic.dictionary_file import load_entries

REAL_IRDI = "0173-1#02-AAO677#002"


def make(monkeypatch, **update):
    base = dict(semantic_enabled=True, semantic_eclass_online_enabled=False)
    base.update(update)
    settings = get_settings().model_copy(update=base)
    monkeypatch.setattr(svc_mod, "get_settings", lambda: settings)
    return svc_mod.SemanticService()


def run(coro):
    return asyncio.run(coro)


def status(service, pid):
    info = {p.id: p for p in service.providers_info()}
    return info[pid]


def assert_error_no_path(service, pid, path):
    p = status(service, pid)
    assert p.status == "error"
    reason = p.reason or ""
    assert str(path) not in reason and path.name not in reason
    assert run(service.resolve(REAL_IRDI, pid, "en")) is None
    assert run(service.resolve("0173-1#02-AAA000#001", pid, "en")) is None


@pytest.mark.parametrize("kind", ["absent", "malformed", "suffix", "sqlite"])
def test_broken_sources_error_without_path(monkeypatch, tmp_path, kind):
    path = {
        "absent": tmp_path / "missing.json",
        "malformed": tmp_path / "bad.json",
        "suffix": tmp_path / "index.xml",
        "sqlite": tmp_path / "bad.sqlite",
    }[kind]
    if kind == "malformed":
        path.write_text("{not json", encoding="utf-8")
    elif kind == "suffix":
        path.write_text("<x/>", encoding="utf-8")
    elif kind == "sqlite":
        path.write_bytes(b"not a database at all")
    service = make(monkeypatch, eclass_index_path=path)
    assert_error_no_path(service, "eclass_offline", path)


def test_disabled_is_distinct(monkeypatch, tmp_path):
    path = tmp_path / "missing.json"
    service = make(
        monkeypatch, eclass_index_path=path, semantic_eclass_offline_enabled=False
    )
    p = status(service, "eclass_offline")
    assert p.status == "disabled"
    assert p.status != "error"


@pytest.mark.parametrize("env", ["production", "staging", "test"])
def test_demo_only_in_development(monkeypatch, env):
    service = make(monkeypatch, env=env, semantic_demo_enabled=True)
    assert svc_mod.DEMO_PROVIDER_ID not in {p.id for p in service.providers_info()}
    assert run(service.search("torque", "demo", None, "en", 10, 0)) == ([], 0)


def test_demo_explicit_no_bleed(monkeypatch, tmp_path):
    service = make(
        monkeypatch,
        env="development",
        semantic_demo_enabled=True,
        eclass_index_path=tmp_path / "none.json",
        iec_cdd_index_path=tmp_path / "none2.json",
    )
    demo = status(service, "demo")
    assert demo.demo is True
    demo_hits, demo_total = run(service.search("torque", "demo", None, "en", 50, 0))
    assert demo_hits and demo_total >= len(demo_hits)
    assert "urn:demo:torque" in {e.canonicalId for e in demo_hits}
    plain, total = run(service.search("torque", None, None, "en", 50, 0))
    assert plain == [] and total == 0
    for entry in demo_hits:
        assert entry.canonicalId.startswith("urn:demo:")
        assert entry.preferredName is None or isinstance(entry.preferredName, str)
        assert entry.labels is None or isinstance(entry.labels, dict)
        # Demo entries must never resolve through the aggregate (non-demo) path.
        assert run(service.resolve(entry.canonicalId, None, "en")) is None
        assert run(service.resolve(entry.canonicalId, "demo", "en")) is not None
    for pid in (None, "demo"):
        assert run(service.resolve(REAL_IRDI, pid, "en")) is None


CSV = (
    "canonical_id,canonical_iri,kind,preferred_name,definition,synonyms\n"
    'urn:mock:dict:width,urn:mock:iri:1,property,"{""en"":""Width"",""de"":""Breite""}",'
    'Plain note,"[""breadth"",""span""]"\n'
    'urn:mock:dict:meter,,unit,Meter,,"m, metre"\n'
)


def test_csv_multilingual_via_service(monkeypatch, tmp_path):
    path = tmp_path / "dict.csv"
    path.write_text(CSV, encoding="utf-8")
    service = make(monkeypatch, eclass_index_path=path)
    e = run(service.resolve("urn:mock:dict:width", "eclass_offline", "de"))
    assert e is not None
    assert e.preferredName == "Breite"
    assert e.labels == {"en": "Width", "de": "Breite"}
    assert e.definition == "Plain note"
    assert e.synonyms == ["breadth", "span"]
    en = run(service.resolve("urn:mock:dict:width", "eclass_offline", "en"))
    assert en is not None and en.preferredName == "Width"
    m = run(service.resolve("urn:mock:dict:meter", "eclass_offline", "en"))
    assert m is not None
    assert m.synonyms == ["m", "metre"] and m.kind == "unit"
    assert m.preferredName == "Meter"
    assert run(service.resolve(REAL_IRDI, "eclass_offline", "en")) is None


def test_json_vs_sqlite_match(monkeypatch, tmp_path):
    from scripts.semantic_import import build_index

    entries = load_entries(_csv(tmp_path))
    jpath = tmp_path / "d.json"
    jpath.write_text(json.dumps({"entries": entries}), encoding="utf-8")
    spath = tmp_path / "d.sqlite"
    build_index(spath, entries)
    sqlite3.connect(spath).close()
    a = make(monkeypatch, eclass_index_path=jpath)
    b = make(monkeypatch, eclass_index_path=spath)
    for ident in ("urn:mock:dict:width", "urn:mock:iri:1"):
        ra = run(a.resolve(ident, "eclass_offline", "en"))
        rb = run(b.resolve(ident, "eclass_offline", "en"))
        assert ra is not None and rb is not None
        assert ra.model_dump() == rb.model_dump()
    sa, _ = run(a.search("breite", "eclass_offline", None, "de", 10, 0))
    sb, _ = run(b.search("breite", "eclass_offline", None, "de", 10, 0))
    assert [e.canonicalId for e in sa] == [e.canonicalId for e in sb]
    assert run(a.resolve(REAL_IRDI, "eclass_offline", "en")) is None
    assert run(b.resolve(REAL_IRDI, "eclass_offline", "en")) is None


def _csv(tmp_path):
    p = tmp_path / "src.csv"
    p.write_text(CSV, encoding="utf-8")
    return p


@pytest.mark.parametrize(
    "rows",
    [
        [{"canonicalId": "A", "canonical_id": "B"}],
        [{"canonicalId": "A"}, {"canonicalId": "A"}],
        [
            {"canonicalId": "A", "canonicalIri": "urn:i"},
            {"canonicalId": "B", "canonicalIri": "urn:i"},
        ],
        [{"canonicalId": " A"}],
        [{"canonicalId": "A", "kind": "bogus"}],
        [{"canonicalId": "A", "preferredName": "{bad"}],
        [{"preferredName": "x"}],
    ],
)
def test_malformed_rows_rejected(monkeypatch, tmp_path, rows):
    path = tmp_path / "rows.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    with pytest.raises(ValueError):
        load_entries(path)
    service = make(monkeypatch, eclass_index_path=path)
    assert_error_no_path(service, "eclass_offline", path)


def _providers(monkeypatch, tmp_path):
    from scripts.semantic_import import build_index

    entries = load_entries(_csv(tmp_path))
    jpath = tmp_path / "p.json"
    jpath.write_text(json.dumps({"entries": entries}), encoding="utf-8")
    spath = tmp_path / "p.sqlite"
    build_index(spath, entries)
    return [make(monkeypatch, eclass_index_path=p) for p in (jpath, spath)]


def _ids(service, q, lang="en"):
    hits, total = run(service.search(q, "eclass_offline", None, lang, 10, 0))
    assert total >= len(hits)
    return [e.canonicalId for e in hits]


@pytest.mark.parametrize("q", ["en", "de"])
def test_language_keys_never_match(monkeypatch, tmp_path, q):
    for service in _providers(monkeypatch, tmp_path):
        assert _ids(service, q) == []


def test_english_query_hits_german_label(monkeypatch, tmp_path):
    for service in _providers(monkeypatch, tmp_path):
        assert _ids(service, "brei", "en") == ["urn:mock:dict:width"]
        assert _ids(service, "BREI wid") == ["urn:mock:dict:width"]


@pytest.mark.parametrize("q", ["urn:mock:dict:width", "urn:mock:iri:1"])
def test_literal_id_lookup_with_punctuation(monkeypatch, tmp_path, q):
    for service in _providers(monkeypatch, tmp_path):
        assert "urn:mock:dict:width" in _ids(service, q)


def test_build_index_rejects_id_iri_collision(tmp_path):
    from scripts.semantic_import import build_index

    entries = [
        {"canonicalId": "urn:x:a", "kind": "property", "preferredName": {"en": "A"}},
        {
            "canonicalId": "urn:x:b",
            "canonicalIri": "urn:x:a",
            "kind": "property",
            "preferredName": {"en": "B"},
        },
    ]
    with pytest.raises(ValueError):
        build_index(tmp_path / "c.sqlite", entries)
