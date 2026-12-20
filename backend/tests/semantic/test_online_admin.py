# SPDX-License-Identifier: MPL-2.0
import json
import os
import time
from types import SimpleNamespace

from app.services.semantic import online_service


import pytest

from app.services.semantic import online_store
from app.services.semantic.online_config import load
from scripts.semantic_online import main

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX only")

NOW = int(time.time())


def _raw(**kw):
    d = dict(
        provider="iec_cdd",
        org="acme",
        enabled=True,
        release="IEC61360-4_v1",
        host="cdd.dummy-iec.org",
        licence="LIC-123",
        rights="internal-use",
        rights_until=NOW + 3600,
        daily_limit=100,
        minute_limit=10,
        cache_seconds=60,
        allow_cache=True,
        timeout_seconds=5,
    )
    d.update(kw)
    return d


def _w(p, data):
    p.write_bytes(data)
    os.chmod(p, 0o600)


def _setup(tmp_path, **kw):
    root = tmp_path.resolve() / "cfg"
    d = root / "acme" / "iec_cdd"
    d.mkdir(parents=True)
    for p in (root, root / "acme", d):
        os.chmod(p, 0o700)
    _w(d / "online.json", json.dumps(_raw(**kw)).encode())
    _w(d / "client.pem", b"DUMMY CERT")
    _w(d / "client-key.pem", b"DUMMY KEY")
    cfg = load(root, "acme", "iec_cdd", NOW)
    assert online_store.reserve(cfg, "X1", NOW) is None
    online_store.finish(cfg, "X1", b"body", NOW)
    return root, d, cfg


def _run(capsys, cmd, root, org="acme", provider="iec_cdd"):
    rc = main([cmd, "--root", str(root), "--org", org, "--provider", provider])
    out, err = capsys.readouterr()
    return rc, out, err


def _refused(rc, out, err):
    assert rc == 2 and out == "" and err == "error: unavailable\n"


def test_status_counts_only(tmp_path, capsys):
    root, _, _ = _setup(tmp_path)
    rc, out, _ = _run(capsys, "status", root)
    s = json.loads(out)
    assert rc == 0 and s["cachedCount"] == 1 and s["remainingDaily"] == 99
    assert s["provider"] == "iec_cdd" and s["release"] == "IEC61360-4_v1"
    assert "X1" not in out and str(tmp_path) not in out


def test_purge_keeps_quota(tmp_path, capsys):
    root, _, cfg = _setup(tmp_path)
    assert _run(capsys, "purge-cache", root)[0] == 0
    s = json.loads(_run(capsys, "status", root)[1])
    assert s["cachedCount"] == 0 and s["remainingDaily"] == 99
    assert online_store.reserve(cfg, "X1", NOW) is None


def test_purge_after_expiry(tmp_path, capsys):
    root, d, cfg = _setup(tmp_path)
    good = (d / "online.json").read_bytes()
    _w(d / "online.json", json.dumps(_raw(rights_until=NOW - 1)).encode())
    _refused(*_run(capsys, "status", root))
    assert _run(capsys, "purge-cache", root)[0] == 0
    _w(d / "online.json", good)
    assert online_store.reserve(cfg, "X1", NOW) is None


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["status"],
        ["nuke", "--root", "/x", "--org", "a", "--provider", "b"],
        ["status", "--root", "/x", "--org", "a"],
        ["status", "--root", "/x", "--root", "/y", "--org", "a"],
        ["status", "--root", "/x", "--org", "a", "--provider", "b", "--x"],
        ["status", "--rootx", "/x", "--org", "a", "--provider", "b"],
    ],
)
def test_malformed_args(capsys, argv):
    rc = main(argv)
    _refused(rc, *capsys.readouterr())


@pytest.mark.parametrize(
    "org,provider",
    [
        ("other", "iec_cdd"),
        ("acme", "eclass"),
        ("../acme", "iec_cdd"),
        ("acme", "iec_cdd/../x"),
        ("SECRET<id>", "iec_cdd"),
    ],
)
def test_wrong_ids_no_echo(tmp_path, capsys, org, provider):
    root, _, _ = _setup(tmp_path)
    for cmd in ("status", "purge-cache"):
        rc, out, err = _run(capsys, cmd, root, org, provider)
        _refused(rc, out, err)
        assert org not in err


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(online_service, "time", SimpleNamespace(time=lambda: NOW))


_LEVELS = {
    "root": lambda r: r,
    "org": lambda r: r / "acme",
    "provider": lambda r: r / "acme" / "iec_cdd",
}


@pytest.mark.parametrize("cmd", ["status", "purge-cache"])
@pytest.mark.parametrize("kind", ["symlink", "mode"])
@pytest.mark.parametrize("level", list(_LEVELS))
def test_unsafe_dirs_refused_cache_kept(tmp_path, capsys, level, kind, cmd):
    root, _, _ = _setup(tmp_path)
    p = _LEVELS[level](root)
    real = p.with_name(p.name + "-real")
    if kind == "symlink":
        p.rename(real)
        p.symlink_to(real)
    else:
        os.chmod(p, 0o777)
    try:
        _refused(*_run(capsys, cmd, root))
    finally:
        if kind == "symlink":
            p.unlink()
            real.rename(p)
        else:
            os.chmod(p, 0o700)
    rc, out, _ = _run(capsys, "status", root)
    s = json.loads(out)
    assert rc == 0 and s["cachedCount"] == 1 and s["remainingDaily"] == 99
