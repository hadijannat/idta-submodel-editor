# SPDX-License-Identifier: MPL-2.0
"""Compare a signed Studio runtime with fresh Debian 13 indexes in a disposable checker."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tarfile
from datetime import UTC, datetime, timedelta
from email.parser import BytesHeaderParser
from pathlib import Path

import candidate
import debian_archive
from notice_sources import Sources
from runtime_inventory import DPKG

# This is trusted operator tooling. Never take the executable image from the kit.
CHECKER = "python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0"


def require_trixie(data: bytes) -> None:
    """Check the verified release file as data, never as shell commands."""
    for key, value in (
        ("ID", "debian"),
        ("VERSION_ID", "13"),
        ("VERSION_CODENAME", "trixie"),
    ):
        fields = re.findall("^" + key + r"=(.*)$", data.decode(), re.MULTILINE)
        if len(fields) != 1 or fields[0] not in {
            value,
            '"' + value + '"',
            "'" + value + "'",
        }:
            raise ValueError("This checker supports Debian 13 (trixie) only.")


def installed(database: bytes, signed: dict, arch: str) -> dict:
    packages = {}
    for stanza in database.split(b"\n\n"):
        if not stanza.strip():
            continue
        fields = BytesHeaderParser().parsebytes(stanza)
        if any(len(fields.get_all(k, [])) != 1 for k in ("Package", "Status")):
            raise ValueError("Malformed package status.")
        if fields["Status"] == "deinstall ok config-files":
            continue
        name = fields["Package"]
        if (
            fields["Status"] != "install ok installed"
            or any(len(fields.get_all(k, [])) != 1 for k in ("Version", "Architecture"))
            or name in packages
            or name not in signed
            or fields["Version"] != signed[name]["version"]
        ):
            raise ValueError("Inconsistent installed package record.")
        packages[name] = {
            "version": fields["Version"],
            "architecture": fields["Architecture"],
        }
    debian_archive.validate(packages, arch)
    if packages.keys() != signed.keys():
        raise ValueError("Incomplete installed package list.")
    return packages


def probe(packages: dict, arch: str) -> dict:
    debian_archive.validate(packages, arch)
    worker = Path(__file__).with_name("debian_archive.py").read_text()
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--pull=never",
            "--platform",
            f"linux/{arch}",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=350m",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=60",
            "--memory=768m",
            "--user",
            "65534:65534",
            "--entrypoint",
            "/usr/local/bin/python",
            CHECKER,
            "-I",
            "-S",
            "-B",
            "-c",
            worker,
        ],
        input=json.dumps(packages).encode(),
        check=True,
        capture_output=True,
        timeout=210,
    )
    return json.loads(result.stdout)


def summarize(packages: dict, result: dict, arch: str) -> dict:
    rows = result["packages"]
    now = datetime.now(UTC)
    when = datetime.fromisoformat(result["checked"])
    if (
        set(result) != {"architecture", "checked", "indexes", "packages"}
        or result["architecture"] != arch
        or set(result["indexes"]) != set(debian_archive.SUITES)
        or packages.keys() != rows.keys()
        or not now - timedelta(minutes=5) <= when <= now + timedelta(seconds=10)
    ):
        raise ValueError("Missing or stale comparison.")
    for suite, info in result["indexes"].items():
        if not re.fullmatch("[a-f0-9]{64}", info["inReleaseSha256"]):
            raise ValueError("Missing InRelease fingerprint.")
        if datetime.fromisoformat(info["published"]) > when + timedelta(seconds=10):
            raise ValueError("Inconsistent release timestamp.")
        if (
            suite != "trixie" or info["validUntil"] is not None
        ) and datetime.fromisoformat(info["validUntil"]) <= now:
            raise ValueError("Expired index.")
    counts = dict.fromkeys(("current", "upgrade", "ahead", "unlisted"), 0)
    for name, row in rows.items():
        state = row["status"]
        if (
            set(row) != {"version", "architecture", "available", "suites", "status"}
            or row["version"] != packages[name]["version"]
            or row["architecture"] != packages[name]["architecture"]
            or state not in counts
            or not isinstance(row["suites"], list)
            or not set(row["suites"]).issubset(debian_archive.SUITES)
            or (
                row["available"] is not None
                and not debian_archive.VERSION.fullmatch(row["available"])
            )
            or (not row["suites"]) != (state == "unlisted")
            or (row["available"] is None) != (state == "unlisted")
            or (row["available"] == row["version"]) != (state == "current")
        ):
            raise ValueError("Inconsistent comparison.")
        counts[state] += 1
    return {
        **result,
        "counts": counts,
        "status": "current" if counts["current"] == len(packages) else "hold",
    }


def review(
    folder: Path, version: str, commit: str, platform: str, signers: Path, identity: str
) -> dict:
    manifest = candidate.verify_signature(folder, signers, identity)
    receipt = candidate.verify(folder, version, commit, platform, signers, identity)
    if receipt["format"] < 2 or platform not in candidate.PLATFORMS:
        raise ValueError("A signed runtime inventory is required.")
    arch = platform.split("/")[1]
    image = folder / f"idta-submodel-editor-studio-{version}.oci.tar"
    sources = Sources.from_image(image, receipt["imageManifest"])
    signed = receipt["runtimeInventory"]["installedNotices"]["debianPackages"]
    require_trixie(sources.files["usr/lib/os-release"])
    database = sources.files[DPKG]
    packages = installed(database, signed, arch)
    result = summarize(packages, probe(packages, arch), arch)
    if manifest != candidate.checksums(folder, version):
        raise ValueError("The signed file set changed during comparison.")
    return {
        "format": 1,
        "scope": "Debian 13 main, updates and security package versions at one point in time. "
        "Excludes non-Debian components, reachability analysis and release approval.",
        "releaseApproved": False,
        "version": version,
        "commit": commit,
        "platform": platform,
        "indexDigest": receipt["indexDigest"],
        "manifest": receipt["imageManifest"],
        "signedFileListSHA256": hashlib.sha256(manifest).hexdigest(),
        "dpkgStatusSHA256": hashlib.sha256(database).hexdigest(),
        "checker": CHECKER,
        **result,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--platform", required=True, choices=candidate.PLATFORMS)
    parser.add_argument("--signers", type=Path, required=True)
    parser.add_argument("--identity", required=True)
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
            "Cannot verify the signed inventory or fresh Debian indexes. Check the trusted inputs, "
            "local checker image, clock and Debian connectivity.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(record, indent=2, sort_keys=True))
    return 0 if record["status"] == "current" else 1


if __name__ == "__main__":
    sys.exit(main())
