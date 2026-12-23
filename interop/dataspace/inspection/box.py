# SPDX-License-Identifier: MPL-2.0
"""Lab Docker adapter for the buyer inspection probe (network=none, pinned image)."""

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

import runtime
from runtime import LabError

from .claims import Refused, Unfit

IMAGE = "python@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf"
SUMS = "3173cfa82e3bbf6d06bb4a92505fdd0476adb4d2427ee78320063762077227ab"
PKG = Path(__file__).resolve().parent
TIMEOUT = 600
OWNER = "owner=studio-receipt"
REASONS = frozenset({"received-digest", "pins-mismatch"})
UNFIT = REASONS | {"not-passed"}
SCRIPT = (
    f'test "$(sha256sum SHA256SUMS | cut -d" " -f1)" = {SUMS}\n'
    "sha256sum --check SHA256SUMS > /dev/null\n"
    "python -m pip install --no-index --disable-pip-version-check --no-cache-dir"
    " --no-compile --target=/tmp/wheels --find-links=wheelhouse --require-hashes"
    " -r requirements.txt >&2\n"
    "cd /opt\n"
    'PYTHONNOUSERSITE=1 PYTHONPATH=/tmp/wheels exec python -B -m inspection.probe "$1"\n'
)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class Buyer:
    def __init__(self, kit: Path, original: bytes):
        self.kit = Path(kit)
        self.original = bytes(original)
        self.volume = None
        self.public_pem = None
        self.trusted = None

    def __enter__(self):
        runtime._local_only()
        name = "studio-receipt-" + secrets.token_hex(8)
        runtime.docker(["volume", "create", "--label", OWNER, name])
        self.volume = name
        try:
            out = self._run("init", {"/buyer/order.json": self.original}, rw=True)
            if not isinstance(out, dict) or set(out) != {"publicPem", "orderSha256"}:
                raise LabError("init: unexpected output shape")
            if out["orderSha256"] != _sha(self.original):
                raise LabError("init: held order hash mismatch")
            pem = out["publicPem"]
            if not isinstance(pem, str) or not pem.startswith(
                "-----BEGIN PUBLIC KEY-----"
            ):
                raise LabError("init: bad public key")
            self.public_pem = pem.encode("ascii")
            self.trusted = _sha(self.public_pem)
        except BaseException:
            try:
                self._clean()
            except LabError as e:
                raise LabError("init failed; buyer volume cleanup failed") from e
            raise
        return self

    def __exit__(self, *exc):
        self._clean()
        return False

    def _clean(self):
        v, self.volume = self.volume, None
        if v:
            try:
                runtime.docker(["volume", "rm", v])
            except LabError:
                raise LabError(f"buyer volume cleanup failed: {v}") from None

    def hold(self, order: bytes) -> str:
        """Add an order to those the buyer has placed."""
        out = self._run("hold", {"/buyer/order.json": order}, rw=True)
        if out != {"orderSha256": _sha(order)}:
            raise LabError("hold: held order hash mismatch")
        return out["orderSha256"]

    def candidate(self, product: bytes, order: str | None = None) -> dict:
        which = (order or _sha(self.original)).encode("ascii")
        out = self._run(
            "inspect-candidate",
            {"/input/product.aasx": product, "/input/order.sha256": which},
        )
        if not isinstance(out, dict) or set(out) != {"pins"}:
            raise LabError("candidate: unexpected output shape")
        return out["pins"]

    def inspect(self, product: bytes, binding: dict) -> dict:
        raw = json.dumps(binding, sort_keys=True, separators=(",", ":")).encode()
        out = self._run(
            "inspect", {"/input/product.aasx": product, "/input/binding.json": raw}
        )
        if not isinstance(out, dict) or set(out) != {"envelope", "inspection"}:
            raise LabError("inspect: unexpected output shape")
        return out

    def expect_refusal(self, product: bytes, binding: dict) -> str:
        raw = json.dumps(binding, sort_keys=True, separators=(",", ":")).encode()
        out = self._run(
            "inspect",
            {"/input/product.aasx": product, "/input/binding.json": raw},
            refuse=True,
        )
        return out["refused"]

    def _run(
        self, cmd: str, files: dict, rw: bool = False, refuse: bool = False
    ) -> dict:
        if not self.volume:
            raise LabError("buyer not initialised")
        runtime._local_only()
        cname = self.volume + "-" + secrets.token_hex(4)
        tmp = tempfile.mkdtemp(prefix="studio-receipt-")
        try:
            os.chmod(tmp, 0o700)
            args = [
                "run",
                "--pull=never",
                "--rm",
                "--name",
                cname,
                "--label",
                OWNER,
                "--platform",
                "linux/amd64",
                "--network=none",
                "--read-only",
                "--tmpfs",
                "/tmp:exec,size=500m",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "-w",
                "/verify",
                "--mount",
                f"type=volume,src={self.volume},dst=/vault"
                + ("" if rw else ",readonly"),
                "--mount",
                runtime._bind(PKG, "/opt/inspection"),
                "--mount",
                runtime._bind(self.kit, "/verify"),
            ]
            for i, (dst, data) in enumerate(files.items()):
                p = Path(tmp) / f"in{i}"
                p.write_bytes(data)
                os.chmod(p, 0o444)
                args += ["--mount", runtime._bind(p, dst)]
            args += [IMAGE, "sh", "-ec", SCRIPT, "sh", cmd]
            try:
                p = subprocess.run(
                    ["docker", *args],
                    capture_output=True,
                    timeout=TIMEOUT,
                    check=False,
                    shell=False,
                    stdin=subprocess.DEVNULL,
                )
            except subprocess.TimeoutExpired:
                self._kill(cname)
                raise LabError(f"probe {cmd} timed out") from None
            except (subprocess.SubprocessError, OSError):
                self._kill(cname)
                raise LabError(f"probe {cmd} failed to execute") from None
            if b"PRIVATE KEY" in p.stdout:
                raise LabError(f"probe {cmd}: key material in output")
            if p.returncode == 3 and not refuse:
                raise self._refused(cmd, p.stdout)
            if p.returncode != (3 if refuse else 0):
                # stderr deliberately not surfaced: may carry secrets
                raise LabError(f"probe {cmd} failed (exit {p.returncode})")
            try:
                out = json.loads(p.stdout.decode("utf-8"))
            except ValueError:
                raise LabError(f"probe {cmd}: malformed output") from None
            if refuse and not (
                isinstance(out, dict)
                and set(out) == {"refused"}
                and out["refused"] in REASONS
            ):
                raise LabError(f"probe {cmd}: refusal not machine-readable")
            return out
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @staticmethod
    def _refused(cmd, said):
        try:
            why = json.loads(said)["refused"]
        except (ValueError, KeyError, TypeError):
            return LabError(f"probe {cmd}: malformed output")
        kind = Unfit if why in UNFIT else Refused
        return kind(f"inspection: {str(why)[:40]}")

    @staticmethod
    def _kill(cname: str):
        try:
            runtime.docker(["rm", "-f", cname])
        except LabError:
            pass
