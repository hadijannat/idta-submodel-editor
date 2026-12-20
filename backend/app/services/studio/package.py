"""A bounded, single-environment OPC reader and deterministic AASX writer.

Never extract a ZIP to disk or dereference a target outside the submitted package.
A package may carry several submodels. Reject layouts we cannot faithfully rewrite.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass
from urllib.parse import quote
from xml.etree import ElementTree as ET

from .safety import (
    MAX_TOTAL,
    StudioError,
    b64,
    digest,
    read_zip,
    safe_path,
    unb64,
    verify_media,
    xml_root,
)

REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
AAS_REL = "http://admin-shell.io/aasx/relationships/"
THUMB = REL_NS + "/metadata/thumbnail"
CORE = REL_NS + "/metadata/core-properties"
ORIGIN = "/aasx/aasx-origin"
TYPES = "/[Content_Types].xml"
MIME = {"json": "application/json", "xml": "application/xml"}
MEDIA_TYPE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9.+!#$&^_-]*/[A-Za-z0-9][A-Za-z0-9.+!#$&^_-]*$"
)


def _check_header(path: str, media: str, role: str) -> None:
    if (
        role not in ("file", "thumbnail", "metadata")
        or len(media) > 128
        or not MEDIA_TYPE.fullmatch(media)
        or path.lower().endswith(".rels")
        or "/_rels/" in path.lower()
    ):
        raise StudioError("Unsupported attachment role, path or media type.")
    if (
        role == "metadata"
        and media != "application/vnd.openxmlformats-package.core-properties+xml"
    ):
        raise StudioError("Incompatible OPC core properties.")


def can_read_package(target: str, fmt: str) -> bool:
    """Package encodings the bundled BaSyx reader can attempt for new orders."""
    return fmt == "aasx-json" or (target == "3.1" and fmt == "aasx-xml")


@dataclass(frozen=True)
class Part:
    path: str
    media: str
    content: bytes
    role: str = "file"

    def as_json(self, *, include_data: bool = True) -> dict:
        info = {
            "path": self.path,
            "media": self.media,
            "role": self.role,
            "size": len(self.content),
            "sha256": digest(self.content),
        }
        if include_data:
            info["data"] = b64(self.content)
        return info

    @classmethod
    def from_json(cls, item: dict) -> Part:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(s), str) for s in ("path", "media", "data")
        ):
            raise StudioError(
                "An attachment must include its path, media type and data."
            )
        path = safe_path(item["path"])
        media = item["media"]
        role = item.get("role", "file")
        _check_header(path, media, role)
        content = unb64(item["data"])
        if item.get("sha256") and item["sha256"] != digest(content):
            raise StudioError(f"Attachment changed since upload. Select {path} again.")
        part = cls(path, media, content, role)
        part._check_content()
        return part

    def validate(self) -> None:
        """Apply the same checks to uploaded package parts and draft attachments."""
        _check_header(self.path, self.media, self.role)
        self._check_content()

    def _check_content(self) -> None:
        if self.role == "metadata":
            xml_root(self.content)
        else:
            verify_media(self.content, self.path, declared=self.media)


def decode_files(items: list) -> list[Part]:
    if not isinstance(items, list) or len(items) > 128:
        raise StudioError("Choose at most 128 supplementary parts.")
    parts = [Part.from_json(item) for item in items]
    check_parts(parts)
    return parts


def check_parts(parts: list[Part]) -> None:
    if len(parts) > 128:
        raise StudioError("Choose at most 128 supplementary parts.")
    if sum(len(part.content) for part in parts) > MAX_TOTAL:
        raise StudioError("Attachments exceed 20 MiB in total.")
    if len({p.path.casefold() for p in parts}) != len(parts):
        raise StudioError("Each attachment needs its own package path.")
    if any(
        sum(p.role == role for p in parts) > 1 for role in ("thumbnail", "metadata")
    ):
        raise StudioError(
            "At most one package thumbnail and one metadata part are supported."
        )


def _rels_path(source: str) -> str:
    return posixpath.join(
        posixpath.dirname(source), "_rels", posixpath.basename(source) + ".rels"
    )


def _relationships(
    entries: dict[str, bytes], source: str, used: set[str]
) -> list[tuple[str, str]]:
    path = _rels_path(source)
    if path not in entries:
        return []
    used.add(path)
    rels = xml_root(entries[path])
    if rels.tag != f"{{{REL_NS}}}Relationships":
        raise StudioError("Invalid OPC relationships document.")
    result: list[tuple[str, str]] = []
    ids: set[str] = set()
    for rel in rels:
        target = rel.get("Target", "")
        rid = rel.get("Id", "")
        role = rel.get("Type", "").replace(
            "http://www.admin-shell.io/", "http://admin-shell.io/"
        )
        if (
            rel.tag != f"{{{REL_NS}}}Relationship"
            or not target
            or not rid
            or rid in ids
            or rel.get("TargetMode", "Internal") != "Internal"
        ):
            raise StudioError(
                "Duplicate, external or incomplete OPC relationships cannot be rewritten."
            )
        ids.add(rid)
        # Relative targets are resolved inside the package, including normal ../ references.
        if not target.startswith("/"):
            directory = posixpath.dirname(source).strip("/")
            base = directory.split("/") if directory else []
            while target.startswith("../") and base:
                base.pop()
                target = target[3:]
            target = "/" + "/".join([*base, target])
        result.append((role, safe_path(target)))
    return result


def _content_types(data: bytes) -> tuple[dict[str, str], dict[str, str]]:
    defaults: dict[str, str] = {}
    overrides: dict[str, str] = {}
    root = xml_root(data)
    if root.tag != f"{{{CT_NS}}}Types":
        raise StudioError("Invalid OPC content types document.")
    for item in root:
        media = item.get("ContentType", "")
        if item.tag == f"{{{CT_NS}}}Override":
            key = safe_path(item.get("PartName", ""))
            dest = overrides
        elif item.tag == f"{{{CT_NS}}}Default":
            key = item.get("Extension", "").lower()
            dest = defaults
        else:
            raise StudioError("Unknown content type declaration.")
        if not media or not key or key in dest:
            raise StudioError("Incomplete or repeated OPC content types.")
        dest[key] = media
    return defaults, overrides


def unpack(data: bytes) -> tuple[bytes, str, list[Part], list[str]]:
    try:
        entries = read_zip(data)
    except zlib.error as exc:
        raise StudioError("The AASX compression stream is damaged.") from exc
    if TYPES not in entries:
        raise StudioError("No OPC content types found. Choose an AASX package.")
    defaults, overrides = _content_types(entries[TYPES])

    def media(path: str) -> str:
        value = overrides.get(path) or defaults.get(path.rsplit(".", 1)[-1].lower())
        if not value:
            raise StudioError(f"The package has no media type for {path}.")
        return value

    used = {TYPES}
    root = _relationships(entries, "/", used)
    origins = [target for role, target in root if role == AAS_REL + "aasx-origin"]
    if len(origins) != 1 or origins[0] not in entries:
        raise StudioError("Expected one AASX origin with a resolvable relationship.")
    origin = origins[0]
    used.add(origin)
    specs = _relationships(entries, origin, used)
    if (
        len(specs) != 1
        or specs[0][0] != AAS_REL + "aas-spec"
        or specs[0][1] not in entries
    ):
        raise StudioError(
            "Choose a package with one complete AAS environment. Split files are unsupported."
        )
    spec = specs[0][1]
    used.add(spec)
    payload = media(spec).lower().split(";")[0]
    if payload not in ("application/json", "text/json", "application/xml", "text/xml"):
        raise StudioError("The AAS environment must be declared as JSON or XML.")
    files: list[Part] = []
    warnings: list[str] = []
    extra = [(kind, path) for kind, path in root if kind != AAS_REL + "aasx-origin"]
    for role, target in [*extra, *_relationships(entries, spec, used)]:
        kind = {
            AAS_REL + "aas-suppl": "file",
            THUMB: "thumbnail",
            CORE: "metadata",
        }.get(role)
        if not kind or target in used:
            raise StudioError(
                "A signed, duplicated or unsupported relationship would be lost. Keep the original file."
            )
        if target not in entries:
            if kind != "file":
                raise StudioError(
                    "A referenced package thumbnail or metadata part is missing."
                )
            warnings.append(f"Missing supplementary part {target}")
            continue
        used.add(target)
        files.append(Part(target, media(target), entries[target], kind))
    if entries.keys() - used:
        raise StudioError(
            "This package contains unlinked or unsupported parts. Nothing was discarded or imported."
        )
    return entries[spec], "json" if payload.endswith("json") else "xml", files, warnings


def _xml(root: ET.Element) -> bytes:
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _rels(links: list[tuple[str, str]]) -> bytes:
    root = ET.Element("Relationships", xmlns=REL_NS)
    for i, (role, path) in enumerate(links):
        ET.SubElement(root, "Relationship", Id=f"r{i}", Type=role, Target=quote(path))
    return _xml(root)


def archive(files: dict[str, bytes]) -> bytes:
    """Fixed timestamps and ordering let the same draft produce repeatable bytes."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as package:
        for path, content in sorted(files.items()):
            info = zipfile.ZipInfo(path)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            package.writestr(info, content)
    return output.getvalue()


