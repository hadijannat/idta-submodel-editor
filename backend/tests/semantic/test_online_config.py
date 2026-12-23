# SPDX-License-Identifier: MPL-2.0
import json
import os

import pytest

from app.services.semantic.online_config import OnlineError, load

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX only")

NOW = 1_700_000_000
REL = {"eclass": "0173-1#11-ECLASS14.0#001", "iec_cdd": "IEC61360-4_v1"}
HOST = {"eclass": "www.eclass-cdp.com", "iec_cdd": "cdd.dummy-iec.org"}


def _raw(provider, **kw):
    d = dict(
        provider=provider,
        org="acme",
        enabled=True,
        release=REL[provider],
        host=HOST[provider],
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


def _setup(tmp_path, provider="iec_cdd", **kw):
    root = tmp_path.resolve() / "cfg"
    d = root / "acme" / provider
    d.mkdir(parents=True)
    for p in (root, root / "acme", d):
        os.chmod(p, 0o700)
    _w(d / "online.json", json.dumps(_raw(provider, **kw)).encode())
    _w(d / "client.pem", b"DUMMY CERT")
    _w(d / "client-key.pem", b"DUMMY KEY")
    return root, d


def _fails(root, provider="iec_cdd", now=NOW):
    with pytest.raises(OnlineError) as e:
        load(root, "acme", provider, now)
    assert e.value.code == "unavailable"


@pytest.mark.parametrize("provider", ["eclass", "iec_cdd"])
def test_valid_both_providers(tmp_path, provider):
    root, d = _setup(tmp_path, provider)
    cfg = load(root, "acme", provider, NOW)
    assert cfg.provider == provider and cfg.release == REL[provider]
    assert cfg.key == d / "client-key.pem" and cfg.ca is None
    assert len(cfg.fingerprint) == 64
    assert str(tmp_path) not in repr(cfg) and "client" not in repr(cfg)


@pytest.mark.parametrize(
    "provider,rel",
    [
        ("eclass", "LATEST"),
        ("eclass", "0173-1#11-ECLASS#001"),
        ("iec_cdd", "latest"),
        ("iec_cdd", "-bad"),
        ("iec_cdd", "a/b"),
    ],
)
def test_bad_release(tmp_path, provider, rel):
    root, _ = _setup(tmp_path, provider, release=rel)
    _fails(root, provider)


@pytest.mark.parametrize(
    "kw",
    [
        {"enabled": 1},
        {"enabled": False},
        {"extra": "x"},
        {"rights": "all"},
        {"daily_limit": 0},
        {"minute_limit": 121},
        {"timeout_seconds": "5"},
        {"allow_cache": False},
        {"cache_seconds": 0},
        {"licence": "bad lic"},
        {"org": "other"},
    ],
)
def test_invalid_schema(tmp_path, kw):
    root, _ = _setup(tmp_path, **kw)
    _fails(root)


@pytest.mark.parametrize(
    "provider,host",
    [
        ("iec_cdd", "localhost"),
        ("iec_cdd", "127.0.0.1"),
        ("iec_cdd", "cdd.example"),
        ("iec_cdd", "a.local"),
        ("iec_cdd", "-a.com"),
        ("iec_cdd", "UP.com"),
        ("iec_cdd", "localhost.evil.org"),
        ("iec_cdd", "x.internal"),
        ("eclass", "other.eclass.org"),
    ],
)
def test_invalid_hosts(tmp_path, provider, host):
    root, _ = _setup(tmp_path, provider, host=host)
    _fails(root, provider)


def test_credentials(tmp_path):
    root, d = _setup(tmp_path)
    (d / "client-key.pem").unlink()
    _fails(root)


def test_ca_rules(tmp_path):
    root, d = _setup(tmp_path, "eclass")
    _w(d / "ca.pem", b"DUMMY CA")
    _fails(root, "eclass")
    root2, d2 = _setup(tmp_path / "x")
    _w(d2 / "ca.pem", b"DUMMY CA")
    assert load(root2, "acme", "iec_cdd", NOW).ca == d2 / "ca.pem"


def test_file_permissions(tmp_path):
    root, d = _setup(tmp_path)
    os.chmod(d / "client.pem", 0o644)
    _fails(root)


def test_dir_permissions(tmp_path):
    root, d = _setup(tmp_path)
    os.chmod(d, 0o755)
    _fails(root)


def test_symlink_rejected(tmp_path):
    root, d = _setup(tmp_path)
    real = tmp_path.resolve() / "real.json"
    _w(real, (d / "online.json").read_bytes())
    (d / "online.json").unlink()
    (d / "online.json").symlink_to(real)
    _fails(root)


def test_symlink_root_rejected(tmp_path):
    root, _ = _setup(tmp_path)
    link = tmp_path.resolve() / "link"
    link.symlink_to(root)
    _fails(link)


def test_expiry(tmp_path):
    root, _ = _setup(tmp_path)
    _fails(root, now=NOW + 3600)
    _fails(root, now=True)


def test_bad_org_provider(tmp_path):
    root, _ = _setup(tmp_path)
    with pytest.raises(OnlineError):
        load(root, "../acme", "iec_cdd", NOW)
    with pytest.raises(OnlineError):
        load(root, "acme", "other", NOW)


def test_fingerprint_changes(tmp_path):
    root, d = _setup(tmp_path)
    fp = load(root, "acme", "iec_cdd", NOW).fingerprint
    assert load(root, "acme", "iec_cdd", NOW).fingerprint == fp
    _w(d / "client.pem", b"DUMMY CERT 2")
    fp2 = load(root, "acme", "iec_cdd", NOW).fingerprint
    assert fp2 != fp
    _w(d / "online.json", json.dumps(_raw("iec_cdd", rights_until=NOW + 7200)).encode())
    assert load(root, "acme", "iec_cdd", NOW).fingerprint not in (fp, fp2)
