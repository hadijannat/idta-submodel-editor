# SPDX-License-Identifier: MPL-2.0
"""Create the exact assets the recipient will verify, using the signed image indexes."""

import os
import subprocess
from pathlib import Path

from release_evidence import COMPONENTS, IMAGE_PREFIX, digest, evidence
from release_version import REPO_ROOT, check
from verify_release import SUMS, checksums, identity


def collect(directory: Path, tag: str, commit: str) -> None:
    flags = identity(tag, commit)
    version = check(REPO_ROOT, tag)
    directory.mkdir()
    images = []
    for component in COMPONENTS:
        sha = digest(os.environ[f"{component.upper()}_DIGEST"])
        ref = f"{IMAGE_PREFIX}-{component}@{sha}"
        subprocess.run(["cosign", "verify", *flags, ref], check=True, stdout=subprocess.DEVNULL, timeout=180)
        for name, data in evidence(component, sha, version, commit).items():
            (directory / name).write_bytes(data)
        images.append(ref + "\n")
    (directory / "images.txt").write_text("".join(images), encoding="ascii")
    base = f"idta-submodel-editor-{version}"
    subprocess.run(
        [
            "git",
            "archive",
            "--format=tar.gz",
            f"--prefix={base}/",
            "--output",
            directory / f"{base}-source.tar.gz",
            commit,
        ],
        check=True,
    )
    (directory / SUMS).write_bytes(checksums(directory, version))


if __name__ == "__main__":
    collect(Path("dist"), os.environ["GITHUB_REF_NAME"], os.environ["GITHUB_SHA"])
