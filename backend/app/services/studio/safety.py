"""Bounds and media checks shared by import, inspection and packaging."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
import stat
import zipfile
import zlib
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import unquote
from xml.etree import ElementTree as ET

import pdfplumber
from PIL import Image, PngImagePlugin, UnidentifiedImageError

from .calendar_file import check_calendar

MIB = 1024 * 1024
MAX_MODEL = 6 * MIB
MAX_FILE = 8 * MIB
MAX_TOTAL = 20 * MIB
MAX_PARTS = 256
MAX_DEPTH = 64
ARTWORK = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
}
# AutomationML e.V., Best Practice Recommendation Container v1.0, root AML part.
AML_MEDIA = "model/vnd.automationml+xml"
AML_TYPES = {AML_MEDIA, "text/plain", "application/xml", "text/xml"}
MEDIA = {**ARTWORK, ".ics": "text/calendar", ".aml": AML_MEDIA}


class StudioError(ValueError):
    """Safe, actionable feedback for data that the workspace cannot process."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(value: str) -> bytes:
    if len(value) > (MAX_FILE + 2) // 3 * 4:
        raise StudioError("An embedded file is over 8 MiB.")
    try:
        data = base64.b64decode(value, validate=True)
    except ValueError as exc:
        raise StudioError("An attachment has invalid base64 data.") from exc
    if len(data) > MAX_FILE:
        raise StudioError("An embedded file is over 8 MiB.")
    return data


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise StudioError("JSON has repeated keys. Resolve the duplicates first.")
        obj[key] = value
    return obj


def read_json(data: bytes) -> dict[str, Any]:
    def reject_constant(_: str) -> None:
        raise StudioError("The JSON contains a non-finite number.")

    def finite_float(value: str) -> float:
        result = float(value)
        if not math.isfinite(result):
            raise StudioError("The JSON contains a non-finite number.")
        return result

    try:
        obj = json.loads(
            data.decode("utf-8-sig"),
            object_pairs_hook=_unique_pairs,
            parse_constant=reject_constant,
            parse_float=finite_float,
        )
        if not isinstance(obj, dict):
            raise StudioError("Expected one JSON object.")
        stack: list[tuple[dict | list, int]] = [(obj, 0)]
        while stack:
            item, depth = stack.pop()
            if depth > MAX_DEPTH:
                raise StudioError("This JSON is nested too deeply to edit safely.")
            if isinstance(item, (list, dict)):
                if isinstance(item, dict):
                    for key in item:
                        key.encode("utf-8")
                children = item.values() if isinstance(item, dict) else item
                for child in children:
                    if isinstance(child, str):
                        child.encode("utf-8")
                    elif isinstance(child, (list, dict)):
                        stack.append((child, depth + 1))
        return obj
    except StudioError:
        raise
    except (ValueError, RecursionError) as exc:
        raise StudioError(
            "Use valid UTF-8 JSON with a single AAS environment."
        ) from exc


def xml_root(data: bytes) -> ET.Element:
    # Validate exactly the same Unicode string that is passed to the SDK.
    try:
        text = data.decode("utf-8-sig")
        if "\0" in text or re.search(r"<!\s*(DOCTYPE|ENTITY)\b", text, re.I):
            raise StudioError("XML with DTDs or entity declarations is unsupported.")
        root = ET.fromstring(text)
        stack = [(root, 0)]
        while stack:
            node, depth = stack.pop()
            if depth > MAX_DEPTH:
                raise StudioError("The XML is nested too deeply to edit safely.")
            stack.extend((child, depth + 1) for child in node)
        return root
    except (ET.ParseError, UnicodeError) as exc:
        raise StudioError("Use well-formed UTF-8 XML.") from exc


