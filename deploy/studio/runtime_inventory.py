# SPDX-License-Identifier: MPL-2.0
"""Reconstruct the controlled image's notice inventory without executing it."""

from __future__ import annotations

import hashlib
import re
import tarfile
from email.parser import BytesHeaderParser
from pathlib import PurePosixPath

SITE = "opt/web/lib/python3.14/site-packages/"
PYTHON = "usr/local/lib/python3.14/LICENSE.txt"
DOCS = "usr/share/doc/"
COMMON = "usr/share/common-licenses/"
DPKG = "var/lib/dpkg/status"
SUPPLEMENTS = "deploy/studio/third-party/"
EXTRA = "srv/third-party/"
SDK = "basyx-python-sdk"
MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024
_DIST = re.compile(re.escape(SITE) + r"([^/]+\.dist-info)/(.*)")
_LEGAL = re.compile(
    r"licenses/.+|(?:licen[cs]e|notice|copyright|copying)(?:[._-].*)?", re.IGNORECASE
)


def is_notice(member: str) -> bool:
    return _LEGAL.fullmatch(member) is not None


def normalized(name: str) -> str:
    return re.sub("[-_.]+", "-", name).lower()


def lock_pins(lock: bytes) -> dict[str, str]:
    """The Studio and buyer locks target CPython. Only two PyPy exclusions are used."""
    result = {}
    for raw in lock.decode().splitlines():
        if not raw or raw.startswith(("#", " ")):
            continue
        entry, _, marker = raw.removesuffix("\\").strip().partition(" ; ")
        name, sep, version = entry.partition("==")
        if (
            not sep
            or not version
            or marker
            not in (
                "",
                "platform_python_implementation != 'PyPy'",
                "implementation_name != 'PyPy' and platform_python_implementation != 'PyPy'",
            )
        ):
            raise ValueError(f"Review this web requirement before packaging: {name}")
        key = normalized(name)
        if key in result:
            raise ValueError(f"Repeated web requirement: {name}")
        result[key] = version
    if not result:
        raise ValueError("Missing web dependencies.")
    return result


