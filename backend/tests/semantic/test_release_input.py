# SPDX-License-Identifier: MPL-2.0
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app.services.semantic import releases
from app.services.semantic.prepare import build_snapshot
from app.services.semantic.release_meta import (
    Expired,
    ReleaseMeta,
    sha256_private_file,
)

E = "urn:demo:eclass:"
H = "a" * 64


def _work(tmp_path):
    w = tmp_path / "work"
    w.mkdir(mode=0o700)
    os.chmod(w, 0o700)
    return w


def _src(tmp_path, name, data: bytes):
    p = tmp_path / name
    p.write_bytes(data)
    return p, hashlib.sha256(data).hexdigest()


def _json(entries):
    return json.dumps(entries, ensure_ascii=False).encode()


ENTRIES = [
    {
        "canonicalId": E + "p1",
        "kind": "property",
        "preferredName": {"en": "Length", "de": "Länge", "ja": "長さ"},
        "allowedValues": [{"value": "a", "id": E + "v1", "label": "Ä"}],
    },
    {
        "canonicalId": E + "p0",
        "kind": "property",
        "deprecated": True,
        "replacementId": E + "p1",
    },
    {"canonicalId": E + "c1", "kind": "class", "propertyIds": [E + "p1"]},
]


def test_json_roundtrip_unicode_details_and_cleanup(tmp_path):
    w = _work(tmp_path)
    src, sha = _src(tmp_path, "in.json", _json(ENTRIES))
    before = src.read_bytes()
    digest, count = build_snapshot(w, src, "eclass", sha)
    assert count == 3 and src.read_bytes() == before
    assert sorted(p.name for p in w.iterdir()) == ["semantic.sqlite"]
    out = w / "semantic.sqlite"
    assert os.stat(out).st_mode & 0o777 == 0o600
    assert digest == sha256_private_file(out)
    con = sqlite3.connect(out)
    meta = dict(con.execute("SELECT key, value FROM semantic_meta"))
    det = {c: json.loads(d) for c, d in con.execute("SELECT * FROM semantic_details")}
    con.close()
    assert meta == {"provider": "eclass", "source_sha256": sha}
    assert det[E + "p0"] == {"deprecated": True, "replacementId": E + "p1"}
    assert det[E + "p1"]["allowedValues"][0]["label"] == "Ä"


def test_csv_multilingual_and_typed_columns(tmp_path):
    iec = "urn:demo:iec_cdd:"
    rows = (
        "canonicalId,kind,preferredName,deprecated,propertyIds\n"
        f'{iec}p1,property,"{{""en"":""Mass"",""fr"":""Masse""}}",false,\n'
        f'{iec}c1,class,Klasse,,"[""{iec}p1""]"\n'
    ).encode("utf-8-sig")
    src, sha = _src(tmp_path, "in.csv", rows)
    _, count = build_snapshot(_work(tmp_path), src, "iec_cdd", sha)
    assert count == 2


@pytest.mark.parametrize(
    "bad",
    [
        {"canonicalId": "urn:other:x", "kind": "property"},
        {"canonicalId": E + "x", "kind": "property", "unitId": "urn:demo:iec_cdd:u"},
        {"canonicalId": E + "x", "kind": "property", "deprecated": "yes"},
        {"canonicalId": E + "x", "kind": "property", "surprise": 1},
        {"canonicalId": E + "x", "kind": "class", "propertyIds": [E + "nope"]},
        {"canonicalId": E + "x", "kind": "class", "allowedValues": [{"value": "a"}]},
        {
            "canonicalId": E + "x",
            "kind": "property",
            "allowedValues": [{"value": "a"}, {"value": "a"}],
        },
        {"canonicalId": E + "x", "kind": "property", "replacementId": E + "y"},
    ],
)
def test_rejects_invalid_details(tmp_path, bad):
    src, sha = _src(tmp_path, "in.json", _json([bad, {"canonicalId": E + "y"}]))
    w = _work(tmp_path)
    with pytest.raises(ValueError):
        build_snapshot(w, src, "eclass", sha)
    assert not (w / "snapshot.json").exists()


def test_sha_and_provider_and_work_boundaries(tmp_path):
    src, sha = _src(tmp_path, "in.json", _json(ENTRIES))
    w = _work(tmp_path)
    for s in ("b" * 64, sha.upper(), sha[:-1], ""):
        with pytest.raises(ValueError):
            build_snapshot(w, src, "eclass", s)
    with pytest.raises(ValueError):
        build_snapshot(w, src, "other", sha)
    os.chmod(w, 0o750)
    with pytest.raises(ValueError, match="private"):
        build_snapshot(w, src, "eclass", sha)
    os.chmod(w, 0o700)
    (w / "x").write_text("")
    with pytest.raises(ValueError, match="empty"):
        build_snapshot(w, src, "eclass", sha)


def test_symlink_source_rejected(tmp_path):
    src, sha = _src(tmp_path, "in.json", _json(ENTRIES))
    link = tmp_path / "link.json"
    link.symlink_to(src)
    with pytest.raises(ValueError, match="Symlink"):
        build_snapshot(_work(tmp_path), link, "eclass", sha)


def _fields(**kw):
    now = datetime(2024, 1, 1, tzinfo=timezone.utc)
    base = dict(
        org="acme",
        provider="eclass",
        version="15.0",
        licence_id="L-1",
        rights="internal-use",
        built_at=now,
        expires_at=now + timedelta(days=1),
        source_sha256=H,
        index_sha256="b" * 64,
        entry_count=1,
    )
    return {**base, **kw}


