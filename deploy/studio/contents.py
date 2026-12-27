# SPDX-License-Identifier: MPL-2.0
"""Validate a private verifier distribution and its source without importing it."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import re
import subprocess
import tarfile
import tomllib
import zipfile
from collections.abc import Callable
from email.parser import BytesParser
from pathlib import Path

from runtime_inventory import SDK, SUPPLEMENTS, Inventory, lock_pins

LIBRARY = "backend/app/services/studio/"
SOURCE_FILES = {
    ".gitignore",
    "LICENSE.txt",
    "pyproject.toml",
    "VERSION",
    "docs/reference/offline-inspection.md",
}
NOTICES = (
    "frontend/public/studio-assets/project-notice.txt",
    "LICENSE.txt",
    "LICENSES/MIT.txt",
    "LICENSES/Apache-2.0.txt",
    "frontend/public/studio-assets/Inter-LICENSE.txt",
    LIBRARY + "resources/NOTICE.md",
)


def distribution(version: str) -> tuple[str, str]:
    prefix = "idta_smt-" + version.replace("-rc.", "rc")
    return prefix + "-py3-none-any.whl", prefix + ".tar.gz"


def _files(archive: tarfile.TarFile, prefix: str) -> dict[str, bytes]:
    result = {}
    for member in archive:
        path = member.name.removeprefix(prefix + "/")
        if member.isdir() and (member.name == prefix or path != member.name):
            continue
        if not member.isfile() or path == member.name or path in result or not path:
            raise ValueError("Unexpected or duplicate archive member.")
        result[path] = archive.extractfile(member).read()
    return result


def sources(archive: Path, root: Path, commit: str, version: str) -> dict[str, bytes]:
    """Compare every regular file with an independent export of the trusted commit."""
    prefix = "idta-submodel-editor-" + version
    raw = subprocess.check_output(
        ["git", "archive", "--format=tar", f"--prefix={prefix}/", commit],
        cwd=root,
        stderr=subprocess.PIPE,
        timeout=90,
    )
    with (
        tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as expected,
        tarfile.open(archive, mode="r:gz") as received,
    ):
        if received.pax_headers.get("comment") != commit:
            raise ValueError("Source archive revision mismatch.")
        files = _files(expected, prefix)
        if (
            _files(received, prefix) != files
            or files["VERSION"] != (version + "\n").encode()
        ):
            raise ValueError("Source archive differs from the trusted revision.")
    return files


def notices(files: dict[str, bytes]) -> bytes:
    return (
        b"\n\n".join(
            b"--- " + name.encode() + b" ---\n" + files[name] for name in NOTICES
        )
        + b"\n"
    )


def buyer_materials(read: Callable[[str], bytes]) -> dict[str, bytes]:
    """Files covered by the signed release for a separate offline wheel set."""
    lock = read("deploy/studio/buyer.lock")
    sdk = lock_pins(lock)[SDK]
    if not re.fullmatch(r"[0-9]+(?:[.][0-9]+)+", sdk):
        raise ValueError("Check the BaSyx wheel and its supplemental notices.")
    names = (
        "LICENSE.txt",
        "LICENSES/MIT.txt",
        "LICENSES/Apache-2.0.txt",
        LIBRARY + "resources/NOTICE.md",
        f"{SUPPLEMENTS}{SDK}/{sdk}/LICENSE",
        f"{SUPPLEMENTS}{SDK}/{sdk}/NOTICE",
    )
    text = b"\n\n".join(
        b"--- " + name.encode() + b" ---\n" + read(name) for name in names
    )
    return {"buyer.lock": lock, "buyer-notices.txt": text + b"\n"}


def _check_record(entries: dict[str, bytes], name: str):
    rows = list(csv.reader(io.StringIO(entries[name].decode())))
    if len(rows) != len(entries) or {row[0] for row in rows} != entries.keys():
        raise ValueError("Incomplete wheel RECORD.")
    for path, checksum, size in rows:
        encoded = (
            base64.urlsafe_b64encode(hashlib.sha256(entries[path]).digest())
            .decode()
            .rstrip("=")
        )
        expected = (
            ("", "") if path == name else ("sha256=" + encoded, str(len(entries[path])))
        )
        if (checksum, size) != expected:
            raise ValueError("Incorrect wheel RECORD entry.")


def dependency(text: str):
    """The verifier has only plain release requirements, no markers or direct URLs."""
    match = re.fullmatch(r"([a-zA-Z0-9._-]+)((?:(?:==|>=|<=|>|<)[0-9.]+,?)+)", text)
    if not match:
        raise ValueError(
            "Check a new requirement form before distributing the verifier."
        )
    return re.sub(r"[._-]+", "-", match[1]).lower(), sorted(match[2].split(","))


def verifier(folder: Path, version: str, source: dict[str, bytes]) -> dict:
    wheel, sdist = distribution(version)
    prefix = sdist.removesuffix(".tar.gz")
    info = prefix + ".dist-info/"
    project = tomllib.loads(source["pyproject.toml"].decode())
    rules = project["tool"]["hatch"]["build"]["only-include"]
    modules = {
        path: data
        for path, data in source.items()
        if path.startswith(LIBRARY)
        and any(path == rule or path.startswith(rule + "/") for rule in rules)
    }
    if (
        LIBRARY + "cli.py" not in modules
        or LIBRARY + "resources/guides/index.json" not in modules
    ):
        raise ValueError("Incomplete verifier source set.")
    with tarfile.open(folder / sdist, mode="r:gz") as archive:
        files = _files(archive, prefix)
        metadata = files.pop("PKG-INFO")
        if files != {**modules, **{path: source[path] for path in SOURCE_FILES}}:
            raise ValueError("Source distribution differs from the approved sources.")
    package = BytesParser().parsebytes(metadata)
    if (package["Name"], package["Version"], package["License-Expression"]) != (
        "idta-smt",
        version,
        "MPL-2.0",
    ):
        raise ValueError("Wrong verifier name, version or licence.")
    dependencies = sorted(
        dependency(line) for line in project["project"]["dependencies"]
    )
    installed = sorted(
        dependency(line) for line in package.get_all("Requires-Dist", [])
    )
    if (
        dependencies != installed
        or package["Requires-Python"] != project["project"]["requires-python"]
    ):
        raise ValueError("Verifier requirements differ from pyproject.toml.")
    with zipfile.ZipFile(folder / wheel) as archive:
        if len(set(archive.namelist())) != len(archive.namelist()):
            raise ValueError("Duplicate wheel paths.")
        items = {name: archive.read(name) for name in archive.namelist()}
    _check_record(items, info + "RECORD")
    items.pop(info + "RECORD")
    wheel_meta = BytesParser().parsebytes(items.pop(info + "WHEEL"))
    if wheel_meta["Tag"] != "py3-none-any" or wheel_meta["Root-Is-Purelib"] != "true":
        raise ValueError("Unexpected wheel platform.")
    if items != {
        **{
            "idta_smt/" + path.removeprefix(LIBRARY): data
            for path, data in modules.items()
        },
        info + "METADATA": metadata,
        info + "licenses/LICENSE.txt": source["LICENSE.txt"],
        info + "entry_points.txt": b"[console_scripts]\nidta-smt = idta_smt.cli:main\n",
    }:
        raise ValueError("Wheel does not reproduce the verifier sources and metadata.")
    return {
        "packageFiles": len(modules),
        "version": package["Version"],
        "requiresPython": package["Requires-Python"],
        "dependencies": sorted(package.get_all("Requires-Dist", [])),
    }


def check_service_access(member: tarfile.TarInfo) -> None:
    """Check the UID and GID required by the managed image without extracting it."""
    if not (member.isfile() or member.isdir()):
        raise ValueError("Unexpected application entry in the managed image.")
    # POSIX uses exactly one class. An owner lacking read access cannot
    # fall back to a more permissive group or other mode.
    shift = 6 if member.uid == 10001 else 3 if member.gid == 10001 else 0
    needed = 0o5 if member.isdir() else 0o4
    if (member.mode >> shift) & needed != needed:
        raise ValueError("Application content is inaccessible to the service account.")


def runtime_notices(
    oci: tarfile.TarFile, layers: list[dict], files: dict[str, bytes]
) -> tuple[bytes, dict]:
    """Compare the application source and collect notices from the same layer reads."""
    inventory = Inventory()
    expected = {
        "srv/VERSION": files["VERSION"],
        "srv/app/__init__.py": b"",
        "srv/app/routers/__init__.py": b"",
        "srv/app/services/__init__.py": b"",
        "srv/LICENSE.txt": files["LICENSE.txt"],
        "srv/studio/.studio-web": b"1",
        **{
            "srv/studio/" + f.removeprefix("frontend/public/"): files[f]
            for f in NOTICES
            if f.startswith("frontend/public/")
        },
        **{
            "srv/" + f.removeprefix("backend/"): data
            for f, data in files.items()
            if f.startswith(LIBRARY)
            or f
            in {
                "backend/app/config.py",
                "backend/app/studio_web.py",
                "backend/app/studio_identity.py",
                "backend/app/routers/studio.py",
            }
        },
    }
    received = {}
    notice = "srv/studio/studio-assets/dependencies.txt"
    for layer in layers:
        blob = "blobs/sha256/" + layer["digest"][7:]
        with (
            oci.extractfile(blob) as raw,
            tarfile.open(fileobj=raw, mode="r|*") as archive,
        ):
            for member in archive:
                inventory.observe(member, archive)
                if member.name != "srv" and not member.name.startswith("srv/"):
                    continue
                check_service_access(member)
                if Path(member.name).name.startswith(".wh."):
                    raise ValueError("Unexpected removal from the application layer.")
                if member.name not in expected and member.name != notice:
                    if not member.isdir() and member.name.startswith("srv/app/"):
                        raise ValueError("Untracked application file in the web image.")
                    continue
                if (
                    member.name in received
                    or not member.isfile()
                    or member.size > 16 * 1024 * 1024
                ):
                    raise ValueError("Unexpected Studio file in OCI image.")
                received[member.name] = archive.extractfile(member).read()
    dependencies = received.pop(notice, b"")
    if received != expected or not dependencies.strip():
        raise ValueError(
            "Studio files, frontend notices or profile marker do not match."
        )
    record, legal = inventory.report(files)
    return (
        dependencies + b"\n--- Installed runtime materials ---\n" + legal,
        record,
    )
