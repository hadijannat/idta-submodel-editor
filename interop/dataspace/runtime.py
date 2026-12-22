# SPDX-License-Identifier: MPL-2.0
"""Standalone isolated lab orchestration (Docker, local Unix socket only)."""

import os
import re
import secrets
import subprocess
import time
from pathlib import Path

import keys
from transport import Transport

HERE = Path(__file__).resolve().parent
TARGET = HERE / "connector" / "target"
PG = "postgres@sha256:ef2235fd13b6cb29728a98ee17862ff5c9b7d20515a9b34804da4a45062695f6"
PY = "python@sha256:a0f57064cbdcd6285fa45f51237ab0b35ea8ebaed06a1f5973e89e19dfb86704"
JRE = "eclipse-temurin@sha256:f10d6259d0798c1e12179b6bf3b63cea0d6843f7b09c9f9c9c422c50e44379ec"
JAVA = (
    "java",
    "-XX:ActiveProcessorCount=2",
    "-Xmx220m",
    "-Dedc.fs.config=/keys/runtime.properties",
    "-cp",
    "/edc/classes:/edc/lib/*",
    "org.eclipse.edc.boot.system.runtime.BaseRuntime",
)
# The same connector with its records in PostgreSQL: only the class path differs.
KEEPING = tuple(x + ":/edc/sql/*" if x.startswith("/edc/") else x for x in JAVA)
HARDEN = (
    "--read-only",
    "--tmpfs",
    "/tmp:rw,noexec",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
)
LABEL = "studio.lab"
_NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
_ID = re.compile(r"^[0-9a-f]{64}$")
_READY = re.compile(r" Runtime [0-9a-f-]{36} ready\b")
_BANNED = (
    "-p",
    "--publish",
    "-P",
    "--publish-all",
    "--privileged",
    "--pull",
    "--network",
    "--net",
    "--name",
    "--label",
    "-l",
    "--pid",
    "--ipc",
    "--userns",
    "--uts",
    "--cap-add",
    "--device",
)


class LabError(RuntimeError):
    pass


def _local_only() -> None:
    if "DOCKER_HOST" in os.environ:
        raise LabError("DOCKER_HOST override refused")
    try:
        p = subprocess.run(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            capture_output=True,
            timeout=15,
            check=False,
            shell=False,
            env={k: v for k, v in os.environ.items() if k != "DOCKER_HOST"},
        )
    except (subprocess.SubprocessError, OSError):
        raise LabError("docker context check failed to execute") from None
    if p.returncode != 0:
        raise LabError("docker context check failed")
    host = p.stdout.decode("utf-8", "replace").strip()
    if not host.startswith("unix:///") or "\n" in host or any(c in host for c in "?#@"):
        raise LabError("only a local unix:// Docker endpoint is allowed")


def docker(args, input: bytes = b"") -> str:
    _local_only()
    try:
        p = subprocess.run(
            ["docker", *args],
            input=input,
            capture_output=True,
            timeout=120,
            check=False,
            shell=False,
        )
    except (subprocess.SubprocessError, OSError):
        raise LabError(f"docker {args[0]} failed to execute") from None
    if p.returncode != 0:
        # stderr/args deliberately omitted: may carry secrets
        raise LabError(f"docker {args[0]} failed (exit {p.returncode})")
    return p.stdout.decode("utf-8", "replace").strip()


def _bind(src: Path, dst: str, write=False) -> str:
    s = str(Path(src).resolve(strict=True))
    if "," in s or "," in dst:
        raise LabError("unsafe mount path")
    return f"type=bind,src={s},dst={dst}" + ("" if write else ",readonly")


