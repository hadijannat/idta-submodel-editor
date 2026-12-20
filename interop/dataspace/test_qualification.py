# SPDX-License-Identifier: MPL-2.0
"""Qualification guard tests; never starts Docker."""

import hashlib
import json
import os
import subprocess
from types import SimpleNamespace as NS

import pytest

import keys
import qualify
import runtime

BOOT = "boot-0.10.1.jar"


@pytest.fixture
def jars(tmp_path, monkeypatch):
    lib = tmp_path / "lib"
    lib.mkdir()
    for n in (BOOT, "core.jar"):
        (lib / n).write_bytes(n.encode())
    man = tmp_path / "jars.sha256"
    man.write_text(
        "".join(
            f"{hashlib.sha256(n.encode()).hexdigest()}  {n}\n"
            for n in sorted((BOOT, "core.jar"))
        )
    )
    monkeypatch.setattr(qualify, "LIB", lib)
    monkeypatch.setattr(qualify, "JARS", man)
    return lib, man


def test_trusted(jars):
    r = qualify._jar_manifest()
    assert r["count"] == 2 and r["edc_version"] == "0.10.1"


@pytest.mark.parametrize("kind", ["changed", "added", "missing", "symlink", "invalid"])
def test_manifest_refused(jars, kind):
    lib, man = jars
    if kind == "changed":
        (lib / "core.jar").write_bytes(b"evil")
    elif kind == "added":
        (lib / "x.jar").write_bytes(b"x")
    elif kind == "missing":
        (lib / "core.jar").unlink()
    elif kind == "symlink":
        (lib / "core.jar").unlink()
        os.symlink(lib / BOOT, lib / "core.jar")
    else:
        man.write_text(man.read_text() + "zz  bad.jar\n")
    with pytest.raises(qualify.QualifyError):
        qualify._jar_manifest()


def test_output_inside_repo_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(qualify, "REPO", tmp_path.resolve())
    with pytest.raises(qualify.QualifyError):
        qualify._out_path(str(tmp_path / "r.json"))


def test_output_existing_refused(tmp_path):
    p = tmp_path / "r.json"
    p.write_text("{}")
    with pytest.raises(qualify.QualifyError):
        qualify._out_path(str(p))


def _docker(monkeypatch, internal="true", pb="{}", ports="{}"):
    resp = {
        "{{.Internal}}": internal,
        "{{.HostConfig.PublishAllPorts}}": "false",
        "{{json .HostConfig.PortBindings}}": pb,
        "{{json .NetworkSettings.Ports}}": ports,
    }
    monkeypatch.setattr(runtime, "docker", lambda a, **k: resp[a[-2]])
    return NS(network="n", _owned={"supplier": "c1"})


def test_isolation_ok(monkeypatch):
    r = qualify._isolation(_docker(monkeypatch, ports='{"80/tcp": null}'))
    assert r == {"network_internal": True, "published_host_ports": 0}


@pytest.mark.parametrize(
    "kw",
    [
        {"internal": "false"},
        {"pb": '{"80/tcp": [{"HostPort": "8080"}]}'},
        {"ports": '{"80/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}]}'},
    ],
)
def test_isolation_refused(monkeypatch, kw):
    with pytest.raises(qualify.QualifyError):
        qualify._isolation(_docker(monkeypatch, **kw))


TEST_CLASSES = runtime.TARGET / "test-classes"


@pytest.mark.skipif(
    not TEST_CLASSES.is_dir(), reason="run Maven test-compile manually first"
)
def test_java_identity_checks(tmp_path):
    root = tmp_path / "keys"
    keys.provision(root)
    cp = os.pathsep.join(
        [str(TEST_CLASSES), str(qualify.CLASSES), str(qualify.LIB / "*")]
    )
    p = subprocess.run(
        ["java", "-cp", cp, "lab.exchange.IdentityChecks", str(root)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert p.returncode == 0, p.stderr[-2000:]
    assert p.stdout.strip() == "18"
    log = p.stdout + p.stderr
    for r in keys.ROLES:
        jwk = json.loads((root / r / "private.json").read_bytes())
        assert all(jwk[k] not in log for k in ("d", "p", "q"))
