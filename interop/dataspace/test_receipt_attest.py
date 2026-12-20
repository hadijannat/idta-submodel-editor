# SPDX-License-Identifier: MPL-2.0
"""Local negative controls: receipt inspection fields, attest.check, Buyer init cleanup."""

import hashlib
import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from inspection import attest, signature as S  # noqa: E402
from inspection.claims import Refused, canonical, sha  # noqa: E402
from test_receipt import NOW, binding  # noqa: E402

from inspection import box  # noqa: E402


def _binding():
    return binding() if callable(binding) else binding


def _resign(key, field, value):
    b = _binding()
    env = json.loads(S.sign(key, b, b["pins"], now=NOW))
    body = env["body"]
    body["inspection"][field] = value
    env["signature"] = key.sign(S.DOMAIN + canonical(body)).hex()
    return canonical(env), b


def _verify(key, raw, b):
    pem = S.public(key)
    return S.verify(raw, b, pem, trusted=sha(pem), forbidden=set(), now=NOW)


def test_positive_control_verifies():
    key = Ed25519PrivateKey.generate()
    b = _binding()
    assert (
        _verify(key, S.sign(key, b, b["pins"], now=NOW), b)["inspection"]
        == S.INSPECTION
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", "idta-smt==1.0.1"),
        ("wheelSha256", "0" * 64),
        ("probeSha256", "f" * 64),
    ],
)
def test_resigned_changed_inspection_rejected(field, value):
    key = Ed25519PrivateKey.generate()
    raw, b = _resign(key, field, value)
    with pytest.raises(Refused) as ei:
        _verify(key, raw, b)
    assert "inspection" in str(ei.value)
    assert "bad-signature" not in str(ei.value)


# ---- attest.check ----


@pytest.fixture
def good(tmp_path, monkeypatch):
    wheel = tmp_path / "w.whl"
    wheel.write_bytes(b"wheel-bytes")
    digest = hashlib.sha256(b"wheel-bytes").hexdigest()

    class NF(Exception):
        pass

    def dist(d):
        raise NF(d)

    md = types.SimpleNamespace(
        version=lambda n: "1.0.0", distribution=dist, PackageNotFoundError=NF
    )
    monkeypatch.setattr(attest, "WHEEL_PATH", str(wheel))
    monkeypatch.setattr(attest, "md", md)
    monkeypatch.setattr(
        attest.os, "statvfs", lambda p: types.SimpleNamespace(f_flag=os.ST_RDONLY)
    )
    monkeypatch.setattr(attest, "network_isolated", lambda: True)
    monkeypatch.setattr(attest.importlib.util, "find_spec", lambda m: None)
    return types.SimpleNamespace(wheel=wheel, digest=digest, md=md, mp=monkeypatch)


def test_check_ok(good):
    assert attest.check(good.digest) is None


def test_check_wrong_digest(good):
    assert attest.check("0" * 64) == "wheel"


def test_check_missing_and_symlink_wheel(good, tmp_path):
    good.mp.setattr(attest, "WHEEL_PATH", str(tmp_path / "nope"))
    assert attest.check(good.digest) == "wheel"
    link = tmp_path / "link.whl"
    link.symlink_to(good.wheel)
    good.mp.setattr(attest, "WHEEL_PATH", str(link))
    assert attest.check(good.digest) == "wheel"


def test_check_version(good):
    good.mp.setattr(good.md, "version", lambda n: "1.0.1")
    assert attest.check(good.digest) == "version"

    def missing(n):
        raise good.md.PackageNotFoundError(n)

    good.mp.setattr(good.md, "version", missing)
    assert attest.check(good.digest) == "version"


def test_check_rw_mount(good):
    good.mp.setattr(attest.os, "statvfs", lambda p: types.SimpleNamespace(f_flag=0))
    assert attest.check(good.digest) == "rw-mount"


def test_check_one_rw_mount(good):
    flags = {"/verify": os.ST_RDONLY, "/opt/inspection": 0}
    good.mp.setattr(
        attest.os, "statvfs", lambda p: types.SimpleNamespace(f_flag=flags[p])
    )
    assert attest.check(good.digest) == "rw-mount"


def test_check_statvfs_error(good):
    def boom(p):
        raise OSError(p)

    good.mp.setattr(attest.os, "statvfs", boom)
    assert attest.check(good.digest) == "rw-mount"


def test_check_network(good):
    good.mp.setattr(attest, "network_isolated", lambda: False)
    assert attest.check(good.digest) == "network"


@pytest.mark.parametrize("mod", attest.FORBIDDEN)
def test_check_forbidden_module(good, mod):
    good.mp.setattr(
        attest.importlib.util, "find_spec", lambda m: object() if m == mod else None
    )
    assert attest.check(good.digest) == "forbidden-installed"


