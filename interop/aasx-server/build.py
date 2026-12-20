# SPDX-License-Identifier: MPL-2.0
"""Build a local derivative of the tested AASX Server demo from pinned source."""

import argparse
import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

REVISION = "b092dbed87d6dcb38a77d9b972d49f270e3bc0a9"


def patch(root: Path) -> None:
    p = root / "src/AasxCsharpLibrary/AdminShellPackageEnv.cs"
    b = p.read_bytes()
    if (
        hashlib.sha256(b).hexdigest()
        != "880107b702d7b158c416561ac45623ee619b7a64148c549f8ade9d9336b338f1"
    ):
        raise RuntimeError(f"{p}: SHA256 mismatch, refusing to patch drifted file")
    a = b"                            aasEnv = Jsonization.Deserialize.EnvironmentFrom(node);"
    if b.count(a) != 1:
        raise RuntimeError(f"{p}: JSON deserialize anchor not unique")
    j = b.index(a)
    ind = b" " * 28
    i = j + len(a)
    nl = b"\r\n" if b[i : i + 2] == b"\r\n" else b"\n"
    ins = b"".join(
        nl + ind + x
        for x in (
            b"// build.py patch: null check + set openPackage after JSON deserialize",
            b"if (aasEnv == null)",
            b'    throw new Exception("Type error for JSON file!");',
            b"openPackage = package;",
        )
    )
    p.write_bytes(patch_save(b[:i] + ins + b[i:]))


def patch_save(b: bytes) -> bytes:
    tag = b"// build.py patch(save):"
    if tag in b:
        raise RuntimeError("save patch already applied")
    nl = b"\r\n" if b"\r\n" in b else b"\n"
    ind = b" " * 28
    reps = (
        (
            b"var       jsonString = JsonSerializer.Serialize(_aasEnv, _jsonSerializerOptions);",
            b"var       jsonString = Jsonization.Serialize.ToJsonObject(_aasEnv).ToJsonString(); "
            + tag
            + b" native AAS JSON, no $id",
        ),
        (
            b"new Uri(aas_spec_fn, UriKind.RelativeOrAbsolute),"
            + nl
            + ind
            + b"System.Net.Mime.MediaTypeNames.Text.Xml, CompressionOption.Maximum);",
            b"new Uri(aas_spec_fn, UriKind.RelativeOrAbsolute),"
            + nl
            + ind
            + b'(prefFmt == SerializationFormat.Json ? "application/json" : '
            + b"System.Net.Mime.MediaTypeNames.Text.Xml), CompressionOption.Maximum); "
            + tag
            + b" JSON vs XML content type",
        ),
    )
    for old, new in reps:
        if b.count(old) != 1:
            raise RuntimeError(f"save anchor not unique: {old[:50]!r}")
        b = b.replace(old, new, 1)
    return b


def main():
    ap = argparse.ArgumentParser(
        description="Build image locally from upstream checkout"
    )
    ap.add_argument("checkout", type=Path)
    ap.add_argument("output", type=Path)
    a = ap.parse_args()

    for var in ("DOCKER_HOST", "BUILDX_BUILDER"):
        if var in os.environ:
            raise SystemExit(f"refusing: {var} is set")
    if a.output.exists() or a.output.is_symlink():
        raise SystemExit(f"refusing to overwrite {a.output}")

    ctx = subprocess.check_output(["docker", "context", "show"], text=True).strip()
    host = subprocess.run(
        ["docker", "context", "inspect", ctx, "--format", "{{.Endpoints.docker.Host}}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not host.startswith("unix://"):
        raise SystemExit("Build requires a local Docker context with a Unix socket.")

    rev = subprocess.check_output(
        [
            "git",
            "--no-replace-objects",
            "-C",
            str(a.checkout),
            "rev-parse",
            "--verify",
            f"{REVISION}^{{commit}}",
        ],
        text=True,
    ).strip()
    if rev != REVISION:
        raise SystemExit("REVISION must be a full commit SHA")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        root = tmp / "ctx"
        root.mkdir()
        tar = subprocess.run(
            [
                "git",
                "--no-replace-objects",
                "-C",
                str(a.checkout),
                "archive",
                "--format=tar",
                REVISION,
                "src/AasxCsharpLibrary",
                "src/AasCore.Aas3_1",
                "src/Contracts",
                "src/AasxServerDB",
            ],
            check=True,
            stdout=subprocess.PIPE,
        ).stdout
        with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
            tf.extractall(root, filter="data")
        shutil.copyfile(
            Path(__file__).resolve().parent / "Dockerfile", root / "Dockerfile"
        )
        patch(root)

        iid = tmp / "image.id"
        subprocess.run(
            [
                "docker",
                "--context",
                ctx,
                "build",
                "--builder",
                ctx,
                "--platform",
                "linux/arm64",
                "--load",
                "--iidfile",
                str(iid),
                str(root),
            ],
            check=True,
        )
        digest = iid.read_text().strip()

    algo, _, hexpart = digest.partition(":")
    if (
        algo != "sha256"
        or len(hexpart) != 64
        or any(c not in "0123456789abcdef" for c in hexpart)
    ):
        raise SystemExit(f"unexpected image id: {digest!r}")

    with open(a.output, "x") as f:
        f.write(digest + "\n")


if __name__ == "__main__":
    main()
