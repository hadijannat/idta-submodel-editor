# SPDX-License-Identifier: MPL-2.0
"""Build a local derivative of the tested AASX Server demo from pinned source."""

import argparse
import hashlib
import io
import os
import re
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


DB_SHA256 = {
    "Entities/SMSet.cs": "1d1f64b320087e94a881de581a14ce6589186c711125b7f82fbc88957a533cb7",
    "Entities/SMESet.cs": "301a0b264298ba49e5291e186552dc5fad87856082bb158b6a8846cdc4f0d329",
    "VisitorAASX.cs": "0121b1a90ada53c529c091ef60e51ded464077edb2824b63f4bd32d9ee7c9f8e",
    "CrudOperator.cs": "bac60035e7468d8ad493c83a3b129e13af425e67c84d538897f8f4269edfbec8",
    "Serializer.cs": "80bc3f1db269fdc64f90f348ecd8ba55849d1b0e65d1207b18acab1aa039a7da",
}
MARKER = "Local-Patch: AasxServerDB"
P = r"src/AasxServerDB/[\w.-]+(?:/[\w.-]+)*"
HDR = re.compile(rf"^(?:diff --git a/({P}) b/\1|--- a/{P}|\+\+\+ b/{P})$")


def patch_database(root: Path) -> None:
    root = root.resolve()
    db = root / "src" / "AasxServerDB"
    for name, want in DB_SHA256.items():
        got = hashlib.sha256((db / name).read_bytes()).hexdigest()
        if got != want:
            raise RuntimeError(f"{name}: sha256 {got} != {want}")
        # Apply the text patches to LF-normalized copies only after checking the original bytes.
        source = db / name
        data = source.read_bytes().replace(b"\r\n", b"\n")
        if source.name == "VisitorAASX.cs":
            old = b" " * 24 + b"case DataTypeDefXsd.DateTime:" + b" " * 7 + b"\n"
            if data.count(old) != 1:
                raise RuntimeError(
                    f"{name}: expected exactly one trailing-space DateTime line"
                )
            data = data.replace(old, old[:-8] + b"\n")
        source.write_bytes(data)
    patches = sorted((Path(__file__).resolve().parent / "patches").glob("*.patch"))
    if not patches:
        raise RuntimeError("no patches found")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(root.parent)
    if (
        subprocess.run(
            ["git", "rev-parse", "--git-dir"], cwd=root, env=env, capture_output=True
        ).returncode
        == 0
    ):
        raise RuntimeError(f"{root} is inside a git repository")
    for p in patches:
        lines = p.read_text(encoding="utf-8").splitlines()
        if MARKER not in lines[:20]:
            raise RuntimeError(f"{p.name}: missing local marker")
        hdr = [
            line for line in lines if line.startswith(("diff --git", "--- ", "+++ "))
        ]
        if not hdr or any(".." in line or not HDR.match(line) for line in hdr):
            raise RuntimeError(f"{p.name}: path outside a/src/AasxServerDB/")
        for extra in (["--check"], []):
            subprocess.run(
                ["git", "apply", "--whitespace=error-all", *extra, str(p)],
                cwd=root,
                env=env,
                check=True,
            )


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
        patch_database(root)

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
