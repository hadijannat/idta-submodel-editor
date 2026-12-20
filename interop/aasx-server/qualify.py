# SPDX-License-Identifier: MPL-2.0
import contextlib
import io
import json
import os
import re
import secrets
import subprocess
import tarfile
import time
from pathlib import Path

import build
import pytest
from app.services.studio.package import unpack, pack

from scripts import studio_interop as interop, studio_readback as rb

FIXTURES = Path(__file__).resolve().parents[2] / "backend/tests/fixtures/p402"


def docker(context, *args):
    return subprocess.check_output(
        ["docker", "--context", context, *args], text=True, timeout=120
    ).strip()


@pytest.fixture(scope="session")
def image():
    value = os.environ.get("STUDIO_AASX_TEST_IMAGE")
    if not value:
        pytest.skip("STUDIO_AASX_TEST_IMAGE is not set.")
    return value


def install(context: str, cid: str, package: bytes) -> None:
    buf = io.BytesIO()
    now = int(time.time())
    with tarfile.open(fileobj=buf, mode="w") as tar:
        d = tarfile.TarInfo("studio-data")
        d.type, d.mode = tarfile.DIRTYPE, 0o700
        d.uid = d.gid = 0
        d.uname = d.gname = "root"
        d.mtime = now
        tar.addfile(d)

        f = tarfile.TarInfo("studio-data/reviewed.aasx")
        f.mode, f.size = 0o600, len(package)
        f.uid = f.gid = 0
        f.uname = f.gname = "root"
        f.mtime = now
        tar.addfile(f, io.BytesIO(package))

    subprocess.run(
        ["docker", "--context", context, "cp", "-", f"{cid}:/tmp"],
        input=buf.getvalue(),
        check=True,
        capture_output=True,
        timeout=60,
    )


@contextlib.contextmanager
def receiver(image: str, package: bytes):
    if "DOCKER_HOST" in os.environ:
        raise SystemExit("Unset DOCKER_HOST; use a pinned local context.")
    context = subprocess.check_output(
        ["docker", "context", "show"], text=True, timeout=10
    ).strip()
    if not context:
        raise SystemExit("Empty Docker context.")
    host = subprocess.check_output(
        [
            "docker",
            "context",
            "inspect",
            context,
            "--format",
            "{{.Endpoints.docker.Host}}",
        ],
        text=True,
        timeout=10,
    ).strip()
    if not host.startswith("unix://"):
        raise SystemExit("Use a local Docker context with a Unix socket.")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise SystemExit("Image must be a local sha256:<64 hex> ID.")
    revision = docker(
        context,
        "image",
        "inspect",
        "--format",
        '{{index .Config.Labels "org.opencontainers.image.revision"}}',
        image,
    ).strip()
    if not revision or revision != build.REVISION:
        raise SystemExit(f"Image revision {revision!r} != {build.REVISION!r}")

    data = "/tmp/studio-data"
    name = "studio-synthetic-" + secrets.token_hex(8)
    cid = docker(
        context,
        "create",
        "--pull=never",
        "--name",
        name,
        "--publish",
        "127.0.0.1::5001",
        "--memory=2g",
        "--pids-limit=256",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--label",
        "purpose=supplier-studio-synthetic-check",
        "--entrypoint",
        "dotnet",
        image,
        "AasxServerBlazor.dll",
        "--no-security",
        "--data-path",
        data,
        "--external-blazor",
        "http://localhost:5001",
        "--with-db",
        "--start-index",
        "0",
    ).strip()
    try:
        install(context, cid, package)
        docker(context, "start", cid)
        address = docker(context, "port", cid, "5001/tcp").splitlines()[0].strip()
        if not re.fullmatch(r"127\.0\.0\.1:\d{1,5}", address):
            raise RuntimeError(f"Unexpected binding {address!r}")
        url = "http://" + address
        target = interop.loopback_target(url)
        need = (
            "Servers successfully started",
            "[SQLite] provider: embedded (e_sqlite3), libversion: 3.55.0",
            "Import to DB (1/1): reviewed.aasx",
        )
        deadline = time.monotonic() + 90
        while True:
            state = docker(context, "inspect", "-f", "{{.State.Status}}", cid).strip()
            if state != "running":
                raise RuntimeError(f"container {cid} is {state}")

            log = subprocess.run(
                ["docker", "--context", context, "logs", cid],
                capture_output=True,
                text=True,
                timeout=12,
            )
            text = log.stdout + log.stderr
            for line in text.splitlines():
                low = line.lower()
                if (
                    "error parsing" in low
                    or "error loading" in low
                    or "import" in low
                    and any(w in low for w in ("error", "exception", "fail"))
                ):
                    raise RuntimeError("SQLite startup import failed.")
            code = None
            try:
                code, _ = interop.Receiver(target, authorization=None, timeout=4).json(
                    "/shells"
                )
            except (TimeoutError, OSError):
                pass
            if code == 200 and all(n in text for n in need):
                break
            if time.monotonic() > deadline:
                raise TimeoutError(f"{name} not ready at {url}")
            time.sleep(1)
        docker(context, "exec", cid, "rm", "--", data + "/reviewed.aasx")
        yield target
    finally:
        docker(context, "rm", "-f", cid)


def admin_fixture(original: bytes) -> bytes:
    src, serialization, parts, _ = unpack(original)
    env = json.loads(src)
    env["assetAdministrationShells"][0]["administration"] = {}
    env["submodels"][0]["administration"] = {
        "creator": {
            "type": "ExternalReference",
            "keys": [{"type": "GlobalReference", "value": "urn:example:creator:1"}],
        }
    }
    cds = env["conceptDescriptions"]
    cds[0].pop("administration", None)
    cds[1]["administration"] = {}
    cds[2]["administration"] = {
        "version": "1",
        "revision": "0",
        "templateId": "urn:example:template:1",
    }
    return pack(
        json.dumps(env, ensure_ascii=False).encode("utf-8"), serialization, parts
    )


def test_admin(image):
    original = (FIXTURES / "one-json.aasx").read_bytes()
    package = admin_fixture(original)
    expected = rb.read_product(package, "aasx", "3.1").environment
    with receiver(image, package) as target:
        got = rb.retrieve(
            rb.Repository(target, authorization=None, timeout=90), expected
        )
    ids = [(k, r["id"]) for k in interop.ROOTS for r in expected.get(k) or []]
    assert len(ids) == len(set(ids)) == 37
    assert ids == [(k, r["id"]) for k in interop.ROOTS for r in got.get(k) or []]
    for kind in interop.ROOTS:
        for want, have in zip(expected.get(kind) or [], got.get(kind) or []):
            assert ("administration" in want) == ("administration" in have), want["id"]
            assert want.get("administration") == have.get("administration"), want["id"]
    creator = got["submodels"][0]["administration"]["creator"]
    assert creator["keys"][0]["value"] == "urn:example:creator:1"
    cd = got["conceptDescriptions"][2]["administration"]
    assert (cd["version"], cd["revision"], cd["templateId"]) == (
        "1",
        "0",
        "urn:example:template:1",
    )
    assert "administration" not in got["conceptDescriptions"][0]
