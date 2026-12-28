# SPDX-License-Identifier: MPL-2.0
"""Read the limited runtime evidence needed to review a verified Studio candidate."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import re
import tarfile
from dataclasses import dataclass
from email.parser import BytesHeaderParser
from pathlib import Path, PurePosixPath

from runtime_inventory import DPKG, MAX_FILE, MAX_TOTAL, SITE, Inventory, normalized

AUDIT = "sboms/auditwheel.cdx.json"
_BINARY = re.compile(
    re.escape(SITE) + r"pillow\.libs/libXau-[A-Fa-f0-9]+\.so(?:\.\d+)*"
)
_EXTRA = re.compile(
    re.escape(SITE) + r"[^/]+\.dist-info/(RECORD|sboms/auditwheel\.cdx\.json)"
)
_INTERPRETER = re.compile(
    r"usr/local/(?:bin/python3\.\d+|lib/libpython3\.\d+\.so\.\d+\.\d+)"
)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def unique(rows, label: str):
    found = list(rows)
    if len(found) != 1:
        raise ValueError(f"Expected exactly one {label}.")
    return found[0]


@dataclass(frozen=True)
class Artifact:
    size: int
    digest: str

    def record(self, path: str) -> dict:
        return {"path": path, "bytes": self.size, "sha256": self.digest}


class Sources:
    """Collect metadata without unpacking or executing a file from the image."""

    def __init__(self) -> None:
        self.inventory = Inventory()
        self.files: dict[str, bytes] = self.inventory.files
        self.extra = 0
        self.binaries: dict[str, Artifact] = {}

    def observe(self, member: tarfile.TarInfo, archive: tarfile.TarFile) -> None:
        self.inventory.observe(member, archive)
        name = member.name
        if _EXTRA.fullmatch(name) or name == "usr/lib/os-release":
            self.extra += member.size
            if (
                name in self.files
                or not member.isfile()
                or not 0 < member.size <= MAX_FILE
                or self.extra > MAX_TOTAL
            ):
                raise ValueError("Invalid review metadata in the runtime image.")
            self.files[name] = archive.extractfile(member).read()
        if _BINARY.fullmatch(name) or _INTERPRETER.fullmatch(name):
            if (
                name in self.binaries
                or not member.isfile()
                or not 0 < member.size <= 128 * 1024**2
            ):
                raise ValueError("Expected one regular file per runtime binary.")
            with archive.extractfile(member) as file:
                self.binaries[name] = Artifact(
                    member.size, hashlib.file_digest(file, "sha256").hexdigest()
                )

    @classmethod
    def from_image(cls, image: Path, manifest: str) -> Sources:
        if not re.fullmatch("sha256:[0-9a-f]{64}", manifest):
            raise ValueError("Expected the verified runtime manifest digest.")
        result = cls()
        with tarfile.open(image, mode="r:") as oci:
            raw = oci.extractfile("blobs/sha256/" + manifest[7:]).read()
            if "sha256:" + sha(raw) != manifest:
                raise ValueError("Runtime manifest differs from the verified receipt.")
            for layer in json.loads(raw)["layers"]:
                if not re.fullmatch("sha256:[0-9a-f]{64}", layer["digest"]):
                    raise ValueError("Invalid image layer descriptor.")
                with (
                    oci.extractfile("blobs/sha256/" + layer["digest"][7:]) as part,
                    tarfile.open(fileobj=part, mode="r|*") as archive,
                ):
                    for member in archive:
                        result.observe(member, archive)
        return result

    def artifact(self, name: str) -> Artifact:
        if name in self.binaries:
            return self.binaries[name]
        data = self.files.get(name)
        if not data:
            raise ValueError(f"No runtime evidence for {name}.")
        return Artifact(len(data), sha(data))

    def wheel(self, name: str, version: str) -> tuple[str, dict]:
        matches = []
        for path, data in self.files.items():
            if not path.startswith(SITE) or not path.endswith(".dist-info/METADATA"):
                continue
            fields = BytesHeaderParser().parsebytes(data)
            if normalized(fields["Name"]) == name and fields["Version"] == version:
                matches.append((path.removesuffix("METADATA"), fields))
        prefix, meta = unique(matches, f"installed {name} wheel version")
        return prefix, {
            "metadata": self.artifact(prefix + "METADATA").record(prefix + "METADATA"),
            "licenseExpression": meta["License-Expression"],
            "licenseClassifiers": [
                x for x in meta.get_all("Classifier", []) if x.startswith("License ::")
            ],
            "licenseFiles": meta.get_all("License-File", []),
        }

    def check_record(self, prefix: str, paths: list[str]) -> list[dict]:
        """Match every selected file to its exact installed wheel RECORD entry."""
        data = self.files.get(prefix + "RECORD")
        if not data:
            raise ValueError("Missing installed wheel RECORD.")
        entries = {}
        for row in csv.reader(io.StringIO(data.decode("utf-8")), strict=True):
            if len(row) != 3 or not row[0] or row[0] in entries:
                raise ValueError("Malformed or repeated path in the installed RECORD.")
            entries[row[0]] = row[1:]
        matched = []
        for name in paths:
            record_key = name.removeprefix(SITE)
            if not name.startswith(SITE) or ".." in PurePosixPath(record_key).parts:
                raise ValueError("Expected an installed wheel path.")
            item = self.artifact(name)
            digest = (
                base64.urlsafe_b64encode(bytes.fromhex(item.digest))
                .rstrip(b"=")
                .decode()
            )
            if entries.get(record_key) != ["sha256=" + digest, str(item.size)]:
                raise ValueError(
                    f"Installed file differs from its wheel RECORD: {name}"
                )
            matched.append(item.record(name))
        return matched

    def debian(self, name: str, version: str) -> dict:
        records = (
            BytesHeaderParser().parsebytes(b) for b in self.files[DPKG].split(b"\n\n")
        )
        entry = unique(
            (
                r
                for r in records
                if r["Package"] == name and r["Status"] == "install ok installed"
            ),
            f"installed Debian package {name}",
        )
        if entry["Version"] != version or not entry["Architecture"]:
            raise ValueError("Debian installed version differs from the scanner entry.")
        return {
            "architecture": entry["Architecture"],
            "source": entry.get("Source", name),
            "documentationDirectory": self.inventory.aliases.get(name, name),
        }

    def notice(self, name: str, expected: str, combined: bytes) -> dict:
        """Show the exact line range of the shipped notice, preserving its bytes."""
        item = self.artifact(name)
        if item.digest != expected:
            raise ValueError("Notice checksum differs from the runtime inventory.")
        marker = b"\n--- " + name.encode("utf-8") + b" ---\n"
        if combined.count(marker) != 1:
            raise ValueError("Missing or repeated runtime notice heading.")
        start = combined.index(marker) + len(marker)
        data = self.files[name]
        if combined[start : start + item.size + 1] != data + b"\n":
            raise ValueError("Combined notice differs from the installed notice.")
        first = combined.count(b"\n", 0, start) + 1
        return {
            **item.record(name),
            "firstLine": first,
            "lastLine": first + data.rstrip(b"\n").count(b"\n"),
        }
