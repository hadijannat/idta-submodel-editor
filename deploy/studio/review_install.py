# SPDX-License-Identifier: MPL-2.0
"""Compare a signed Studio candidate with a local Docker store and optional workers."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import candidate

# Limit CLI output at the source. Never collect environment variables, labels
# beyond version and revision, mounts, logs, paths on the host or credentials.
IMAGE = {
    "id": ".Id",
    "digest": ".Descriptor.digest",
    "media": ".Descriptor.mediaType",
    "os": ".Os",
    "arch": ".Architecture",
    "user": ".Config.User",
    "directory": ".Config.WorkingDir",
    "entrypoint": '(index .Config "Entrypoint")',
    "command": ".Config.Cmd",
    "revision": '(index .Config.Labels "org.opencontainers.image.revision")',
    "version": '(index .Config.Labels "org.opencontainers.image.version")',
}
WORKER = {
    "id": ".Id",
    "image": ".Image",
    "reference": ".Config.Image",
    "manifest": ".ImageManifestDescriptor.digest",
    "user": ".Config.User",
    "directory": ".Config.WorkingDir",
    "entrypoint": ".Config.Entrypoint",
    "command": ".Config.Cmd",
    "status": ".State.Status",
    "privileged": ".HostConfig.Privileged",
    "readOnly": ".HostConfig.ReadonlyRootfs",
    "drop": ".HostConfig.CapDrop",
    "add": ".HostConfig.CapAdd",
    "options": ".HostConfig.SecurityOpt",
}
START = ("user", "directory", "entrypoint", "command")


def _unique(pairs: list) -> dict:
    item = dict(pairs)
    if len(item) != len(pairs):
        raise ValueError("Repeated inspection field.")
    return item


def _inspect(kind: str, target: str, platform: str | None = None) -> dict:
    fields = IMAGE if kind == "image" else WORKER
    template = (
        "{"
        + ",".join(
            f'"{name}":' + "{{json " + field + "}}" for name, field in fields.items()
        )
        + "}"
    )
    args = ["docker", kind, "inspect", "--format", template]
    if platform:
        args.extend(("--platform", platform))
    raw = subprocess.run(
        [*args, target], check=True, capture_output=True, timeout=20
    ).stdout
    if len(raw) > 65536:
        raise ValueError("Unexpected installation data.")
    item = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(item, dict) or item.keys() != fields.keys():
        raise ValueError("Incomplete installation data.")
    return item


def _images(receipt: dict) -> dict:
    index = receipt["indexDigest"]
    manifest = receipt["imageManifest"]
    platform = receipt["platform"]
    if (
        platform not in candidate.PLATFORMS
        or index == manifest
        or not all(re.fullmatch(r"sha256:[a-f0-9]{64}", s) for s in (index, manifest))
    ):
        raise ValueError("Expected separate OCI index and platform digests.")
    base = _inspect("image", index)
    selected = _inspect("image", index, platform)
    for image, digest, kind in (
        (base, index, "index"),
        (selected, manifest, "manifest"),
    ):
        if (
            image["id"] != digest
            or image["digest"] != digest
            or image["media"] != f"application/vnd.oci.image.{kind}.v1+json"
            or (image["os"], image["arch"]) != tuple(platform.split("/"))
            or image["version"] != receipt["version"]
            or image["revision"] != receipt["commit"]
            or image["user"] != "10001:10001"
            or not isinstance(image["command"], list)
            or not image["command"]
            or any(image[key] != base[key] for key in START)
        ):
            raise ValueError("The installed image does not match the signed candidate.")
    return {key: selected[key] for key in START}


def _worker(identity: str, receipt: dict, launch: dict) -> None:
    data = _inspect("container", identity)
    if (
        data["id"] != identity
        or data["image"] != receipt["indexDigest"]
        or data["reference"] != receipt["indexDigest"]
        or data["manifest"] != receipt["imageManifest"]
        or data["status"] != "running"
        or data["privileged"] is not False
        or data["readOnly"] is not True
        or data["add"] not in (None, [])
        or data["drop"] != ["ALL"]
        or not isinstance(data["options"], list)
        or "no-new-privileges" not in data["options"]
        or any(data[name] != value for name, value in launch.items())
    ):
        raise ValueError("A worker differs from the local deployment profile.")


def review(
    folder: Path,
    version: str,
    commit: str,
    platform: str,
    signers: Path,
    identity: str,
    worker: tuple[str, ...] | list[str] = (),
) -> dict:
    """Inspect only the signed image ID and the explicitly selected container IDs."""
    if (
        len(worker) > 32
        or len(set(worker)) != len(worker)
        or any(not re.fullmatch(r"[a-f0-9]{64}", entry) for entry in worker)
    ):
        raise ValueError("Provide up to 32 distinct full Docker worker IDs.")
    trusted = (folder, version, commit, platform, signers, identity)
    receipt = candidate.verify(*trusted)
    launch = _images(receipt)
    for entry in worker:
        _worker(entry, receipt, launch)
    if candidate.verify(*trusted) != receipt:
        raise ValueError("Candidate evidence changed during inspection.")
    return {
        "format": 1,
        "observedUTC": datetime.now(UTC).isoformat(timespec="seconds"),
        "scope": "image-and-workers" if worker else "image",
        "platform": platform,
        "version": version,
        "commit": commit,
        "indexDigest": receipt["indexDigest"],
        "imageManifest": receipt["imageManifest"],
        "checkedWorkers": len(worker),
        "releaseApproved": False,
        "limits": (
            "Point-in-time match in the selected Docker context. Trust the daemon independently. "
            "Review mounts, network policy, secrets, live traffic, health and recovery separately."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--platform", required=True, choices=candidate.PLATFORMS)
    parser.add_argument("--signers", type=Path, required=True)
    parser.add_argument("--identity", required=True)
    parser.add_argument(
        "--worker", action="append", default=[], help="Full local Docker container ID"
    )
    try:
        record = review(**vars(parser.parse_args()))
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        tarfile.TarError,
        subprocess.SubprocessError,
    ):
        print(
            "Cannot confirm this installation. Check the trusted inputs, Docker context, "
            "index and platform descriptors, and each selected worker before proceeding.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(record, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
