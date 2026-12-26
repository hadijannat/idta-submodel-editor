#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Verify a complete release using trusted tag and commit inputs. Requires Cosign and Crane."""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import tarfile
from pathlib import Path

from release_evidence import COMPONENTS, IMAGE_PREFIX, REPOSITORY, digest, evidence
from release_version import VersionError, parse_version

SUMS = "SHA256SUMS"
BUNDLE = SUMS + ".sigstore.json"


def identity(tag: str, commit: str) -> list[str]:
    if not tag.startswith("v") or not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("expected v-prefixed release tag and full commit SHA")
    parse_version(tag[1:])
    return [
        "--certificate-identity",
        f"https://github.com/{REPOSITORY}/.github/workflows/release.yml@refs/tags/{tag}",
        "--certificate-oidc-issuer",
        "https://token.actions.githubusercontent.com",
        "--certificate-github-workflow-sha",
        commit,
    ]


def assets(version: str) -> set[str]:
    return {
        "images.txt",
        f"idta-submodel-editor-{version}-source.tar.gz",
        *(
            f"idta-submodel-editor-{c}-{version}.{ext}.json"
            for c in COMPONENTS
            for ext in ("spdx", "provenance")
        ),
    }


def checksums(directory: Path, version: str) -> bytes:
    lines = []
    for name in sorted(assets(version)):
        with (directory / name).open("rb") as f:
            lines.append(f"{hashlib.file_digest(f, 'sha256').hexdigest()}  {name}\n")
    return "".join(lines).encode("ascii")


def check_source(directory: Path, version: str, commit: str) -> None:
    prefix = f"idta-submodel-editor-{version}"
    with tarfile.open(directory / f"{prefix}-source.tar.gz", "r:gz") as source:
        if source.pax_headers.get("comment") != commit:
            raise ValueError("source archive commit does not match")
        member = source.getmember(f"{prefix}/VERSION")
        if not member.isfile() or member.size != len(version) + 1:
            raise ValueError("invalid VERSION in source archive")
        with source.extractfile(member) as f:
            if f.read() != f"{version}\n".encode():
                raise ValueError("source archive version does not match")


def check_directory(directory: Path, version: str) -> None:
    paths = list(directory.iterdir())
    if {p.name for p in paths} != assets(version) | {SUMS, BUNDLE} or any(
        p.is_symlink() or not p.is_file() for p in paths
    ):
        raise ValueError("expected only the eight regular release files in a clean directory")


def verify(directory: Path, tag: str, commit: str) -> None:
    flags = identity(tag, commit)
    version = tag[1:]
    check_directory(directory, version)
    subprocess.run(
        ["cosign", "verify-blob", "--bundle", directory / BUNDLE, *flags, directory / SUMS],
        check=True,
        timeout=180,
    )
    # Reconstruct the manifest from known filenames. Never open a path supplied by the download.
    if (directory / SUMS).read_bytes() != checksums(directory, version):
        raise ValueError("checksums or file list do not match")
    check_source(directory, version, commit)
    refs = (directory / "images.txt").read_text(encoding="ascii").splitlines()
    for component, ref in zip(COMPONENTS, refs, strict=True):
        repo, _, sha = ref.partition("@")
        if repo != f"{IMAGE_PREFIX}-{component}":
            raise ValueError(f"unexpected {component} image")
        digest(sha)
        subprocess.run(["cosign", "verify", *flags, ref], check=True, stdout=subprocess.DEVNULL, timeout=180)
        for name, data in evidence(component, sha, version, commit).items():
            if (directory / name).read_bytes() != data:
                raise ValueError(f"{name} differs from the signed image")
        print(f"Verified {ref}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--tag", required=True, help="expected tag, e.g. v1.2.3-rc.1")
    parser.add_argument("--commit", required=True, help="full commit SHA from a trusted source")
    args = parser.parse_args()
    try:
        verify(args.directory, args.tag, args.commit)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        VersionError,
        tarfile.TarError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"verification failed: {exc}", file=sys.stderr)
        return 1
    print(f"Verified {args.tag} at {args.commit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