def plant_root(data: bytes) -> ET.Element:
    """Check only the CAEX envelope. No schema, library or link is fetched."""
    if not data or len(data) > MAX_FILE:
        raise StudioError("Select a non-empty AutomationML file up to 8 MiB.")
    if data.count(b"<") > 200_000:
        raise StudioError("The AutomationML structure is too large to inspect.")
    root = xml_root(data)
    if root.tag not in ("CAEXFile", "{http://www.dke.de/CAEX}CAEXFile") or root.get(
        "SchemaVersion"
    ) not in ("2.15", "3.0"):
        raise StudioError("Choose an AutomationML project using CAEX 2.15 or 3.0.")
    return root


def safe_path(path: str) -> str:
    """Return a decoded absolute part name, never a path on the host."""
    try:
        decoded = unquote(path, errors="strict")
    except UnicodeError as exc:
        raise StudioError("The package uses an invalid UTF-8 path.") from exc
    if (
        len(decoded) > 512
        or not decoded.startswith("/")
        or re.search(r"%(2f|5c)", path, flags=re.I)
        or any(part in {"", ".", ".."} for part in decoded[1:].split("/"))
        or re.search(r"[\x00-\x1f\x7f\\:?#%]", decoded)
    ):
        raise StudioError("The file contains an ambiguous or unsafe package path.")
    return decoded


def read_zip(
    data: bytes, *, spreadsheet: bool = False, delivery: bool = False
) -> dict[str, bytes]:
    limit = MAX_TOTAL + 2 * MIB if delivery else MAX_TOTAL
    entry_limit = MAX_TOTAL if delivery else MAX_FILE
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if len(archive.infolist()) > MAX_PARTS:
                raise StudioError("This archive has more than 256 entries.")
            seen: set[str] = set()
            output: dict[str, bytes] = {}
            for entry in archive.infolist():
                if entry.is_dir():
                    continue
                path = safe_path("/" + entry.orig_filename)
                if (
                    path.casefold() in seen
                    or entry.flag_bits & 1
                    or stat.S_ISLNK(entry.external_attr >> 16)
                    or entry.compress_type
                    not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                ):
                    raise StudioError(
                        "Duplicate, linked, encrypted or unsupported archive entries."
                    )
                if entry.file_size > min(entry_limit, limit):
                    if delivery:
                        raise StudioError("The buyer ZIP exceeds the supported size.")
                    raise StudioError(
                        "Archive exceeds 8 MiB per file or 20 MiB in total."
                    )
                seen.add(path.casefold())
                with archive.open(entry) as part:
                    content = part.read(min(limit, entry_limit) + 1)
                if len(content) != entry.file_size:
                    raise StudioError(
                        "An archive entry does not match its stated size."
                    )
                limit -= len(content)
                if spreadsheet and path.lower().endswith((".xml", ".rels")):
                    xml_root(content)
                output[path] = content
            return output
    except (
        zlib.error,
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        EOFError,
        UnicodeError,
        NotImplementedError,
        RuntimeError,
    ) as exc:
        raise StudioError(
            "The archive is damaged or unsupported. Select an intact file."
        ) from exc


def _check_svg(data: bytes) -> None:
    root = xml_root(data)
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise StudioError("Choose an SVG image with a valid SVG namespace.")
    allowed = {
        "svg",
        "g",
        "path",
        "line",
        "circle",
        "rect",
        "polyline",
        "polygon",
        "ellipse",
        "title",
        "desc",
        "text",
        "tspan",
        "defs",
        "linearGradient",
        "radialGradient",
        "stop",
        "clipPath",
        "mask",
        "pattern",
    }
    for node in root.iter():
        if (
            not node.tag.startswith("{http://www.w3.org/2000/svg}")
            or node.tag.rsplit("}", 1)[-1] not in allowed
        ):
            raise StudioError(
                "Use a static SVG without scripts, links, styles or embedded objects."
            )
        for raw, value in node.attrib.items():
            name = raw.rsplit("}", 1)[-1].lower()
            if (
                name.startswith("on")
                or name in {"href", "src", "style", "base"}
                or re.search(
                    r"javascript\s*:|data\s*:|url\s*\((?!\s*#)|\\", value, re.I
                )
            ):
                raise StudioError(
                    "Use a static SVG with no external resources or event handlers."
                )