class Inventory:
    """Collect just metadata and distribution notices from the pinned layer layout."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.aliases: dict[str, str] = {}
        self.total = 0

    def observe(self, member: tarfile.TarInfo, archive: tarfile.TarFile) -> None:
        name = member.name
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != name:
            raise ValueError("Unexpected OCI path in the web build.")
        if path.name.startswith(".wh."):
            # Pip whiteouts in the base runtime are outside the reviewed trees.
            target = str(path.with_name(path.name[4:])) if len(path.name) > 4 else ""
            for root in (SITE, DOCS, COMMON, PYTHON, DPKG, EXTRA):
                if (
                    name.startswith(root)
                    or root.rstrip("/") == target
                    or root.startswith(target + "/")
                    or (
                        path.name == ".wh..wh..opq"
                        and PurePosixPath(root).is_relative_to(path.parent)
                    )
                ):
                    raise ValueError(
                        "Unexpected deletion in the runtime notice inventory."
                    )
            return
        if member.isdir():
            return
        if path.parent.as_posix() == DOCS.rstrip("/") and member.issym():
            if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", member.linkname):
                raise ValueError("Unexpected Debian notice target.")
            self.aliases[path.name] = member.linkname
            return
        dist = _DIST.fullmatch(name)
        if not (
            name in {PYTHON, DPKG}
            or name.startswith(EXTRA)
            or (name.startswith(COMMON) and not member.issym())
            or (name.startswith(DOCS) and path.name == "copyright")
            or (dist and (dist[2] == "METADATA" or is_notice(dist[2])))
        ):
            return
        self.total += member.size
        if (
            not member.isfile()
            or member.size > MAX_FILE
            or self.total > MAX_TOTAL
            or (name != DPKG and name in self.files)
        ):
            raise ValueError("Unexpected file in the runtime notice inventory.")
        data = archive.extractfile(member).read()
        if not data.strip():
            raise ValueError(f"Empty runtime notice or metadata: {name}")
        self.files[name] = data

    def _python(self, source: dict[str, bytes]) -> dict[str, dict]:
        expected = lock_pins(source["deploy/studio/requirements.lock"])
        installed: dict[str, dict] = {}
        for file in sorted(self.files):
            m = _DIST.fullmatch(file)
            if not m or m[2] != "METADATA":
                continue
            fields = BytesHeaderParser().parsebytes(self.files[file])
            name = normalized(fields.get("Name", ""))
            version = fields.get("Version")
            if name in installed or name not in expected or expected[name] != version:
                raise ValueError(f"Unexpected installed Python distribution: {name}")
            prefix = SITE + m[1] + "/"
            docs = sorted(f for f in self.files if f.startswith(prefix) and f != file)
            if name == SDK:
                for short in ("LICENSE", "NOTICE"):
                    suffix = f"{name}/{version}/{short}"
                    original = source.get(SUPPLEMENTS + suffix)
                    if not original or self.files.get(EXTRA + suffix) != original:
                        raise ValueError(f"Check the SDK supplement: {suffix}")
                    docs.append(EXTRA + suffix)
            if not docs:
                raise ValueError(f"No notice supplied for {name} {version}.")
            installed[name] = {"version": version, "files": docs}
        if installed.keys() != expected.keys():
            raise ValueError("Installed distributions differ from the managed lock.")
        return installed

    def _debian(self) -> dict[str, dict]:
        packages = {}
        for stanza in self.files[DPKG].split(b"\n\n"):
            fields = BytesHeaderParser().parsebytes(stanza)
            if fields.get("Status") != "install ok installed":
                continue
            name = fields["Package"]
            path = DOCS + self.aliases.get(name, name) + "/copyright"
            if path not in self.files or name in packages or not fields.get("Version"):
                raise ValueError(f"Review Debian notices for {name}.")
            packages[name] = {"version": fields["Version"], "files": [path]}
        if not packages:
            raise ValueError("Missing Debian installation records.")
        return packages

    def report(self, source: dict[str, bytes]) -> tuple[dict, bytes]:
        if PYTHON not in self.files or DPKG not in self.files:
            raise ValueError("Missing OS or Python runtime metadata.")
        web = self._python(source)
        debian = self._debian()
        documents = {PYTHON, *(p for p in self.files if p.startswith(COMMON))}
        for item in [*web.values(), *debian.values()]:
            documents.update(item["files"])
        content = bytearray()
        hashes = {}
        for name in sorted(documents):
            data = self.files[name]
            hashes[name] = hashlib.sha256(data).hexdigest()
            content.extend(b"\n--- " + name.encode() + b" ---\n" + data + b"\n")
        return {
            "webDistributions": web,
            "debianPackages": debian,
            "python": PYTHON,
            "sha256": hashes,
            "scope": "Installed package notices and common licence files. Review embedded libraries, base layers and release rights separately.",
        }, bytes(content)


def reconcile(packages: list[dict], report: dict, notices: bytes) -> list[dict]:
    """Cross-check installed versions and provide pointers for manual review."""
    for subject, prefix in (
        ("webDistributions", "pkg:pypi/"),
        ("debianPackages", "pkg:deb/"),
    ):
        indexed = {
            (p["name"], p.get("versionInfo"))
            for p in packages
            if any(
                ref.get("referenceType") == "purl"
                and ref.get("referenceLocator", "").startswith(prefix)
                for ref in p.get("externalRefs", [])
            )
        }
        for name, info in report[subject].items():
            if (name, info["version"]) not in indexed:
                raise ValueError(
                    f"Image inventory does not identify {name} {info['version']}."
                )
    if any(normalized(p["name"]) in {"simple launcher", "pip"} for p in packages):
        raise ValueError("The managed runtime should not contain a package installer.")
    web = report["webDistributions"]
    debian = report["debianPackages"]
    exceptions = []
    for package in packages:
        if package.get("licenseDeclared") not in (None, "NOASSERTION", "NONE"):
            continue
        name = package["name"]
        version = package.get("versionInfo")
        links = []
        basis = "Review the component and locate its notice."
        if (
            package["SPDXID"] == "SPDXRef-DocumentRoot-Directory-sbom"
            and name == "sbom"
        ):
            basis = "Scanner document root."
        elif name == "python":
            links = [report["python"]]
            basis = "Interpreter licence file."
        elif name == "libXau" and b"\nXAU\n" in notices and "pillow" in web:
            links = web["pillow"]["files"]
            basis = "Check the XAU section in Pillow against the embedded library."
        elif name in web or name in debian:
            installed = web.get(name) or debian[name]
            if version == installed["version"]:
                links = installed["files"]
                basis = "Installed distribution notices."
        exceptions.append(
            {
                "id": package["SPDXID"],
                "name": name,
                "version": version,
                "basis": basis,
                "files": links,
            }
        )
    return sorted(exceptions, key=lambda p: p["id"])
