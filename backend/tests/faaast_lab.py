# SPDX-License-Identifier: MPL-2.0
"""Disposable local FA³ST lab. No published ports, external network or host credentials."""

import json
import os
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

IMAGE = (
    "fraunhoferiosb/faaast-service@sha256:"
    "143ca6b7579852ed0ff2316cec71b3860e9f0ee33533d6a1e4b7609cae405be9"
)
CID = re.compile(r"[0-9a-f]{64}")
CONFIG = {
    "endpoints": [
        {
            "@class": "de.fraunhofer.iosb.ilt.faaast.service.endpoint.http.HttpEndpoint",
            "port": 8082,
            "httpVersion": "HTTP_1_1",
            "sslEnabled": False,
            "corsEnabled": False,
        }
    ]
}
COMMON = (
    "--pull=never",
    "--read-only",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=165",
    "--no-healthcheck",
    "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=110m,mode=1777",
)


def _docker(*args: str, timeout: int = 45) -> str:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=timeout, check=True
    ).stdout.strip()


def require_verifier(image: str, *, labels: dict | None = None) -> None:
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ValueError("Select the trusted local verifier image by full digest.")
    if labels is None:
        labels = json.loads(
            _docker("image", "inspect", image, "--format", "{{json .Config.Labels}}")
        )
    if (
        not isinstance(labels, dict)
        or labels.get("org.opencontainers.image.title")
        not in ("Supplier Studio Web", "IDTA Submodel Editor studio")
        or labels.get("org.opencontainers.image.source")
        != "https://github.com/hadijannat/idta-submodel-editor"
    ):
        raise ValueError("Use a trusted local Supplier Studio Web build.")


def _mount(source: Path, destination: str) -> list[str]:
    return ["--mount", f"type=bind,src={source},dst={destination},readonly"]


def service_options(folder: Path) -> list[str]:
    options = ["--network=none", "--memory=1200m", "--user=1001:1001", *COMMON]
    for name in ("logs", "resources", "PKI", "USERS_PKI"):
        options.append(
            f"--tmpfs=/app/{name}:rw,nosuid,nodev,noexec,size=16m,uid=1001,gid=1001"
        )
    return [
        *options,
        *_mount(folder / "reference.aasx", "/app/model.aasx"),
        *_mount(folder / "config.json", "/app/config.json"),
    ]


def verifier_options(folder: Path, cid: str) -> list[str]:
    if not CID.fullmatch(cid):
        raise ValueError("Missing receiver container ID.")
    return [
        "--network=container:" + cid,
        "--memory=650m",
        "--user=10001:10001",
        *COMMON,
        "--entrypoint=python",
        *_mount(folder / "scripts", "/srv/scripts"),
        *_mount(folder / "reference.aasx", "/proof/reference.aasx"),
        *_mount(folder / "request.json", "/proof/request.json"),
    ]


def _stage(folder: Path, package: bytes, order: bytes) -> None:
    tests = Path(__file__).resolve().parent
    scripts = folder / "scripts"
    scripts.mkdir()
    scripts.chmod(0o755)
    files = {
        folder / "config.json": json.dumps(CONFIG).encode(),
        folder / "reference.aasx": package,
        folder / "request.json": order,
        scripts / "__init__.py": b"",
    }
    for name in ("studio_benchmark.py", "studio_interop.py", "studio_readback.py"):
        files[scripts / name] = (tests.parent / "scripts" / name).read_bytes()
    for path, data in files.items():
        path.write_bytes(data)
        path.chmod(0o444)


def exercise(verifier: str, package: bytes, order: bytes) -> dict:
    """The calling test supplies a generated or equivalently pinned synthetic case."""
    if "DOCKER_HOST" in os.environ or not _docker(
        "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
    ).startswith("unix://"):
        raise ValueError("Use a local Docker socket.")
    require_verifier(verifier)
    program = Path(__file__).with_name("faaast_probe.py").read_text(encoding="utf-8")
    label = "studio-test-faaast=" + uuid.uuid4().hex
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work).resolve()
        _stage(folder, package, order)
        try:
            cid = _docker(
                "run",
                "--detach",
                "--label=" + label,
                *service_options(folder),
                IMAGE,
                "--model",
                "/app/model.aasx",
                "--config",
                "/app/config.json",
            )
            options = verifier_options(folder, cid)
            config = json.loads(
                _docker("inspect", cid, "--format", "{{json .HostConfig}}")
            )
            if config["NetworkMode"] != "none" or config.get("PortBindings"):
                raise ValueError("Expected an isolated service.")
            raw = _docker(
                "run",
                "--rm",
                "--label=" + label,
                *options,
                verifier,
                "-B",
                "-c",
                program,
                timeout=200,
            )
            return json.loads(raw)
        finally:
            ids = _docker(
                "ps", "--all", "--quiet", "--no-trunc", "--filter", "label=" + label
            )
            for found in ids.split():
                if CID.fullmatch(found):
                    _docker("rm", "--force", found)
