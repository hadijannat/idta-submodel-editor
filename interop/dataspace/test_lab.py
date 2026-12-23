# SPDX-License-Identifier: MPL-2.0
"""Guard and key-isolation tests for the lab; never starts Docker."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

import keys
import runtime
import transport

HERE = Path(__file__).resolve().parent
BRIDGE = HERE / "bridge.py"


@pytest.fixture(scope="module")
def lab(tmp_path_factory):
    root = tmp_path_factory.mktemp("lab") / "keys"
    keys.provision(root)
    keys.configure(root)
    return root


def _props(p):
    lines = p.read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def _spki(k):
    return k.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def test_private_jwk_has_d_public_does_not(lab):
    for r in keys.ROLES:
        ok_priv = "d" in json.loads((lab / r / "private.json").read_bytes())
        ok_pub = all(
            "d" not in json.loads((lab / r / f"{p}.public.json").read_bytes())
            for p in keys.ROLES
        )
        assert ok_priv and ok_pub


def test_signing_keys_distinct_per_role(lab):
    ns = {json.loads((lab / r / "private.json").read_bytes())["n"] for r in keys.ROLES}
    assert len(ns) == len(keys.ROLES)


def test_peer_public_matches_owner_private(lab):
    for r in keys.ROLES:
        for p in keys.ROLES:
            pub = json.loads((lab / r / f"{p}.public.json").read_bytes())["n"]
            priv = json.loads((lab / p / "private.json").read_bytes())["n"]
            assert pub == priv


def test_management_keys_distinct(lab):
    k = "web.http.management.auth.key"
    vals = {_props(lab / r / "runtime.properties")[k] for r in keys.ROLES}
    assert len(vals) == len(keys.ROLES)


def test_receipt_key_not_in_role_dirs(lab):
    leaked = any((lab / r / "receipt-key.pem").exists() for r in keys.ROLES)
    assert not leaked and (lab / "inspector" / "receipt-key.pem").exists()


def test_transfer_cert_matches_key(lab):
    for r in keys.ROLES:
        cert = x509.load_pem_x509_certificate(
            (lab / r / "transfer-cert.pem").read_bytes()
        )
        key = serialization.load_pem_private_key(
            (lab / r / "transfer-key.pem").read_bytes(), None
        )
        assert _spki(cert.public_key()) == _spki(key.public_key())


def test_file_modes_private(lab):
    files = [p for p in lab.rglob("*") if p.is_file()]
    assert all((p.stat().st_mode & 0o077) == 0 for p in files)


def test_renewed_keys_replace_the_old_ones_everywhere(tmp_path):
    root = tmp_path / "keys"
    keys.provision(root)
    keys.configure(root)

    def snap():
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*.*")}

    before = snap()
    (root / "buyer/.new-private.json").write_text("half")  # of a run that was killed
    keys.renew(root, "buyer")
    after = snap()
    own = {f"buyer/{n}" for n in ("private.json", "transfer-key.pem")}
    own |= {"buyer/transfer-cert.pem", "buyer/runtime.properties"}
    own |= {"buyer/management.key"}
    peers = {f"{r}/buyer.public.json" for r in keys.ROLES}
    assert set(after) == set(before)
    assert {str(p) for p in after if after[p] != before[p]} == own | peers
    private = json.loads((root / "buyer/private.json").read_bytes())
    for r in keys.ROLES:
        public = json.loads((root / r / "buyer.public.json").read_bytes())
        assert public["n"] == private["n"] and "d" not in public
    old, new = (
        dict(line.split("=", 1) for line in s[p].decode().splitlines())
        for s in (before, after)
        for p in [Path("buyer/runtime.properties")]
    )
    assert {k for k in new if new[k] != old[k]} == {"web.http.management.auth.key"}
    # The worker's copy of that key is the connector's.
    worker = (root / "buyer/management.key").read_text()
    assert worker == new["web.http.management.auth.key"]
    assert all(p.stat().st_mode & 0o077 == 0 for p in root.rglob("*"))
    (root / "buyer/runtime.properties").write_text("other=1\n")
    with pytest.raises(ValueError, match="no management key"):
        keys.renew(root, "buyer")
    kept = snap()
    assert all(kept[p] == after[p] for p in kept if p.name != "runtime.properties")


def test_provision_not_reusable(lab):
    with pytest.raises(FileExistsError):
        keys.provision(lab)


def test_docker_host_refused(monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", "tcp://example.invalid:2375")
    with pytest.raises(runtime.LabError):
        runtime._local_only()


@pytest.mark.parametrize(
    "host", [b"tcp://10.0.0.1:2376", b"ssh://u@h", b"unix:///x?y", b""]
)
def test_remote_context_refused(monkeypatch, host):
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    fake = subprocess.CompletedProcess([], 0, host, b"")
    monkeypatch.setattr(runtime.subprocess, "run", lambda *a, **k: fake)
    with pytest.raises(runtime.LabError):
        runtime._local_only()


def test_context_error_fails_closed(monkeypatch):
    monkeypatch.delenv("DOCKER_HOST", raising=False)

    def boom(*a, **k):
        raise OSError("no docker")

    monkeypatch.setattr(runtime.subprocess, "run", boom)
    with pytest.raises(runtime.LabError):
        runtime._local_only()


@pytest.mark.parametrize(
    "req",
    [
        {"url": "http://example.com:80/"},
        {"url": "https://supplier:8188/"},
        {"url": "http://u:p@supplier:8188/"},
        {"url": "http://supplier:9999/"},
        {"url": "http://supplier:8188/", "method": "TRACE"},
        {"url": "http://supplier:8188/", "headers": {"X": "a\r\nb"}},
        {"url": "http://supplier:8188/", "headers": {"Host": "evil"}},
        {"url": "http://supplier:8188/", "body": "!!notb64"},
    ],
)
def test_bridge_refuses(req):
    p = subprocess.run(
        [sys.executable, "-I", str(BRIDGE)],
        input=json.dumps(req).encode(),
        capture_output=True,
        timeout=30,
        check=False,
    )
    rejected = p.returncode != 0 and json.loads(p.stdout)["status"] == 0
    assert rejected


def test_bridge_refuses_non_json():
    p = subprocess.run(
        [sys.executable, "-I", str(BRIDGE)],
        input=b"{nope",
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert p.returncode != 0


@pytest.mark.parametrize(
    "role,path",
    [
        ("inspector", "/v3/assets"),
        ("supplier", "/v2/assets"),
        ("supplier", "/v3/../x"),
        ("supplier", "/v3/a?b=1"),
    ],
)
def test_management_scope(lab, role, path):
    t = transport.Transport("bridge", lab)
    with pytest.raises(transport.TransportError):
        t.management(role, "GET", path)


def test_management_body_type(lab):
    t = transport.Transport("bridge", lab)
    with pytest.raises(transport.TransportError):
        t.management("buyer", "POST", "/v3/assets", data="raw")


def test_errors_do_not_leak_key(lab, monkeypatch):
    t = transport.Transport("bridge", lab)
    monkeypatch.setattr(t, "request", lambda *a, **k: (500, {}, b""))
    k = "web.http.management.auth.key"
    secret = _props(lab / "buyer" / "runtime.properties")[k]
    try:
        t.management("buyer", "GET", "/v3/assets")
        leaked = None
    except transport.TransportError as e:
        leaked = secret in str(e) or secret in repr(e.args)
    assert leaked is False


def test_run_guards_without_docker(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "docker", lambda *a, **k: pytest.fail("docker"))
    lab = runtime.Lab(tmp_path / "x")
    lab.network = "0" * 64
    bad = [
        ("Bad!", runtime.PY, ()),
        ("ok", "python:latest", ()),
        ("ok", runtime.PY, ("--privileged",)),
        ("ok", runtime.PY, ("-p=80:80",)),
    ]
    for name, img, opts in bad:
        with pytest.raises(runtime.LabError):
            lab.run(name, img, *opts)


def test_ready_needs_the_line_of_this_start(tmp_path, monkeypatch):
    asked, logs = (
        [],
        ["96 service extensions started", "INFO 2026-12-22T00:00:01 Runtime {} ready"],
    )

    def docker(args, input=b""):
        if args[0] == "inspect":
            return "2026-12-22T00:00:00Z"
        asked.append(args)
        return "\n".join(logs).format("0" * 8 + "-0000-4000-8000-" + "0" * 12)

    monkeypatch.setattr(runtime, "docker", docker)
    monkeypatch.setattr(runtime.time, "sleep", lambda s: None)
    lab = runtime.Lab(tmp_path / "x")
    lab._owned = {r: r for r in keys.ROLES}
    lab.ready()
    # Lines from before a restart do not count.
    assert asked[0] == ["logs", "--since", "2026-12-22T00:00:00Z", keys.ROLES[0]]
    assert len(asked) == len(keys.ROLES)
    logs.pop()
    with pytest.raises(runtime.LabError, match="not ready"):
        lab.ready(timeout=0.05)


def _keydir(tmp_path, role, text):
    d = tmp_path / "k" / role
    d.mkdir(parents=True)
    (d / "runtime.properties").write_text(text)
    return tmp_path / "k"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "edc.api.auth.key=short",
        "edc.api.auth.key=has space in it",
        "other.key=abcdefghijkl",
        "edc.api.auth.key=bad\x7fvalue1",
    ],
)
def test_key_invalid_fails_closed(tmp_path, capsys, text):
    t = transport.Transport("bridge", _keydir(tmp_path, "buyer", text))
    with pytest.raises(transport.TransportError) as e:
        t._key("buyer")
    out = capsys.readouterr()
    val = text.partition("=")[2]
    assert not out.out and not out.err
    assert not val or val not in str(e.value)


def test_key_missing_file(tmp_path):
    (tmp_path / "k").mkdir()
    t = transport.Transport("bridge", tmp_path / "k")
    with pytest.raises(transport.TransportError):
        t._key("supplier")


def test_key_symlink_rejected(tmp_path, capsys):
    secret = "S3cretValue-0123"
    outside = tmp_path / "outside.properties"
    outside.write_text(f"edc.api.auth.key={secret}\n")
    d = tmp_path / "k" / "buyer"
    d.mkdir(parents=True)
    (d / "runtime.properties").symlink_to(outside)
    t = transport.Transport("bridge", tmp_path / "k")
    with pytest.raises(transport.TransportError) as e:
        t._key("buyer")
    out = capsys.readouterr()
    assert secret not in str(e.value) + out.out + out.err


def test_key_valid(tmp_path):
    t = transport.Transport(
        "bridge", _keydir(tmp_path, "buyer", "edc.api.auth.key = Abcdefgh123\n")
    )
    assert t._key("buyer") == "Abcdefgh123"


def _fake_bridge(monkeypatch, status, rc=0):
    out = json.dumps({"status": status, "headers": {}, "body": ""}).encode()
    fake = subprocess.CompletedProcess([], rc, out, b"")
    monkeypatch.setattr(transport.subprocess, "run", lambda *a, **k: fake)


@pytest.mark.parametrize("status", ["200", 200.0, True, False, 99, 600, -1, None])
def test_request_malformed_status(tmp_path, monkeypatch, status):
    _fake_bridge(monkeypatch, status)
    t = transport.Transport("bridge", tmp_path)
    with pytest.raises(transport.TransportError):
        t.request("GET", "http://supplier:8188/")


def test_request_200_passes(tmp_path, monkeypatch):
    _fake_bridge(monkeypatch, 200)
    t = transport.Transport("bridge", tmp_path)
    assert t.request("GET", "http://supplier:8188/") == (200, {}, b"")


def test_request_nonzero_rc_rejected(tmp_path, monkeypatch):
    _fake_bridge(monkeypatch, 200, rc=1)
    t = transport.Transport("bridge", tmp_path)
    with pytest.raises(transport.TransportError):
        t.request("GET", "http://supplier:8188/")