class Lab:
    def __init__(self, root: Path, databases: bool = False):
        """`databases`: supplier and buyer each keep their records in one of their own."""
        self.root = Path(root)
        self.databases = ("supplier", "buyer") if databases else ()
        self.prefix = "studio-lab-" + secrets.token_hex(5)
        self.network = None
        self.t = None
        self._owned = {}  # name -> container ID

    def __enter__(self):
        try:
            self.start()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def start(self) -> None:
        _local_only()
        self.root.mkdir(mode=0o700)  # exclusive: FileExistsError if present
        os.chmod(self.root, 0o700)
        keys.provision(self.root / "keys")
        words = {role: secrets.token_hex(32) for role in self.databases}
        keys.configure(self.root / "keys", words)
        files = self.root / "files"
        files.mkdir(mode=0o700)
        nid = docker(
            [
                "network",
                "create",
                "--internal",
                "--label",
                f"{LABEL}={self.prefix}",
                self.prefix + "-net",
            ]
        )
        if not _ID.match(nid):
            raise LabError("unexpected network id")
        self.network = nid
        self.t = Transport(self.prefix + "-bridge", self.root / "keys")
        self.run(
            "bridge",
            PY,
            "--mount",
            _bind(HERE / "bridge.py", "/opt/bridge.py"),
            cmd=("tail", "-f", "/dev/null"),
        )
        for role, word in words.items():
            self._database(role, word)
        for role in keys.ROLES:
            opts = [
                "--network-alias",
                role,
                "--mount",
                _bind(TARGET, "/edc"),
                "--mount",
                _bind(self.root / "keys" / role, "/keys"),
            ]
            if role == "supplier":
                opts += ["--mount", _bind(files, "/exchange")]
            if role in words:
                state = self.root / f"state-{role}"
                state.mkdir(mode=0o700)
                opts += ["--mount", _bind(state, "/state", write=True)]
            self.run(role, JRE, *opts, cmd=KEEPING if role in words else JAVA)
        self.ready()

    def _database(self, role, word) -> None:
        """One PostgreSQL for one connector. Its data stays when it is started again."""
        file = self.root / f"db-{role}.env"
        file.touch(mode=0o600, exist_ok=False)
        file.write_text(
            f"POSTGRES_USER=edc\nPOSTGRES_DB=edc\nPOSTGRES_PASSWORD={word}\n"
        )
        name = f"db-{role}"
        self.run(
            *(name, PG, "--user", "postgres", "--network-alias", name),
            *("--tmpfs", "/var/run/postgresql:rw,mode=1777", "--env-file", str(file)),
        )
        file.unlink()
        deadline = time.monotonic() + 60
        while True:
            try:  # over TCP: the server that prepares the folder does not listen there
                self.exec(name, "pg_isready", "-q", "-h", "127.0.0.1", "-U", "edc")
                return
            except LabError:
                if time.monotonic() >= deadline:
                    raise LabError(f"{name} not ready") from None
                time.sleep(0.3)

    def ready(self, timeout=60) -> None:
        """Wait for each connector's own ready line. Call it again after a restart.

        Nothing may be asked over HTTP before that: an address requested while the
        connector still registers its APIs can answer 404 until the next restart.
        """
        deadline = time.monotonic() + timeout
        for role in keys.ROLES:
            cid = self._owned[role]
            since = docker(["inspect", "-f", "{{.State.StartedAt}}", cid])
            while not _READY.search(docker(["logs", "--since", since, cid])):
                if time.monotonic() >= deadline:
                    raise LabError(f"{role} not ready")
                time.sleep(0.5)

    def run(self, name, image, *opts, cmd=(), network=None) -> str:
        if not _NAME.match(name) or name in self._owned:
            raise LabError("invalid or duplicate container name")
        if "@sha256:" not in image:
            raise LabError("image must be pinned by digest")
        for o in opts:
            if str(o).split("=", 1)[0] in _BANNED:
                raise LabError("option not allowed")
        net = network or self.network
        if net is None:
            raise LabError("lab not started")
        if net != self.network:
            raise LabError("only the lab network is allowed")
        full = f"{self.prefix}-{name}"
        cid = docker(
            [
                "run",
                "-d",
                "--pull",
                "never",
                "--name",
                full,
                "--label",
                f"{LABEL}={self.prefix}",
                "--network",
                net,
                *HARDEN,
                *opts,
                image,
                *cmd,
            ]
        )
        if not _ID.match(cid):
            raise LabError("unexpected container id")
        self._owned[name] = cid
        return full

    def remove(self, name) -> None:
        cid = self._owned.get(name)
        if cid is None:
            raise LabError("container not owned by this lab")
        lbl = docker(["inspect", "-f", f'{{{{index .Config.Labels "{LABEL}"}}}}', cid])
        if lbl != self.prefix:
            raise LabError("label mismatch; refusing removal")
        docker(["rm", "-f", "-v", cid])
        del self._owned[name]

    def exec(self, name, *args, data: bytes = b"") -> bytes:
        cid = self._owned.get(name)
        if cid is None:
            raise LabError("container not owned by this lab")
        _local_only()
        try:
            p = subprocess.run(
                ["docker", "exec", "-i", cid, *args],
                input=data,
                capture_output=True,
                timeout=120,
                check=False,
            )
        except (subprocess.SubprocessError, OSError):
            raise LabError("exec failed to execute") from None
        if p.returncode != 0:
            raise LabError(f"exec in {name} failed (exit {p.returncode})")
        return p.stdout

    def close(self) -> None:
        failed = []
        for name in reversed(list(self._owned)):
            try:
                self.remove(name)
            except LabError:
                failed.append(name)
        if self.network and not failed:
            try:
                docker(["network", "rm", self.network])
                self.network = None
            except LabError:
                failed.append("network")
        if failed:
            raise LabError("cleanup incomplete: " + ", ".join(failed))
