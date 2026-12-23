# SPDX-License-Identifier: MPL-2.0
"""End-to-end tests for scripts/semantic_release.py (real files, real SQLite)."""

import hashlib
import json
import os
import sqlite3

import pytest

from scripts.semantic_release import main

ORG, EXP, LIC, RIGHTS = "acme", "2099-01-01T00:00:00+00:00", "LIC-1", "internal-use"
ENTRY = {
    "eclass": ("urn:demo:eclass:prop", "urn:demo:eclass:a"),
    "iec_cdd": ("urn:demo:iec_cdd:prop", "urn:demo:iec_cdd:a"),
}


def run(capsys, *argv):
    rc = main(list(argv))
    return rc, json.loads(capsys.readouterr().out)


def source(tmp_path, provider, tag):
    cid, iri = ENTRY[provider]
    if provider == "eclass":
        p = tmp_path / f"src{tag}.json"
        p.write_text(
            json.dumps(
                [
                    {
                        "canonicalId": cid,
                        "canonicalIri": iri,
                        "kind": "property",
                        "preferredName": f"Length {tag}",
                        "definition": "d",
                        "datatypeHint": "real",
                        "unitHint": "mm",
                        "synonyms": ["len"],
                    }
                ]
            )
        )
    else:
        p = tmp_path / f"src{tag}.csv"
        p.write_text(
            "canonicalId,canonicalIri,kind,preferredName,definition,"
            f"datatypeHint,unitHint,synonyms\n{cid},{iri},property,"
            f"Length {tag},d,real,mm,len\n"
        )
    return p, hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "store"
    r.mkdir(mode=0o700)
    os.chmod(r, 0o700)
    return r


def publish(capsys, root, prov, src, sha, ver, rights=RIGHTS):
    return run(
        capsys,
        "publish",
        "--root",
        str(root),
        "--org",
        ORG,
        "--provider",
        prov,
        "--source",
        str(src),
        "--sha256",
        sha,
        "--rights",
        rights,
        "--expires-at",
        EXP,
        "--version",
        ver,
        "--licence",
        LIC,
    )


@pytest.mark.parametrize("prov", ["eclass", "iec_cdd"])
def test_lifecycle(tmp_path, root, capsys, prov):
    c = ("--root", str(root), "--org", ORG, "--provider", prov)
    ids = []
    for tag in ("1", "2"):
        src, sha = source(tmp_path, prov, tag)
        rc, out = publish(capsys, root, prov, src, sha, f"v{tag}")
        assert rc == 0 and out["ok"] and out["entry_count"] == 1
        ids.append(out["release_id"])
    assert run(capsys, "status", *c)[1]["health"] == "missing"
    rc, out = run(capsys, "list", *c)
    assert {r["version"] for r in out["releases"]} == {"v1", "v2"}
    rdir = root / ORG / prov / ids[0]
    assert sorted(os.listdir(rdir)) == ["release.json", "semantic.sqlite"]
    meta = json.loads((rdir / "release.json").read_text())
    assert meta["source_sha256"] == source(tmp_path, prov, "1")[1]
    for rid in ids:
        assert run(capsys, "activate", *c, "--release-id", rid)[1]["release_id"] == rid
    ptr = (root / ORG / prov / "active.json").read_text()
    assert run(capsys, "activate", *c, "--release-id", ids[1])[0] == 0
    assert (root / ORG / prov / "active.json").read_text() == ptr  # no-op
    assert run(capsys, "rollback", *c)[1]["release_id"] == ids[0]
    rc, out = run(capsys, "status", *c)
    assert out["health"] == "ready" and out["active"]["version"] == "v1"
    db = sqlite3.connect(f"{(rdir / 'semantic.sqlite').as_uri()}?mode=ro", uri=True)
    try:
        kv = dict(db.execute("SELECT key, value FROM semantic_meta"))
        assert kv["provider"] == prov
        assert db.execute("SELECT COUNT(*) FROM semantic_entries").fetchone()[0] == 1
    finally:
        db.close()
    (rdir / "semantic.sqlite").write_bytes(b"tampered")
    assert run(capsys, "status", *c)[1]["health"] == "invalid"
    rc, out = run(capsys, "activate", *c, "--release-id", ids[0])
    assert rc == 1 and out == {"ok": False, "error": "ValueError"}


def test_rejections_do_not_leak(tmp_path, root, capsys):
    src, sha = source(tmp_path, "eclass", "1")
    for args in ((src, "0" * 64, RIGHTS), (src, sha, "")):
        rc, out = publish(capsys, root, "eclass", args[0], args[1], "v1", args[2])
        assert rc == 1 and set(out) == {"ok", "error"}
        assert str(tmp_path) not in json.dumps(out) and LIC not in json.dumps(out)
    assert not list((root / ORG / "eclass").iterdir())
    os.chmod(root, 0o755)
    assert (
        publish(capsys, root, "eclass", src, sha, "v1")[1]["error"] == "PermissionError"
    )
    with pytest.raises(SystemExit):
        main(
            [
                "status",
                "--root",
                str(root),
                "--org",
                ORG,
                "--provider",
                "eclass",
                "--bogus",
            ]
        )
