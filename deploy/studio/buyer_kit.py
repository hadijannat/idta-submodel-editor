# SPDX-License-Identifier: MPL-2.0
"""Prepare and independently check an offline, single-platform Studio verifier."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import struct
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

import candidate
from buyer_wheels import HASH, digest, pinned_artifacts, read_file, reconcile, wheel_set
from contents import buyer_materials, distribution
from runtime_inventory import MAX_TOTAL, normalized

TARGET = re.compile(r"(linux|macos|windows)/(amd64|arm64)/cp3(?:11|12|13|14)")
RELEASE_FILES = {candidate.SUMS, candidate.SIGNATURE, "candidate.json"}
MATERIALS = {"buyer.lock", "buyer-notices.txt"}
FILES = (
    RELEASE_FILES
    | MATERIALS
    | {"inventory.json", "install.lock", "wheel-notices.txt", "wheels"}
)


def local_target() -> str:
    machine = platform.machine().lower()
    cpu = {"aarch64": "arm64", "x86_64": "amd64"}.get(machine, machine)
    system = {"darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)
    target = f"{system}/{cpu}/cp{sys.version_info.major}{sys.version_info.minor}"
    if (
        sys.implementation.name != "cpython"
        or struct.calcsize("P") != 8
        or sysconfig.get_config_var("Py_GIL_DISABLED")
        or not TARGET.fullmatch(target)
    ):
        raise ValueError("Check the supported CPython target.")
    return target


def signed_inputs(folder, version, commit, image_platform, signers, identity):
    """The subset carries the original release signature, never an embedded trust key."""
    if (
        not re.fullmatch(r"[a-f0-9]{40}", commit)
        or image_platform not in candidate.PLATFORMS
    ):
        raise ValueError("Check the expected source revision and web image platform.")
    names = sorted(candidate.names(version))
    manifest = candidate.verify_signature(folder, signers, identity)
    lines = manifest.decode("ascii").splitlines(keepends=True)
    if len(lines) != len(names):
        raise ValueError("Unexpected signed release file list.")
    hashes = {}
    for line, name in zip(lines, names, strict=True):
        if line[64:] != f"  {name}\n" or not HASH.fullmatch(line[:64]):
            raise ValueError("Unexpected file or checksum in the signed release.")
        hashes[name] = line[:64]
    record = read_file(folder / "candidate.json")
    if digest(record) != hashes["candidate.json"]:
        raise ValueError("The candidate record differs from the signed release.")
    release = json.loads(record)
    if (
        release["format"] != 3
        or release["version"] != version
        or release["commit"] != commit
        or release["platform"] != image_platform
    ):
        raise ValueError(
            "Expected the approved format 3 candidate and source revision."
        )
    materials = {name: digest(read_file(folder / name)) for name in MATERIALS}
    if release["buyerMaterials"] != materials:
        raise ValueError(
            "Buyer requirements or notice supplements differ from the signed release."
        )
    return hashes[distribution(version)[0]], digest(manifest), materials


def records(folder, version, commit, image_platform, signers, identity, target):
    if not TARGET.fullmatch(target):
        raise ValueError("Use an explicit OS, architecture and CPython minor version.")
    expected, release_hash, materials = signed_inputs(
        folder, version, commit, image_platform, signers, identity
    )
    rows, files = reconcile(
        folder / "wheels", version, expected, read_file(folder / "buyer.lock")
    )
    inventory = {
        "format": 1,
        "version": version,
        "commit": commit,
        "imagePlatform": image_platform,
        "target": target,
        "releaseManifestSha256": release_hash,
        "wheels": rows,
        "materials": {
            **materials,
            **{name: digest(data) for name, data in files.items()},
        },
        "scope": "Exact files for independent review. This inventory does not grant release or licence approval.",
    }
    files["inventory.json"] = (
        json.dumps(inventory, sort_keys=True, indent=2) + "\n"
    ).encode()
    return rows, files


def prepare(source, dependencies, output, target, **trust):
    if output.exists() or output.is_symlink():
        raise ValueError("Use a new kit directory.")
    candidate.verify(
        source,
        trust["version"],
        trust["commit"],
        trust["image_platform"],
        trust["signers"],
        trust["identity"],
    )
    materials = buyer_materials(lambda name: (candidate.ROOT / name).read_bytes())
    wheels = wheel_set(dependencies, set(pinned_artifacts(materials["buyer.lock"])))
    project, _ = distribution(trust["version"])
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "buyer"
        stage.mkdir(mode=0o700)
        (stage / "wheels").mkdir()
        for name in RELEASE_FILES:
            (stage / name).write_bytes(read_file(source / name))
        for name, data in materials.items():
            (stage / name).write_bytes(data)
        for wheel in [*wheels.values(), source / project]:
            (stage / "wheels" / wheel.name).write_bytes(
                read_file(wheel, 64 * 1024 * 1024)
            )
        rows, files = records(stage, target=target, **trust)
        for name, data in files.items():
            (stage / name).write_bytes(data)
        stage.rename(output)
    return {
        "target": target,
        "wheels": len(rows),
        "inventorySha256": digest(files["inventory.json"]),
    }


def check_resolution(
    folder: Path, rows: list[dict], *, before_install: bool = False
) -> None:
    """Reject incompatible ABI tags and incomplete dependencies without installing."""
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "plan.json"
        # Exclude user configuration, package caches and remote indexes. The
        # hash-reconciled wheel metadata also excludes direct references.
        env = {k: v for k, v in os.environ.items() if not k.startswith("PIP_")}
        env["PIP_CONFIG_FILE"] = os.devnull
        command = [
            sys.executable,
            "-I",
            "-m",
            "pip",
            "--disable-pip-version-check",
            "--no-input",
            "--no-cache-dir",
            "install",
            "--dry-run",
            # Pre-install checks must account for packages pip would keep.
            "--require-virtualenv" if before_install else "--ignore-installed",
            "--no-index",
            "--only-binary=:all:",
            "--require-hashes",
            "--find-links",
            str(folder / "wheels"),
            "-r",
            str(folder / "install.lock"),
            "--report",
            str(report),
        ]
        result = subprocess.run(
            command, cwd=tmp, env=env, capture_output=True, check=False, timeout=120
        )
        if result.returncode:
            if b"No module named pip" in result.stderr:
                raise ValueError(
                    "Verify from a fresh CPython virtual environment with pip installed."
                )
            if before_install:
                raise ValueError(
                    "Check the new virtual environment, target, pip and lock before installing."
                )
            raise ValueError(
                "Offline pip could not resolve these wheels. Check the target, pip and lock."
            )
        plan = json.loads(read_file(report, MAX_TOTAL))
    expected = {row["name"]: row["sha256"] for row in rows}
    selected = {
        normalized(item["metadata"]["name"]): item["download_info"]["archive_info"][
            "hashes"
        ]["sha256"]
        for item in plan["install"]
    }
    if selected != expected or len(plan["install"]) != len(expected):
        if before_install:
            raise ValueError(
                "Pip would skip or change a selected wheel. Use a new virtual environment."
            )
        raise ValueError("Pip selected different wheels.")


def verify(folder, inventory_sha256, *, before_install=False, **trust):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Expected a buyer kit directory.")
    paths = list(folder.iterdir())
    if {p.name for p in paths} != FILES or any(
        p.is_symlink() or not (p.is_dir() if p.name == "wheels" else p.is_file())
        for p in paths
    ):
        raise ValueError("Provide the complete transfer, without extra files or links.")
    supplied = read_file(folder / "inventory.json")
    if digest(supplied) != inventory_sha256:
        raise ValueError("Check the independently approved inventory digest.")
    target = local_target()
    rows, files = records(folder, target=target, **trust)
    for name, data in files.items():
        if read_file(folder / name, MAX_TOTAL) != data:
            raise ValueError(f"{name} differs from the selected wheels or this target.")
    check_resolution(folder.resolve(), rows, before_install=before_install)
    return {
        "target": target,
        "wheels": len(rows),
        "inventorySha256": inventory_sha256,
        "offlineResolution": "matched",
        **({"installationPlan": "all wheels selected"} if before_install else {}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    build = commands.add_parser("prepare")
    build.add_argument(
        "--source", type=Path, required=True, help="Full private candidate directory."
    )
    build.add_argument(
        "--dependencies",
        type=Path,
        required=True,
        help="One downloaded wheel per dependency.",
    )
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--target", required=True, help="For example linux/arm64/cp314.")
    check = commands.add_parser("verify")
    check.add_argument("folder", type=Path)
    check.add_argument("--inventory-sha256", required=True)
    check.add_argument(
        "--before-install",
        action="store_true",
        help="Require a virtual environment where pip would install every selected wheel.",
    )
    for command in (build, check):
        command.add_argument("--version", required=True)
        command.add_argument("--commit", required=True)
        command.add_argument(
            "--image-platform", choices=candidate.PLATFORMS, required=True
        )
        command.add_argument("--signers", type=Path, required=True)
        command.add_argument("--identity", required=True)
    args = vars(parser.parse_args())
    operation = prepare if args.pop("action") == "prepare" else verify
    result = operation(**args)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