def _png_metadata_size(kind: bytes, payload: bytes) -> int:
    """Bound text and profiles even when a PDF renderer enabled truncated images.

    See PNG sections 11.3.2 and 11.3.3. Never change process-wide Pillow flags.
    """
    keyword, separator, body = payload.partition(b"\x00")
    if not separator or not 1 <= len(keyword) <= 79:
        raise ValueError("Invalid PNG metadata keyword.")
    if kind == b"tEXt":
        return len(body)
    if kind == b"iTXt":
        if len(body) < 2 or body[0] > 1:
            raise ValueError("Invalid international text header.")
        compressed, method = body[:2]
        _, _, translated = body[2:].partition(b"\x00")
        _, separator, body = translated.partition(b"\x00")
        if not separator:
            raise ValueError("Invalid international text fields.")
        if not compressed:
            return len(body)
    else:
        if not body:
            raise ValueError("Missing PNG compression method.")
        method, body = body[0], body[1:]
    if method:
        raise ValueError("Unknown PNG compression method.")
    decoder = zlib.decompressobj()
    limit = PngImagePlugin.MAX_TEXT_CHUNK
    size = len(decoder.decompress(body, limit + 1))
    if size > limit or not decoder.eof or decoder.unused_data:
        raise ValueError("Invalid or oversized PNG metadata.")
    return size


def _check_png_rows(data: bytes, width: int, height: int) -> None:
    """Check IDAT contents independently of Pillow's global truncated-image mode.

    Pillow's verify() checks chunk CRCs only. ISO PNG scanlines have a filter
    byte and a byte-aligned row of samples. Adam7 encodes seven smaller images.
    Inflate in bounded pieces so a corrupt stream cannot exceed the image budget.
    https://www.w3.org/TR/png-3/#8InterlaceMethods
    """
    if len(data) < 33 or data[8:16] != b"\x00\x00\x00\rIHDR" or data[28] > 1:
        raise StudioError("The PNG header or interlace method is invalid.")
    depth, colour = data[24:26]
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
    if not channels or data[26:28] != b"\x00\x00":
        raise StudioError("Unsupported PNG colour, compression or filter method.")
    bits = depth * channels
    passes = (
        [
            (0, 0, 8, 8),
            (4, 0, 8, 8),
            (0, 4, 4, 8),
            (2, 0, 4, 4),
            (0, 2, 2, 4),
            (1, 0, 2, 2),
            (0, 1, 1, 2),
        ]
        if data[28]
        else [(0, 0, 1, 1)]
    )
    decoder = zlib.decompressobj()
    # The caller already checked the PNG signature and chunk boundaries.
    offset = 8
    compressed = bytearray()
    metadata = 0
    while offset + 12 <= len(data):
        size = int.from_bytes(data[offset : offset + 4], "big")
        kind = data[offset + 4 : offset + 8]
        if kind == b"IDAT":
            compressed.extend(memoryview(data)[offset + 8 : offset + 8 + size])
        elif kind in (b"tEXt", b"zTXt", b"iTXt", b"iCCP"):
            metadata += _png_metadata_size(kind, data[offset + 8 : offset + 8 + size])
            if metadata > PngImagePlugin.MAX_TEXT_MEMORY:
                raise ValueError("Too much PNG metadata.")
        elif kind == b"IEND":
            break
        offset += size + 12
    if data[offset:] != b"\x00\x00\x00\x00IEND\xaeB\x60\x82":
        raise StudioError("The PNG is missing a complete end chunk.")
    source = memoryview(compressed)
    cursor = 0

    def inflate(limit: int) -> bytes:
        nonlocal cursor
        block = bytearray()
        while (
            not decoder.eof
            and len(block) < limit
            and (cursor < len(source) or decoder.unconsumed_tail)
        ):
            chunk: bytes | memoryview = decoder.unconsumed_tail
            if not chunk:
                chunk = source[cursor : cursor + 65536]
                cursor += len(chunk)
            block.extend(decoder.decompress(chunk, limit - len(block)))
        return bytes(block)

    for x, y, dx, dy in passes:
        columns = len(range(x, width, dx))
        if not columns:
            continue
        stride = 1 + (columns * bits + 7) // 8
        size = len(range(y, height, dy)) * stride
        # A single scanline can exceed the chunk limit for a wide, shallow image.
        for start in range(0, size, 65536):
            length = min(65536, size - start)
            block = inflate(length)
            filters = block[-start % stride :: stride]
            if len(block) != length or max(filters, default=0) > 4:
                raise StudioError("The PNG has incomplete or unreadable pixel rows.")
    if inflate(1) or not decoder.eof or decoder.unused_data or cursor != len(source):
        raise StudioError("The PNG pixel stream does not match its dimensions.")