def pack(data: bytes, serialization: str, parts: list[Part]) -> bytes:
    spec = "/aasx/data." + serialization
    core = [(AAS_REL + "aasx-origin", ORIGIN)]
    files = {
        ORIGIN: b"",
        spec: data,
        _rels_path(ORIGIN): _rels([(AAS_REL + "aas-spec", spec)]),
    }
    supp = []
    types = ET.Element("Types", xmlns=CT_NS)
    ET.SubElement(
        types,
        "Default",
        Extension="rels",
        ContentType="application/vnd.openxmlformats-package.relationships+xml",
    )
    ET.SubElement(types, "Override", PartName=ORIGIN, ContentType="text/plain")
    ET.SubElement(types, "Override", PartName=spec, ContentType=MIME[serialization])
    for part in sorted(parts, key=lambda x: x.path):
        if part.path.casefold() in {ORIGIN, spec, TYPES.casefold()}:
            raise StudioError(
                "Choose an attachment path outside reserved package parts."
            )
        files[part.path] = part.content
        if part.role == "file":
            supp.append((AAS_REL + "aas-suppl", part.path))
        else:
            core.append((CORE if part.role == "metadata" else THUMB, part.path))
        ET.SubElement(
            types, "Override", PartName=quote(part.path), ContentType=part.media
        )
    if supp:
        files[_rels_path(spec)] = _rels(supp)
    files[_rels_path("/")] = _rels(core)
    files[TYPES] = _xml(types)
    return archive(
        {
            quote(path[1:]) if path != TYPES else path[1:]: value
            for path, value in files.items()
        }
    )
