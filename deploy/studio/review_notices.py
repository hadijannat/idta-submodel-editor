# SPDX-License-Identifier: MPL-2.0
"""Trace unresolved SPDX entries to verified files. This command grants no release approval."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import tarfile
from pathlib import Path
from urllib.parse import unquote

import candidate
from notice_sources import AUDIT, Sources, sha, unique
from runtime_inventory import DPKG, PYTHON, SDK, SITE, normalized


def package_url(pkg: dict) -> str:
    return unique(
        (
            x["referenceLocator"]
            for x in pkg.get("externalRefs", [])
            if x["referenceType"] == "purl"
        ),
        "package URL",
    )


class Evidence:
    def __init__(self, spdx: dict, sources: Sources, inventory: dict, combined: bytes):
        self.spdx = spdx
        self.sources = sources
        self.inventory = inventory
        self.packages = self.index(spdx["packages"])
        self.files = self.index(spdx["files"])
        self.links = {
            (r["spdxElementId"], r["relationshipType"], r["relatedSpdxElement"])
            for r in spdx["relationships"]
        }
        self.notices = {
            name: sources.notice(name, digest, combined)
            for name, digest in inventory["sha256"].items()
        }

    @staticmethod
    def index(rows: list) -> dict:
        entries = {item["SPDXID"]: item for item in rows}
        if len(entries) != len(rows):
            raise ValueError("Repeated SPDX identifier.")
        return entries

    def scanner_file(self, pkg: dict, name: str) -> dict:
        entry = unique(
            (
                item
                for key, item in self.files.items()
                if item["fileName"] == name
                and (pkg["SPDXID"], "OTHER", key) in self.links
            ),
            "scanner file link",
        )
        digest = unique(
            (
                v["checksumValue"]
                for v in entry["checksums"]
                if v["algorithm"] == "SHA256"
            ),
            "scanner SHA-256",
        )
        actual = self.sources.artifact(name)
        if actual.digest != digest:
            raise ValueError("Installed file differs from its scanner digest.")
        return {**actual.record(name), "fileId": entry["SPDXID"]}

    def auditwheel(self, pkg: dict, prefix: str, version: str) -> tuple[dict, dict]:
        name = prefix + AUDIT
        file = self.scanner_file(pkg, name)
        bom = json.loads(self.sources.files[name])
        owner = bom["metadata"]["component"]
        url = package_url(pkg)
        if (
            bom["bomFormat"] != "CycloneDX"
            or owner["purl"] != url
            or owner["name"] != "pillow"
            or owner["version"] != version
            or url.partition("?")[0] != f"pkg:pypi/pillow@{version}"
        ):
            raise ValueError("The auditwheel SBOM belongs to a different distribution.")
        # Some auditwheel CycloneDX 1.4 files repeat the owner in components.
        # An exact echo identifies one owner. A conflicting reuse is ambiguous.
        components = {c["bom-ref"]: c for c in bom["components"]}
        if (
            len(components) != len(bom["components"])
            or not owner["bom-ref"]
            or not all(components)
            or components.get(owner["bom-ref"], owner) != owner
        ):
            raise ValueError("Require unambiguous CycloneDX component references.")
        return bom, file

    def embedded_xau(self, pkg: dict, paths: list[str]) -> dict:
        """Prove the two SBOM edges and wheel ownership without guessing a licence."""
        owner = unique(
            (
                parent
                for key, parent in self.packages.items()
                if (pkg["SPDXID"], "DEPENDENCY_OF", key) in self.links
                and normalized(parent["name"]) == "pillow"
            ),
            "Pillow dependency parent",
        )
        version = owner["versionInfo"]
        self.check_installed("webDistributions", "pillow", version, paths)
        prefix, _ = self.sources.wheel("pillow", version)
        bom, file = self.auditwheel(owner, prefix, version)
        self.scanner_file(pkg, prefix + AUDIT)
        component = unique(
            (
                part
                for part in bom["components"]
                if part.get("purl") == package_url(pkg)
                and part["name"] == pkg["name"]
                and part["version"] == pkg["versionInfo"]
            ),
            "libXau component in the wheel",
        )
        root = bom["metadata"]["component"]["bom-ref"]
        parent = unique(
            (r for r in bom["dependencies"] if r["ref"] == root),
            "wheel dependency list",
        )
        if component["bom-ref"] not in parent.get("dependsOn", []):
            raise ValueError("No direct wheel dependency on the libXau component.")
        library = unique(
            (
                n
                for n in self.sources.binaries
                if n.startswith(SITE + "pillow.libs/libXau-")
            ),
            "bundled libXau library",
        )
        notice = unique(paths, "Pillow notice")
        text = self.sources.files[notice]
        section = b"\nXAU\n"
        if text.count(section) != 1:
            raise ValueError("Missing or repeated XAU heading in the supplied notice.")
        return {
            "category": "embedded-library",
            "parentId": owner["SPDXID"],
            "wheelPackageUrl": package_url(owner),
            "auditwheel": file,
            "componentRef": component["bom-ref"],
            "xauHeadingLine": self.notices[notice]["firstLine"]
            + text.count(b"\n", 0, text.index(section))
            + 1,
            "recordVerified": self.sources.check_record(
                prefix, [prefix + AUDIT, library, notice]
            ),
            "review": "Check the embedded library and the XAU notice separately from Pillow. Use RECORD to verify bytes. The component reference identifies the dependency.",
        }

    def check_installed(
        self, group: str, name: str, version: str, paths: list[str]
    ) -> None:
        record = self.inventory[group][name]
        if record["version"] != version or not paths or record["files"] != paths:
            raise ValueError(
                "The installed package or its notice paths differ from the receipt."
            )

    def wheel(self, pkg: dict, paths: list[str]) -> dict:
        name, version = pkg["name"], pkg["versionInfo"]
        self.check_installed("webDistributions", name, version, paths)
        prefix, metadata = self.sources.wheel(name, version)
        required = [prefix + "METADATA", *[n for n in paths if n.startswith(prefix)]]
        if name != SDK and len(required) != len(paths) + 1:
            raise ValueError("Unexpected notice outside the distribution.")
        if name == SDK and not {
            f"srv/third-party/{SDK}/{version}/{n}" for n in ("LICENSE", "NOTICE")
        }.issubset(paths):
            raise ValueError("The SDK needs both versioned source notices.")
        if package_url(pkg).partition("?")[0] != f"pkg:pypi/{name}@{version}":
            raise ValueError("Wheel package URL mismatch.")
        if name == "pillow" and "?file_name=" in package_url(pkg):
            _, file = self.auditwheel(pkg, prefix, version)
            metadata["auditwheel"] = file
            required.append(prefix + AUDIT)
        else:
            for path in (prefix + "METADATA", prefix + "RECORD"):
                self.scanner_file(pkg, path)
        peers = [
            {"id": other["SPDXID"], "declared": other.get("licenseDeclared")}
            for other in self.packages.values()
            if other["SPDXID"] != pkg["SPDXID"]
            and normalized(other["name"]) == name
            and other.get("versionInfo") == version
        ]
        return {
            "category": "python-wheel",
            **metadata,
            "recordVerified": self.sources.check_record(prefix, required),
            "otherEntriesForThisVersion": peers,
            "review": "Check the versioned source supplement and upstream terms."
            if name == SDK
            else "Check the wheel metadata, shipped texts and bundled dependencies independently.",
        }

    def trace(self, pointer: dict) -> dict:
        pkg = self.packages[pointer["id"]]
        name, version, paths = pointer["name"], pointer["version"], pointer["files"]
        if pkg["name"] != name or pkg.get("versionInfo") != version:
            raise ValueError("The review pointer identifies a different package.")
        if pkg["SPDXID"] == "SPDXRef-DocumentRoot-Directory-sbom" and name == "sbom":
            if (
                paths
                or (self.spdx["SPDXID"], "DESCRIBES", pkg["SPDXID"]) not in self.links
            ):
                raise ValueError("No document root relationship.")
            return {
                "category": "document-root",
                "review": "Confirm the scanner's document grouping. This entry names no installed notice.",
            }
        if name == "libXau":
            return self.embedded_xau(pkg, paths)
        if name in self.inventory["webDistributions"]:
            return self.wheel(pkg, paths)
        if name in self.inventory["debianPackages"]:
            self.check_installed("debianPackages", name, version, paths)
            info = self.sources.debian(name, version)
            expected = f"usr/share/doc/{info['documentationDirectory']}/copyright"
            if (
                paths != [expected]
                or unquote(package_url(pkg).partition("?")[0])
                != f"pkg:deb/debian/{name}@{version}"
            ):
                raise ValueError("Debian package URL or documentation path mismatch.")
            return {
                "category": "debian",
                **info,
                "scannerFiles": [self.scanner_file(pkg, f) for f in (DPKG, expected)],
                "review": "Review the Debian copyright file, exceptions and any applicable source delivery terms.",
            }
        if name == "python":
            if paths != [PYTHON] or package_url(pkg) != f"pkg:generic/python@{version}":
                raise ValueError("Interpreter identity or notice path mismatch.")
            series = ".".join(version.split(".")[:2])
            return {
                "category": "interpreter",
                "scannerFiles": [
                    self.scanner_file(pkg, f)
                    for f in (
                        f"usr/local/bin/python{series}",
                        f"usr/local/lib/libpython{series}.so.1.0",
                    )
                ],
                "review": "Check the interpreter notice, included components and base image separately.",
            }
        return {
            "category": "unmapped",
            "review": "Locate the component, applicable terms and matching files before release.",
        }

    def report(self, pointers: list[dict]) -> list[dict]:
        pending = {
            key
            for key, row in self.packages.items()
            if row.get("licenseDeclared") in (None, "NOASSERTION", "NONE")
        }
        if len(pointers) != len(pending) or {p["id"] for p in pointers} != pending:
            raise ValueError(
                "Review pointers do not cover the unresolved SPDX entries exactly once."
            )
        rows = []
        for pointer in pointers:
            package = self.packages[pointer["id"]]
            traced = self.trace(pointer)
            rows.append(
                {
                    "id": pointer["id"],
                    "name": pointer["name"],
                    "version": pointer["version"],
                    "scannerDeclared": package.get("licenseDeclared"),
                    "scannerConcluded": package.get("licenseConcluded"),
                    "notices": [self.notices[path] for path in pointer["files"]],
                    **traced,
                }
            )
        return rows


def review(
    folder: Path, version: str, commit: str, platform: str, signers: Path, identity: str
) -> dict:
    manifest = candidate.verify_signature(folder, signers, identity)
    receipt = candidate.verify(folder, version, commit, platform, signers, identity)
    if receipt["format"] < 2:
        raise ValueError("This review needs a signed runtime inventory.")
    records = receipt["runtimeInventory"]
    stem = f"idta-submodel-editor-studio-{version}"
    raw = (folder / f"{stem}.spdx.json").read_bytes()
    notices = (folder / "NOTICES.txt").read_bytes()
    sources = Sources.from_image(folder / f"{stem}.oci.tar", receipt["imageManifest"])
    evidence = Evidence(json.loads(raw), sources, records["installedNotices"], notices)
    rows = evidence.report(records["reviewPointers"])
    if manifest != candidate.checksums(folder, version):
        raise ValueError("The verified file set changed during review.")
    return {
        "format": 1,
        "scope": "Technical evidence for human review. Excludes an assessment of distribution rights, legal obligations and release authority.",
        "version": version,
        "commit": commit,
        "platform": platform,
        "indexDigest": receipt["indexDigest"],
        "manifest": receipt["imageManifest"],
        "signedFileListSHA256": sha(manifest),
        "spdxSHA256": sha(raw),
        "noticesSHA256": sha(notices),
        "spdxPackages": len(evidence.packages),
        "matchedNotices": len(evidence.notices),
        "unresolved": len(rows),
        "unmapped": sum(r["category"] == "unmapped" for r in rows),
        "releaseApproved": False,
        "records": rows,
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
        csv.Error,
        subprocess.SubprocessError,
    ) as exc:
        print(f"Cannot verify the review evidence: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(record, indent=2, sort_keys=True))
    return 1 if record["unmapped"] else 0


if __name__ == "__main__":
    sys.exit(main())