def test_release_meta_content_addressed_and_unique_fields():
    m = ReleaseMeta.create(**_fields())
    assert ReleaseMeta.model_validate(m.model_dump()) == m
    with pytest.raises(ValueError):
        ReleaseMeta.model_validate({**m.model_dump(), "version": "16"})
    with pytest.raises(ValueError):
        ReleaseMeta.create(**_fields(), release_id=H)
    with pytest.raises(ValueError):
        ReleaseMeta.create(**_fields(extra="x"))
    for bad in (dict(org="Acme"), dict(entry_count=0), dict(source_sha256="A" * 64)):
        with pytest.raises(ValueError):
            ReleaseMeta.create(**_fields(**bad))


def test_release_meta_utc_and_expiry():
    cet = timezone(timedelta(hours=1))
    with pytest.raises(ValueError):
        ReleaseMeta.create(**_fields(built_at=datetime(2024, 1, 1, tzinfo=cet)))
    with pytest.raises(ValueError):
        ReleaseMeta.create(**_fields(expires_at=_fields()["built_at"]))
    m = ReleaseMeta.create(**_fields())
    with pytest.raises(Expired):
        m.require_current(m.expires_at)
    with pytest.raises(ValueError):
        m.require_current(datetime(2024, 1, 1))
    assert m.require_current(m.built_at) is m


def test_sha256_private_file_permissions(tmp_path):
    p = tmp_path / "f"
    p.write_bytes(b"x")
    os.chmod(p, 0o644)
    with pytest.raises(ValueError):
        sha256_private_file(p)
    os.chmod(p, 0o600)
    assert sha256_private_file(p) == hashlib.sha256(b"x").hexdigest()


_A = '{"canonicalId":"urn:demo:eclass:a","kind":"property"'


@pytest.mark.parametrize(
    "name,raw",
    [
        (
            "in.json",
            b'[{"canonicalId":"urn:demo:eclass:a","canonicalId":"urn:demo:eclass:b"}]',
        ),
        ("in.json", ("[" + _A + ',"preferredName":{"en":"x","en":"y"}}]').encode()),
        (
            "in.json",
            ("[" + _A + ',"allowedValues":[{"value":"a","label":NaN}]}]').encode(),
        ),
        (
            "in.json",
            ("[" + _A + ',"allowedValues":[{"value":"a","label":1e999}]}]').encode(),
        ),
        ("in.json", ('{"entries":[' + _A + '}],"x":1}').encode()),
        ("in.json", b'[{"canonicalId":'),
        ("in.json", ("[" + _A.replace("property", "bogus") + "}]").encode()),
        ("in.json", b'[{"canonicalId":"0112//2///61360_7#CBA031#001"}]'),
        (
            "in.json",
            b'[{"canonicalId":"urn:demo:eclass:c","kind":"class",'
            b'"propertyIds":["urn:demo:eclass:missing"]}]',
        ),
        (
            "in.json",
            b'[{"canonicalId":"urn:demo:eclass:c","kind":"class"},'
            b'{"canonicalId":"urn:demo:eclass:p","deprecated":true,'
            b'"replacementId":"urn:demo:eclass:c"}]',
        ),
        ("in.csv", b"canonicalId,canonicalId\nurn:demo:eclass:a,urn:demo:eclass:a\n"),
        ("in.csv", b"canonicalId,,kind\nurn:demo:eclass:a,x,property\n"),
        ("in.csv", b"canonicalId,kind\nurn:demo:eclass:a\n"),
        ("in.csv", b"canonicalId,deprecated\nurn:demo:eclass:a,maybe\n"),
    ],
)
def test_rejects_strict_input(tmp_path, name, raw):
    src, sha = _src(tmp_path, name, raw)
    w = _work(tmp_path)
    with pytest.raises(ValueError):
        build_snapshot(w, src, "eclass", sha)
    assert list(w.iterdir()) in ([], [w / "semantic.sqlite"])
    assert not any(p.name.startswith("snapshot") for p in w.iterdir())


@pytest.mark.parametrize(
    "provider,cid,ok",
    [
        ("eclass", "0173-1#02-AAO677#004", True),
        ("iec_cdd", "0112//2///61360_7#CBA031#001", True),
        ("eclass", "0173-1#02-AAO677#04", False),
        ("eclass", "0173-1#02-aao677#004", False),
        ("eclass", "0173-1#02-AAO677#004 ", False),
        ("iec_cdd", "0112/2///61360_7#CAA000#001", True),
        ("iec_cdd", "0112///2///61360_7#CAA000#001", False),
        ("iec_cdd", "0112/2///61360_7#CAA000#01", False),
        ("iec_cdd", "0112//2///61360_7#CBA031#001x", False),
    ],
)
def test_exact_idta_irdi_forms(tmp_path, provider, cid, ok):
    src, sha = _src(
        tmp_path, "in.json", _json([{"canonicalId": cid, "kind": "property"}])
    )
    w = _work(tmp_path)
    if ok:
        assert build_snapshot(w, src, provider, sha)[1] == 1
    else:
        with pytest.raises(ValueError):
            build_snapshot(w, src, provider, sha)


def test_write_all_short_then_zero(monkeypatch):
    calls = []

    def fake_write(fd, view):
        calls.append(bytes(view))
        return 2 if len(calls) == 1 else 0

    monkeypatch.setattr(releases.os, "write", fake_write)
    with pytest.raises(OSError, match="short write"):
        releases._write_all(3, b"abcdef")
    assert calls == [b"abcdef", b"cdef"]


def test_write_all_completes_after_short_writes(monkeypatch):
    calls = []

    def fake_write(fd, view):
        calls.append(bytes(view))
        return 1

    monkeypatch.setattr(releases.os, "write", fake_write)
    releases._write_all(3, b"abc")
    assert calls == [b"abc", b"bc", b"c"]
