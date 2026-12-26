# SPDX-License-Identifier: MPL-2.0
"""Prepare or independently verify a private, offline Studio handoff.

Always run this code from a reviewed checkout. The detached signature is made
separately. No command in this module publishes a tag, image or package.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from contents import (
    buyer_materials,
    distribution,
    notices,
    runtime_notices,
    sources,
    verifier,
)
from runtime_inventory import reconcile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".github/scripts"))

from release_evidence import REPOSITORY, digest, index_evidence
from release_version import check, parse_version

NAMESPACE = "idta-smt-studio-candidate"
SUMS = "SHA256SUMS"
SIGNATURE = SUMS + ".sig"
PLATFORMS = ("linux/amd64", "linux/arm64")


def _run(*cmd: str | Path, cwd: Path = ROOT) -> str:
    return subprocess.check_output(cmd, cwd=cwd, text=True, timeout=90).strip()


def names(version: str) -> set[str]:
    parse_version(version)
    base = "idta-submodel-editor-" + version
    studio = f"idta-submodel-editor-studio-{version}"
    return {
        *distribution(version),
        f"{base}-source.tar.gz",
        f"{studio}.oci.tar",
        f"{studio}.spdx.json",
        f"{studio}.provenance.json",
        "NOTICES.txt",
        "candidate.json",
    }


def checksums(directory: Path, version: str) -> bytes:
    result = []
    for name in sorted(names(version)):
        with (directory / name).open("rb") as file:
            value = hashlib.file_digest(file, "sha256").hexdigest()
        result.append(f"{value}  {name}\n")
    return "".join(result).encode()


def inspect_image(
    archive: Path, version: str, commit: str, platform: str, source: dict[str, bytes]
):
    """Check all raw blobs, platform, source revision, image and evidence subjects."""
    with tarfile.open(archive, mode="r:") as oci:
        entries = oci.getmembers()
        if len(entries) != len({m.name for m in entries}):
            raise ValueError("Duplicate OCI members.")
        for member in entries:
            if member.isdir() and member.name in ("blobs", "blobs/sha256"):
                continue
            if not member.isfile():
                raise ValueError("Only regular OCI files are permitted.")
            if member.name in ("index.json", "oci-layout"):
                continue
            matched = re.fullmatch(r"blobs/sha256/([a-f0-9]{64})", member.name)
            if not matched:
                raise ValueError("Unexpected OCI member.")
            with oci.extractfile(member) as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != matched.group(1):
                    raise ValueError("Corrupt OCI blob.")

        def document(name):
            item = oci.getmember(name)
            if item.size > 64 * 1024 * 1024:
                raise ValueError("Unexpectedly large OCI metadata.")
            return json.loads(oci.extractfile(item).read())

        def blob(key, kind):
            return document("blobs/sha256/" + digest(key)[7:])

        def resolve(desc):
            key = digest(desc["digest"])
            if oci.getmember("blobs/sha256/" + key[7:]).size != desc["size"]:
                raise ValueError("Unexpected OCI descriptor size.")
            return key

        if document("oci-layout") != {"imageLayoutVersion": "1.0.0"}:
            raise ValueError("Unsupported OCI layout.")
        root = document("index.json")["manifests"]
        if (
            len(root) != 1
            or root[0]["mediaType"] != "application/vnd.oci.image.index.v1+json"
        ):
            raise ValueError("Expected one Studio image index.")
        key = resolve(root[0])
        manifest = blob(key, "manifest")
        evidence = index_evidence("studio", key, version, commit, platform, blob)
        image = None
        materials = None
        for item in manifest["manifests"]:
            link = resolve(item)
            obj = blob(link, "manifest")
            config = resolve(obj["config"])
            for layer in obj["layers"]:
                resolve(layer)
            if item["platform"]["os"] == "linux":
                settings = blob(config, "blob")
                if f"{settings['os']}/{settings['architecture']}" != platform:
                    raise ValueError("OCI config platform mismatch.")
                if settings["config"]["User"] != "10001:10001":
                    raise ValueError("Unexpected Studio service account.")
                materials = runtime_notices(oci, obj["layers"], source)
                image = link
        if materials is None:
            raise ValueError("Missing web application image.")
        return key, image, evidence, materials


def _evidence(
    folder: Path, version: str, commit: str, platform: str
) -> dict[str, bytes]:
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or platform not in PLATFORMS:
        raise ValueError("Provide the approved full commit and platform.")
    parse_version(version)
    source = sources(
        folder / f"idta-submodel-editor-{version}-source.tar.gz", ROOT, commit, version
    )
    package = verifier(folder, version, source)
    index, manifest, assets, (runtime_text, notices_report) = inspect_image(
        folder / f"idta-submodel-editor-studio-{version}.oci.tar",
        version,
        commit,
        platform,
        source,
    )
    inventory = json.loads(assets[f"idta-submodel-editor-studio-{version}.spdx.json"])[
        "packages"
    ]
    review = reconcile(inventory, notices_report, runtime_text)
    record = {
        "format": 2,
        "product": "Supplier Studio web and offline verifier",
        "version": version,
        "commit": commit,
        "platform": platform,
        "indexDigest": index,
        "imageManifest": manifest,
        "verifier": package,
        "runtimeInventory": {
            "spdxPackages": len(inventory),
            "installedNotices": notices_report,
            "reviewPointers": review,
            "withoutDeclaredLicence": sorted(row["name"] for row in review),
            "scope": "Image inventory. Browser notices are attached separately. Review dependency and distribution terms before shipping.",
        },
        "scope": "Private candidate. Verify approval and signing authority independently before use.",
    }
    if "deploy/studio/buyer_kit.py" in source:
        record["format"] = 3
        record["buyerMaterials"] = {
            name: hashlib.sha256(data).hexdigest()
            for name, data in buyer_materials(source.__getitem__).items()
        }
    return {
        **assets,
        "NOTICES.txt": notices(source)
        + b"\n--- Deployed browser dependencies ---\n"
        + runtime_text,
        "candidate.json": (
            json.dumps(record, sort_keys=True, indent=2) + "\n"
        ).encode(),
    }


def _build(root: Path, folder: Path, version: str, commit: str, platform: str) -> None:
    pipeline = (root / ".github/workflows/release.yml").read_text()
    scanner = re.search(
        r"^  SCANNER_IMAGE: (docker/buildkit-syft-scanner@sha256:[a-f0-9]{64}) ",
        pipeline,
        re.MULTILINE,
    )
    if not scanner:
        raise ValueError("The reviewed SBOM scanner pin is missing.")
    env = {
        **os.environ,
        "SOURCE_DATE_EPOCH": _run(
            "git", "show", "-s", "--format=%ct", commit, cwd=root
        ),
    }
    subprocess.run(
        [sys.executable, "-I", "-m", "build", "--no-isolation", "--outdir", folder],
        cwd=root,
        env=env,
        check=True,
        timeout=300,
    )
    base = "idta-submodel-editor-" + version
    _run(
        "git",
        "archive",
        "--format=tar.gz",
        f"--prefix={base}/",
        "--output",
        folder / f"{base}-source.tar.gz",
        commit,
        cwd=root,
    )
    archive = folder / f"idta-submodel-editor-studio-{version}.oci.tar"
    if "," in str(archive):
        raise ValueError("Use an output directory without commas for the OCI exporter.")
    subprocess.run(
        [
            "docker",
            "buildx",
            "build",
            "--platform",
            platform,
            "--build-arg",
            f"REVISION={commit}",
            "-f",
            "deploy/studio/Dockerfile",
            "--label",
            "org.opencontainers.image.title=IDTA Submodel Editor studio",
            "--label",
            f"org.opencontainers.image.version={version}",
            "--attest",
            f"type=sbom,generator={scanner.group(1)}",
            "--provenance=mode=max,version=v1",
            "--output",
            f"type=oci,dest={archive}",
            "-t",
            # A local import restores the archive name as well as its contents.
            # Keep two architectures of the same candidate in separate repositories.
            f"studio-private-{platform.split('/')[1]}:{version}-{commit[:12]}",
            ".",
        ],
        cwd=root,
        check=True,
        timeout=1800,
        env={**env, "BUILDX_GIT_INFO": "true"},
    )


def prepare(folder: Path, platform: str) -> dict:
    commit = _run("git", "rev-parse", "HEAD")
    with tempfile.TemporaryDirectory(prefix="studio-export-") as stage:
        root = Path(stage) / "source"
        # Exclude ignored files and local edits even from the build context.
        _run("git", "clone", "--quiet", "--no-hardlinks", "--no-checkout", ROOT, root)
        _run(
            "git",
            "remote",
            "set-url",
            "origin",
            f"https://github.com/{REPOSITORY}.git",
            cwd=root,
        )
        _run("git", "checkout", "--quiet", "--detach", commit, cwd=root)
        version = check(root)
        check(root, "v" + version)
        folder.mkdir(parents=True, mode=0o700, exist_ok=False)
        _build(root, folder, version, commit, platform)
    for name, data in _evidence(folder, version, commit, platform).items():
        (folder / name).write_bytes(data)
    if {entry.name for entry in folder.iterdir()} != names(version):
        raise ValueError("Build produced an unexpected set of artifacts.")
    (folder / SUMS).write_bytes(checksums(folder, version))
    return json.loads((folder / "candidate.json").read_bytes())


def verify_signature(folder: Path, signers: Path, identity: str) -> bytes:
    """Verify the release manifest. Callers must also check their payloads."""
    if not signers.is_file() or signers.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Use an independent allowed signers file.")
    if not re.fullmatch(r"[A-Za-z0-9_.@+-]{1,160}", identity):
        raise ValueError("Specify a single approved signing principal.")
    if (folder / SUMS).stat().st_size > 64 * 1024:
        raise ValueError("Unexpected release manifest size.")
    manifest = (folder / SUMS).read_bytes()
    subprocess.run(
        [
            "ssh-keygen",
            "-Y",
            "verify",
            "-f",
            signers,
            "-I",
            identity,
            "-n",
            NAMESPACE,
            "-s",
            folder / SIGNATURE,
        ],
        input=manifest,
        check=True,
        timeout=30,
        stdout=subprocess.DEVNULL,
    )
    return manifest


def verify(
    folder: Path, version: str, commit: str, platform: str, signers: Path, identity: str
) -> dict:
    """The expected revision, signing principal and key policy come from the recipient."""
    paths = list(folder.iterdir())
    if {p.name for p in paths} != names(version) | {SUMS, SIGNATURE} or any(
        p.is_symlink() or not p.is_file() for p in paths
    ):
        raise ValueError("Provide the exact signed file set in a clean directory.")
    manifest = verify_signature(folder, signers, identity)
    if manifest != checksums(folder, version):
        raise ValueError("Candidate checksums differ.")
    for name, expected in _evidence(folder, version, commit, platform).items():
        if (folder / name).read_bytes() != expected:
            raise ValueError(f"{name} differs from the signed inputs.")
    return json.loads((folder / "candidate.json").read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    build = commands.add_parser(
        "prepare", help="Build the committed version into a new directory."
    )
    check_files = commands.add_parser(
        "verify", help="Check a signed bundle without running it."
    )
    for cmd in (build, check_files):
        cmd.add_argument("directory", type=Path)
        cmd.add_argument("--platform", required=True, choices=PLATFORMS)
    check_files.add_argument("--commit", required=True)
    check_files.add_argument("--version", required=True)
    check_files.add_argument("--signers", required=True, type=Path)
    check_files.add_argument("--identity", required=True)
    args = parser.parse_args()
    folder = args.directory.resolve()
    if args.action == "prepare":
        result = prepare(folder, args.platform)
    else:
        result = verify(
            folder,
            args.version,
            args.commit,
            args.platform,
            args.signers,
            args.identity,
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
