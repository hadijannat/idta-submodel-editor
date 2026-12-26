# SPDX-License-Identifier: MPL-2.0
"""Reconcile a target wheel set with the exact signed release and lock."""

from __future__ import annotations

import hashlib
import io
import itertools
import math
import re
import zipfile
from email.parser import BytesHeaderParser
from pathlib import Path

from contents import distribution
from runtime_inventory import MAX_FILE, MAX_TOTAL, SDK, is_notice, lock_pins, normalized

HASH = re.compile(r"[0-9a-f]{64}")
WHEEL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*\.whl")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_file(path: Path, maximum: int = MAX_FILE) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > maximum:
        raise ValueError("Expected a bounded, ordinary transfer file.")
    with path.open("rb") as file:
        data = file.read(maximum + 1)
    if not data or len(data) > maximum:
        raise ValueError("Empty or oversized transfer file.")
    return data


def pinned_artifacts(lock: bytes) -> dict[str, tuple[str, set[str]]]:
    """Only the project's exact pins, reviewed marker forms and SHA-256 lines."""
    pins = lock_pins(lock)
    values: dict[str, set[str]] = {name: set() for name in pins}
    package = None
    for raw in lock.decode().splitlines():
        if not raw or raw.lstrip().startswith("#"):
            continue
        if not raw.startswith(" "):
            package = normalized(raw.partition("==")[0])
            if not re.fullmatch(r"[a-z0-9-]+", package) or not re.fullmatch(
                r"[a-zA-Z0-9._+]+", pins[package]
            ):
                raise ValueError("Use simple, exact requirement pins.")
        else:
            value = raw.strip().removesuffix("\\").strip()
            match = re.fullmatch(r"--hash=sha256:([a-f0-9]{64})", value)
            if not match or not package:
                raise ValueError("Unrecognised wheel hash or requirement line.")
            values[package].add(match[1])
    if not all(values.values()) or "idta-smt" in pins:
        raise ValueError("Expected hashes for every independent dependency.")
    return {key: (version, values[key]) for key, version in pins.items()}


def wheel_set(folder: Path, expected: set[str]) -> dict[str, Path]:
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Provide a wheel directory, without links.")
    paths = {}
    for path in folder.iterdir():
        name = path.name
        parts = name.split("-")
        package = normalized(parts[0])
        if (
            not WHEEL.fullmatch(name)
            or len(parts) != 5
            or not all(parts)
            or path.is_symlink()
            or not path.is_file()
            or package not in expected
            or package in paths
        ):
            raise ValueError("Use exactly one wheel per expected distribution.")
        paths[package] = path
    if paths.keys() != expected:
        raise ValueError("A required wheel is missing.")
    return paths


def describe(
    raw: bytes, path: Path, package: str, version: str
) -> tuple[dict, list[bytes]]:
    """Only examine wheel metadata after the digest has been accepted."""
    prefix = "-".join(path.name.split("-")[:2]) + ".dist-info/"
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names):
            raise ValueError("Duplicate wheel entries.")
        metadata = prefix + "METADATA"
        if metadata not in names or archive.getinfo(metadata).file_size > MAX_FILE:
            raise ValueError("Expected one bounded wheel metadata record.")
        record = BytesHeaderParser().parsebytes(archive.read(metadata))
        wheel = prefix + "WHEEL"
        parts = [part.split(".") for part in path.stem.split("-")[2:]]
        if (
            wheel not in names
            or archive.getinfo(wheel).file_size > 64 * 1024
            or math.prod(map(len, parts)) > 128
        ):
            raise ValueError("Check the wheel tag record.")
        declared = (
            BytesHeaderParser().parsebytes(archive.read(wheel)).get_all("Tag", [])
        )
        if set(declared) != {"-".join(group) for group in itertools.product(*parts)}:
            raise ValueError("Wheel filename tags and embedded tags differ.")
        if (
            len(record.get_all("Name", [])) != 1
            or normalized(record["Name"]) != package
            or record.get_all("Version", []) != [version]
            or any(
                "@" in requirement
                for requirement in record.get_all("Requires-Dist", [])
            )
        ):
            raise ValueError("Unexpected wheel identity or direct dependency URL.")
        files = {}
        notices = []
        total = 0
        for name in sorted(names):
            if not name.startswith(prefix) or not is_notice(name[len(prefix) :]):
                continue
            info = archive.getinfo(name)
            if info.is_dir():
                continue
            total += info.file_size
            if info.file_size > MAX_FILE or total > MAX_TOTAL:
                raise ValueError("Oversized wheel notice.")
            content = archive.read(name)
            if not content.strip():
                raise ValueError("Empty wheel notice.")
            files[name] = digest(content)
            notices.append(f"--- {path.name} / {name} ---\n".encode() + content)
        if not files and package != SDK:
            raise ValueError(f"No bundled notice for {package}. Review this release.")
        return {
            "name": package,
            "version": version,
            "filename": path.name,
            "size": len(raw),
            "sha256": digest(raw),
            "declaredExpression": record.get("License-Expression"),
            "noticeHashes": files,
            "supplement": "buyer-notices.txt" if package == SDK else None,
        }, notices


def reconcile(folder: Path, version: str, release_hash: str, lock: bytes):
    project, _ = distribution(version)
    expected = pinned_artifacts(lock)
    expected["idta-smt"] = (version, {release_hash})
    paths = wheel_set(folder, set(expected))
    if paths["idta-smt"].name != project:
        raise ValueError("Expected the approved verifier filename.")
    rows = []
    notices = []
    instructions = []
    for package, path in sorted(paths.items()):
        pin, hashes = expected[package]
        raw = read_file(path, 64 * 1024 * 1024)
        sha = digest(raw)
        if sha not in hashes or path.name.split("-")[1] != pin.replace("-rc.", "rc"):
            raise ValueError(f"Unapproved version or artifact for {package}.")
        row, legal = describe(raw, path, package, pin)
        rows.append(row)
        notices.extend(legal)
        instructions.append(f"{package}=={pin} --hash=sha256:{sha}\n")
    notice_text = b"\n\n".join(notices) + b"\n"
    if len(notice_text) > MAX_TOTAL:
        raise ValueError("Review the wheel notice inventory.")
    return rows, {
        "install.lock": "".join(instructions).encode(),
        "wheel-notices.txt": notice_text,
    }