def test_check_find_spec_error(good):
    def boom(m):
        raise ValueError(m)

    good.mp.setattr(attest.importlib.util, "find_spec", boom)
    assert attest.check(good.digest) == "forbidden-installed"


@pytest.mark.parametrize("dist", attest.FORBIDDEN_DISTS)
def test_check_forbidden_dist(good, dist):
    def d(n):
        if n == dist:
            return object()
        raise good.md.PackageNotFoundError(n)

    good.mp.setattr(good.md, "distribution", d)
    assert attest.check(good.digest) == "forbidden-installed"


def test_check_dist_lookup_error(good):
    def d(n):
        raise RuntimeError(n)

    good.mp.setattr(good.md, "distribution", d)
    assert attest.check(good.digest) == "forbidden-installed"


# ---- Buyer.__enter__ cleanup ----


@pytest.fixture
def docker(monkeypatch):
    calls = []
    state = {"rm_fails": False}

    def fake(args):
        calls.append(list(args))
        if args[:2] == ["volume", "rm"] and state["rm_fails"]:
            raise box.LabError("rm failed")
        return ""

    monkeypatch.setattr(box.runtime, "docker", fake)
    monkeypatch.setattr(box.runtime, "_local_only", lambda: None)
    return types.SimpleNamespace(calls=calls, state=state, mp=monkeypatch)


def _created(calls):
    return [c[-1] for c in calls if c[:2] == ["volume", "create"]]


def _removed(calls):
    return [c[-1] for c in calls if c[:2] == ["volume", "rm"]]


def _nonzero(self, *a, **k):
    raise box.LabError("init: exit status 1")


ORDER = b'{"order":1}'
BAD_OUTPUTS = [
    None,
    {},
    {"publicPem": "x"},
    {"publicPem": "-----BEGIN PUBLIC KEY-----\n", "orderSha256": "0" * 64},
    {"publicPem": 5, "orderSha256": hashlib.sha256(ORDER).hexdigest()},
    {"publicPem": "nope", "orderSha256": hashlib.sha256(ORDER).hexdigest()},
    {"publicPem": "x", "orderSha256": "y", "extra": 1},
]


@pytest.mark.parametrize("out", BAD_OUTPUTS + ["nonzero"])
def test_enter_failure_removes_volume(docker, tmp_path, out):
    run = _nonzero if out == "nonzero" else (lambda self, *a, **k: out)
    docker.mp.setattr(box.Buyer, "_run", run)
    b = box.Buyer(tmp_path, ORDER)
    with pytest.raises(box.LabError) as ei:
        b.__enter__()
    assert "cleanup" not in str(ei.value)
    assert _created(docker.calls) == _removed(docker.calls)
    assert len(_created(docker.calls)) == 1
    assert b.volume is None and b.public_pem is None


def test_enter_cleanup_failure_chained(docker, tmp_path):
    docker.state["rm_fails"] = True
    docker.mp.setattr(box.Buyer, "_run", _nonzero)
    b = box.Buyer(tmp_path, ORDER)
    with pytest.raises(box.LabError) as ei:
        b.__enter__()
    assert str(ei.value) == "init failed; buyer volume cleanup failed"
    cause = ei.value.__cause__
    assert isinstance(cause, box.LabError)
    name = _created(docker.calls)[0]
    assert str(cause) == f"buyer volume cleanup failed: {name}"
    assert _removed(docker.calls) == [name]
    assert b.volume is None and b.public_pem is None and b.trusted is None


from inspection import probe  # noqa: E402

ENV_REASONS = ("version", "wheel", "network", "forbidden-installed", "rw-mount")


@pytest.mark.parametrize("cmd", sorted(probe.CMDS))
@pytest.mark.parametrize("reason", ENV_REASONS)
def test_env_refusal_is_other(cmd, reason, tmp_path, monkeypatch, capsysbinary):
    vault = tmp_path / "vault"
    vault.mkdir()
    calls = []

    def fake_check(arg):
        calls.append(arg)
        return reason

    monkeypatch.setattr(probe, "check", fake_check)
    monkeypatch.setattr(probe, "VAULT", str(vault))
    monkeypatch.setattr(probe, "FORBIDDEN", ())

    # _guard passes the specific env reason through each callable.
    with pytest.raises(Refused) as ei:
        probe.CMDS[cmd]()
    assert str(ei.value) == "env-" + reason
    assert calls == [probe.WHEEL]

    # main collapses it to exactly {"refused":"other"} and exit 3.
    calls.clear()
    assert probe.main([cmd]) == 3
    out, err = capsysbinary.readouterr()
    assert out == canonical({"refused": "other"})
    assert json.loads(out) == {"refused": "other"}
    for leak in (b"publicPem", b"envelope", b"signature", b"pins", b"PRIVATE"):
        assert leak not in out
    assert err == b""
    assert calls == [probe.WHEEL]

    # No vault outputs: the key, held order and digest were never written.
    assert list(vault.iterdir()) == []