def media_type(declaration: str) -> str:
    """Normalize a media type for comparison only. Keep the original in the AASX."""
    return declaration.partition(";")[0].strip().lower()


def verify_media(
    data: bytes, filename: str, *, declared: str | None = None
) -> str | None:
    """Verify supported files against their suffix and any package declaration."""
    if not data or len(data) > MAX_FILE:
        raise StudioError("Select a non-empty attachment up to 8 MiB.")
    expected = MEDIA.get(PurePosixPath(filename).suffix.lower())
    if declared is not None:
        declared_type = media_type(declared)
        if expected == AML_MEDIA and declared_type in AML_TYPES:
            # Preserve the incoming declaration, including the recommendation's
            # text/plain example. Never treat arbitrary text or XML as a project.
            plant_root(data)
            return declared_type
        if expected and expected != declared_type:
            raise StudioError(
                f"The content type of {filename} differs from its filename."
            )
        if declared_type not in MEDIA.values():
            return None
        expected = declared_type
    if not expected:
        raise StudioError(
            "Choose a PNG, JPEG, static SVG, PDF, iCalendar or AutomationML file."
        )
    if expected == AML_MEDIA:
        plant_root(data)
    elif expected == "text/calendar":
        try:
            check_calendar(data)
        except ValueError as exc:
            raise StudioError(
                "Choose a UTF-8 iCalendar 2.0 file with a complete calendar component."
            ) from exc
    elif expected == "application/pdf":
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
            raise StudioError("This file is not a complete PDF.")
        try:
            # Read the page tree, without rendering, resolving links or running actions.
            with pdfplumber.open(io.BytesIO(data)) as doc:
                if not doc.doc.catalog.get("Pages"):
                    raise StudioError("The PDF has no page tree.")
        except Exception as exc:
            raise StudioError(
                "The PDF could not be opened. Select a readable PDF."
            ) from exc
    elif expected == "image/svg+xml":
        _check_svg(data)
    else:
        try:
            with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as image:
                if (
                    image.width * image.height > 25_000_000
                    or image.get_format_mimetype() != expected
                ):
                    raise StudioError(
                        "Image exceeds 25 megapixels or does not match its filename."
                    )
                if expected == "image/jpeg":
                    # Pillow can synthesize EOI when a PDF renderer has enabled
                    # truncated images. Check the original bytes without changing
                    # the process-wide decoder setting for other requests.
                    if not data.rstrip(b"\x00 \t\r\n").endswith(b"\xff\xd9"):
                        raise StudioError("The JPEG is missing its end marker.")
                    image.load()
                else:
                    image.verify()
                    _check_png_rows(data, image.width, image.height)
                    with Image.open(io.BytesIO(data), formats=["PNG"]) as png:
                        png.load()
        except StudioError:
            raise
        except (
            ValueError,  # Pillow's text and metadata size limits
            IndexError,  # malformed or empty profile metadata
            OSError,
            zlib.error,
            UnidentifiedImageError,
            SyntaxError,
            Image.DecompressionBombError,
        ) as exc:
            raise StudioError(
                "The image could not be verified. Select a valid PNG or JPEG."
            ) from exc
    return expected
