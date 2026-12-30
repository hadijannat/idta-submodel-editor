# SPDX-License-Identifier: MPL-2.0
"""Bounded attachment intake for Classic AASX exports, without disk or network I/O."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import unicodedata
from collections import Counter
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import unquote

import pdfplumber
from basyx.aas import model
from basyx.aas.adapter import aasx
from defusedxml import ElementTree
from PIL import Image
from pydantic import ValidationError

from app.schemas.form_data import (
    MAX_ATTACHMENT_BYTES,
    MAX_ATTACHMENT_PATH,
    MAX_ATTACHMENT_TOTAL,
    MAX_ATTACHMENTS,
    PackageAttachment,
)
from app.services.classic_files import (
    PackageFileError,
    file_issues,
    local_parts,
    package_references,
)
from app.services.classic_mtp_package import MTP_MEDIA, MTP_PART, manifest
from app.services.submodel_elements import iterate_all_elements

_TYPES = {
    ".png": {"image/png"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".pdf": {"application/pdf"},
    ".txt": {"text/plain"},
    ".csv": {"text/csv", "text/plain"},
    ".json": {"application/json"},
    ".xml": {"application/xml", "text/xml"},
    ".aml": {"model/vnd.automationml+xml", "application/xml", "text/xml", "text/plain"},
}


def part_key(path: str) -> str:
    return unicodedata.normalize("NFKC", unquote(path)).casefold()


def attachment_suffix(path: str) -> str:
    # Names are OPC part names. Restrict new files to the literal spelling that
    # every reader can resolve. Do not silently rewrite an existing reference.
    parts = path.split("/")
    if (
        parts[0]
        or len(parts) < 2
        or any(
            not re.fullmatch(r"[a-zA-Z0-9_~-][a-zA-Z0-9_.~-]{0,159}", part)
            or part.endswith(".")
            or part.lower() == "_rels"
            for part in parts[1:]
        )
        or path.lower() in {"/aasx/data.json", "/aasx/data.xml"}
    ):
        raise PackageFileError(
            "Choose a simple absolute package path such as /aasx/files/spec.pdf."
        )
    return PurePosixPath(path).suffix.lower()


def source_file_issues(
    objects: model.DictObjectStore,
    files: aasx.DictSupplementaryFileContainer,
    *,
    editable: model.Submodel | None = None,
    reviewed_mtp: bool = False,
) -> list[dict]:
    """Describe inherited issues without suggesting uploads the intake would refuse."""
    issues = file_issues(objects, files)
    if not issues:
        return issues
    # Every reference either names an existing part or appears in the issue list.
    # Count distinct spellings once, even when several elements share a reference.
    occupied = set(files)
    # Exact repeated references and path aliases are different decisions. One
    # package part can supply several File fields or a thumbnail.
    occurrences = Counter(path for path, _ in package_references(objects))
    aliases = Counter(
        part_key(name) for name in occupied.union(i["path"] for i in issues)
    )
    editable_paths = (
        {
            item.value
            for item in iterate_all_elements(editable.submodel_element)
            if isinstance(item, model.File) and item.value
        }
        if editable is not None
        else set()
    )
    for issue in issues:
        path, kinds = issue["path"], issue["expectedTypes"]
        if path in editable_paths:
            issue["fromEditedSubmodel"] = True
        if path in editable_paths or occurrences[path] > 1:
            issue["referenceCount"] = occurrences[path]
        if issue["storedType"]:
            continue
        if len(path) > MAX_ATTACHMENT_PATH:
            issue["uploadBlock"] = "path"
            continue
        try:
            suffix = attachment_suffix(path)
        except PackageFileError:
            issue["uploadBlock"] = "path"
            continue
        if path in occupied or aliases[part_key(path)] > 1:
            issue["uploadBlock"] = "alias"
        elif len(kinds) > 1:
            issue["uploadBlock"] = "conflict"
        elif (
            reviewed_mtp and path == MTP_PART
            and kinds == [MTP_MEDIA] and occurrences[path] == 2
        ):
            continue
        elif suffix not in _TYPES:
            issue["uploadBlock"] = "extension"
        elif kinds and kinds[0] not in _TYPES[suffix]:
            issue["uploadBlock"] = "media"
    return issues


def verify_media(data: bytes, suffix: str, media: str) -> None:
    """Check the selected format without rendering or opening embedded links."""
    if media not in _TYPES.get(suffix, ()):
        raise PackageFileError(
            "Choose a supported file whose extension matches its media type."
        )
    try:
        if media in {"image/png", "image/jpeg"}:
            with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
                if (
                    image.width * image.height > 25_000_000
                    or image.get_format_mimetype() != media
                ):
                    raise ValueError
                if media == "image/jpeg" and not data.rstrip(b"\0 \r\n\t").endswith(
                    b"\xff\xd9"
                ):
                    raise ValueError
                image.verify()
            with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
                image.load()
        elif suffix == ".pdf":
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
                raise ValueError
            with pdfplumber.open(BytesIO(data)) as doc:
                if not doc.doc.catalog.get("Pages"):
                    raise ValueError
        elif suffix in {".xml", ".aml"}:
            # Stream parsing bounds the number of retained nodes. No DTD,
            # reference resolution or document transformation is needed.
            depth = count = 0
            for event, elem in ElementTree.iterparse(
                BytesIO(data), events=("start", "end"), forbid_dtd=True
            ):
                if event == "start":
                    depth += 1
                    count += 1
                    if depth > 64 or count > 100_000:
                        raise ValueError
                    if (
                        suffix == ".aml"
                        and depth == 1
                        and (
                            elem.tag
                            not in {"CAEXFile", "{http://www.dke.de/CAEX}CAEXFile"}
                            or elem.get("SchemaVersion") not in {"2.15", "3.0"}
                        )
                    ):
                        raise ValueError
                else:
                    elem.clear()
                    depth -= 1
        else:
            text = data.decode("utf-8-sig")
            if "\x00" in text:
                raise ValueError
            if suffix == ".json":
                json.loads(text, parse_constant=_reject_constant)
    except Exception as exc:
        # Some decoders include file bytes or document text in their errors.
        raise PackageFileError(
            "The attachment could not be verified. Check its format and content."
        ) from exc


def _reject_constant(_: str) -> None:
    raise ValueError("Non-finite JSON value")


def add_attachments(
    objects: model.DictObjectStore,
    files: aasx.DictSupplementaryFileContainer,
    supplied: list[dict],
    *,
    reviewed_mtp: bool = False,
) -> None:
    """Add exact referenced bytes to this request's private, disposable store."""
    if not isinstance(supplied, list) or len(supplied) > MAX_ATTACHMENTS:
        raise PackageFileError("Supply at most 256 attachments.")
    references = local_parts(objects)
    occupied = {part_key(path) for path in files}
    budget = MAX_ATTACHMENT_TOTAL
    for raw in supplied:
        try:
            item = PackageAttachment.model_validate(raw)
        except ValidationError as exc:
            raise PackageFileError(
                "Invalid attachment details or file over 8 MiB."
            ) from exc
        path, media = item.path, item.contentType
        suffix = attachment_suffix(path)
        key = part_key(path)
        if key in occupied or any(p != path and part_key(p) == key for p in references):
            raise PackageFileError(
                "A package file already uses this name. Choose a new path."
            )
        if path not in references:
            raise PackageFileError(
                "The submitted attachment has no matching file reference."
            )
        if references[path] and references[path] != {media}:
            raise PackageFileError(
                "The submitted media type differs from its AAS reference."
            )
        try:
            data = base64.b64decode(item.dataBase64, validate=True)
        except ValueError as exc:
            raise PackageFileError("Invalid attachment encoding.") from exc
        if not data or len(data) > MAX_ATTACHMENT_BYTES:
            raise PackageFileError("Choose a non-empty file up to 8 MiB.")
        budget -= len(data)
        if budget < 0:
            raise PackageFileError("Keep the combined attachments within 20 MiB.")
        if hashlib.sha256(data).hexdigest() != item.sha256:
            raise PackageFileError("The attachment does not match its SHA-256 digest.")
        if reviewed_mtp and path == MTP_PART and media == MTP_MEDIA:
            uses = [kind for name, kind in package_references(objects) if name == MTP_PART]
            if uses != [MTP_MEDIA, MTP_MEDIA]:
                raise PackageFileError("Check both uses of the shared MTP package.")
            verify_media(manifest(data), ".aml", "application/xml")
        else:
            verify_media(data, suffix, media)
        if files.add_file(path, BytesIO(data), media) != path:
            raise PackageFileError("The embedded file name could not be preserved.")
        occupied.add(key)
