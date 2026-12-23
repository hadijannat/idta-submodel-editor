# SPDX-License-Identifier: MPL-2.0
import asyncio
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app.services.semantic.release_meta import Expired, ReleaseMeta, sha256_private_file
from app.services.semantic.releases import ReleaseStore
from app.services.semantic.sqlite_provider import SQLiteSemanticProvider

NOW = datetime.now(timezone.utc)
SRC = "a" * 64
URI = {"eclass": "urn:demo:eclass:0001", "iec_cdd": "urn:demo:iec_cdd:0001"}


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "root"
    root.mkdir(mode=0o700)
    os.chmod(root, 0o700)
    return ReleaseStore(root)


def make(store, org="acme", provider="eclass", age=1, expired=False):
    base = store._base(org, provider, create=True)
    work = base / ".tmp"
    work.mkdir(mode=0o700)
    db = work / "semantic.sqlite"
    c = sqlite3.connect(db)
    c.executescript(
        "CREATE TABLE semantic_meta(key TEXT PRIMARY KEY, value TEXT);"
        "CREATE TABLE semantic_entries(id INTEGER PRIMARY KEY, canonical_id TEXT,"
        " canonical_iri TEXT, kind TEXT, preferred_name_json TEXT,"
        " definition_json TEXT, datatype_hint TEXT, unit_hint TEXT,"
        " synonyms_json TEXT);"
        "CREATE VIRTUAL TABLE semantic_fts USING fts5(name);"
    )
    c.executemany(
        "INSERT INTO semantic_meta VALUES(?,?)",
        [("source_sha256", SRC), ("provider", provider)],
    )
    c.execute(
        "INSERT INTO semantic_entries VALUES(1,?,?,'property',?,NULL,NULL,NULL,NULL)",
        (URI[provider], URI[provider], json.dumps({"en": "Demo widget"})),
    )
    c.execute("INSERT INTO semantic_fts(rowid, name) VALUES(1,'Demo widget')")
    c.commit()
    c.close()
    os.chmod(db, 0o600)
    built = NOW - timedelta(days=age + (2 if expired else 0))
    exp = NOW - timedelta(days=1) if expired else NOW + timedelta(days=30)
    meta = ReleaseMeta.create(
        org=org,
        provider=provider,
        version=f"v{age}",
        licence_id="demo-lic",
        rights="internal-use",
        built_at=built,
        expires_at=exp,
        source_sha256=SRC,
        index_sha256=sha256_private_file(db),
        entry_count=1,
    )
    fd = os.open(work / "release.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.write(fd, meta.model_dump_json().encode())
    os.close(fd)
    os.rename(work, base / meta.release_id)
    return meta


def test_load_and_sqlite_access(store):
    m = make(store)
    store.activate("acme", "eclass", m.release_id)
    meta, db = store.active("acme", "eclass")
    p = SQLiteSemanticProvider("eclass", "eCl@ss", db)
    assert p.status() == ("ready", None)
    e = asyncio.run(p.resolve(URI["eclass"], "en"))
    assert e and e.canonicalId == URI["eclass"]
    hits, total = asyncio.run(p.search("widget", None, "en", 10, 0))
    assert total == 1 and hits[0].preferredName == "Demo widget"


def test_scope_isolation(store):
    m = make(store)
    with pytest.raises((FileNotFoundError, ValueError)):
        store.load("other", "eclass", m.release_id)
    make(store, provider="iec_cdd")
    with pytest.raises(FileNotFoundError):
        store.load("acme", "iec_cdd", m.release_id)
    base = store._base("acme", "iec_cdd")
    os.rename(store._base("acme", "eclass") / m.release_id, base / m.release_id)
    with pytest.raises(ValueError):
        store.load("acme", "iec_cdd", m.release_id)


def test_tamper_case_symlink_hash(store, tmp_path):
    m = make(store)
    store.activate("acme", "eclass", m.release_id)
    db = store._base("acme", "eclass") / m.release_id / "semantic.sqlite"
    with open(db, "ab") as f:
        f.write(b"x")
    assert store.health("acme", "eclass") == "invalid"
    for bad in ("Acme", "ACME"):
        with pytest.raises(ValueError):
            store.load(bad, "eclass", m.release_id)
    with pytest.raises(ValueError):
        store.load("acme", "ECLASS", m.release_id)
    link = "b" * 64
    os.symlink(tmp_path, store._base("acme", "eclass") / link)
    with pytest.raises(ValueError):
        store.load("acme", "eclass", link)
    for bad in ("xyz", "A" * 64, "../" + "a" * 61):
        with pytest.raises(ValueError):
            store.activate("acme", "eclass", bad)


def test_expired(store):
    m = make(store, expired=True)
    with pytest.raises(Expired):
        store.activate("acme", "eclass", m.release_id)
    store.load("acme", "eclass", m.release_id, current=False)


def test_activate_noop_order_list_rollback(store):
    a, b = make(store, age=2), make(store, age=1)
    assert [x.release_id for x in store.list("acme", "eclass")] == [
        b.release_id,
        a.release_id,
    ]
    store.activate("acme", "eclass", a.release_id)
    store.activate("acme", "eclass", b.release_id)
    store.activate("acme", "eclass", b.release_id)  # no-op keeps history
    assert len(store.list("acme", "eclass")) == 2
    assert store.rollback("acme", "eclass").release_id == a.release_id
    assert store.active("acme", "eclass")[0].release_id == a.release_id


def test_crash_during_replace(store, monkeypatch):
    a, b = make(store, age=2), make(store, age=1)
    store.activate("acme", "eclass", a.release_id)

    def boom(*_):
        raise OSError("crash")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.activate("acme", "eclass", b.release_id)
    monkeypatch.undo()
    assert store.active("acme", "eclass")[0].release_id == a.release_id
    assert not [
        n for n in os.listdir(store._base("acme", "eclass")) if n.endswith(".tmp")
    ]


def test_health_missing(store):
    assert store.health("acme", "eclass") == "missing"
    make(store)
    assert store.health("acme", "eclass") == "missing"
    with pytest.raises(ValueError):
        store.rollback("acme", "eclass")
