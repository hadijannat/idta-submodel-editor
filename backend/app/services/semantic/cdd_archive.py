# SPDX-License-Identifier: MPL-2.0
"""Trusted-admin loader for IEC CDD TSTM legacy .xls exports in an operator ZIP.

The caller must verify the source SHA and admin rights first. Nothing is
written to the filesystem.
"""

from __future__ import annotations

import io
import re
import stat
import struct
import zipfile

import xlrd  # xlrd==2.0.2
import xlrd.compdoc

from app.services.semantic.dictionary_file import strict_json

MAX_ZIP = 64 << 20
MAX_MEMBER = 32 << 20
MAX_MANIFEST = 4 << 10
MAX_RATIO = 100
MAX_ROWS, MAX_COLS, MAX_CELLS = 50_000, 256, 1_000_000
_SLUG = r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}"
_NAME = re.compile(rf"^export_(class|property)_TSTM-({_SLUG})\.xls$")
_BAD_RECORDS = {0x06, 0x206, 0x406, 0x221, 0x21, 0x4BC, 0x2F}
_BOF = 0x809
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class CddArchiveError(ValueError):
    """Generic error. Details are not exposed to callers."""

    def __init__(self) -> None:
        super().__init__("invalid CDD archive")


def _check(cond: bool) -> None:
    if not cond:
        raise CddArchiveError()


def _read_member(zf: zipfile.ZipFile, zi: zipfile.ZipInfo, cap: int) -> bytes:
    _check(zi.file_size <= cap)
    _check(zi.file_size <= max(zi.compress_size, 1) * MAX_RATIO)
    with zf.open(zi) as fh:
        data = fh.read(cap + 1)
    _check(len(data) == zi.file_size and len(data) <= cap)
    return data


def _preflight(data: bytes) -> None:
    stream = xlrd.compdoc.CompDoc(data, logfile=io.StringIO()).get_named_stream(
        "Workbook"
    )
    _check(stream is not None and len(stream) >= 8)
    pos, n, first = 0, len(stream), True
    starts: list[int] = []
    sheets: list[tuple[int, int, int]] = []
    bofs: list[tuple[int, int]] = []
    while pos < n:
        if n - pos < 4:
            _check(not any(stream[pos:]))
            break
        code, length = struct.unpack_from("<HH", stream, pos)
        if code == 0 and not any(stream[pos:]):
            break  # sector padding
        _check(code != 0 and pos + 4 + length <= n)
        if code == _BOF:
            _check(length >= 4 and len(bofs) < 2)
            bofs.append(struct.unpack_from("<HH", stream, pos + 4))
            starts.append(pos)
        if first:
            _check(code == _BOF and bofs[0] == (0x0600, 0x0005))
            first = False
        _check(code not in _BAD_RECORDS)
        if code == 0x85:
            _check(length >= 8 and not sheets)
            sheets.append(struct.unpack_from("<iBB", stream, pos + 4))
        pos += 4 + length
    _check(not first and len(sheets) == 1)
    _check(bofs == [(0x0600, 0x0005), (0x0600, 0x0010)])
    off, vis, kind = sheets[0]
    _check(vis == 0 and kind == 0 and off > 0 and off == starts[1])
    _check(struct.unpack_from("<HHHH", stream, off)[0] == _BOF)
    _check(struct.unpack_from("<HH", stream, off + 4) == (0x0600, 0x0010))


def _cell(ctype: int, value: object) -> str:
    if ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
        return ""
    if ctype == xlrd.XL_CELL_TEXT:
        _check(isinstance(value, str) and not _CTRL.search(value))
        return value
    if ctype == xlrd.XL_CELL_NUMBER:
        _check(isinstance(value, float) and value.is_integer() and abs(value) < 2**53)
        return str(int(value))
    raise CddArchiveError()  # date, boolean, error


def _sheet_rows(data: bytes) -> list[list[str]]:
    _preflight(data)
    book = xlrd.open_workbook(
        file_contents=data,
        logfile=io.StringIO(),
        verbosity=0,
        on_demand=True,
        ragged_rows=True,
        formatting_info=False,
    )
    try:
        _check(book.biff_version >= 80 and book.nsheets == 1)
        sheet = book.sheet_by_index(0)
        _check(getattr(sheet, "visibility", 1) == 0)
        _check(sheet.nrows <= MAX_ROWS and sheet.ncols <= MAX_COLS)
        rows: list[list[str]] = []
        cells = 0
        for r in range(sheet.nrows):
            types, values = sheet.row_types(r), sheet.row_values(r)
            _check(len(types) == len(values) <= MAX_COLS)
            cells += len(types)
            _check(cells <= MAX_CELLS)
            rows.append([_cell(t, v) for t, v in zip(types, values)])
        return rows
    finally:
        book.release_resources()


def read_tables(raw: bytes, release: str) -> dict[str, list[list[str]]]:
    try:
        return _read_tables(raw, release)
    except CddArchiveError:
        raise
    except Exception:
        raise CddArchiveError() from None


def _read_tables(raw: bytes, release: str) -> dict[str, list[list[str]]]:
    _check(isinstance(raw, (bytes, bytearray)) and 0 < len(raw) <= MAX_ZIP)
    _check(isinstance(release, str) and 0 < len(release) <= 256)
    with zipfile.ZipFile(io.BytesIO(bytes(raw))) as zf:
        infos = zf.infolist()
        _check(len(infos) == 3)
        _check(sum(zi.file_size for zi in infos) <= 2 * MAX_MEMBER + MAX_MANIFEST)
        by_name: dict[str, zipfile.ZipInfo] = {}
        for zi in infos:
            name = zi.filename
            _check(name.isascii() and "/" not in name and "\\" not in name)
            _check(zi.orig_filename == name and name == name.strip())
            _check(":" not in name and not _CTRL.search(name))
            _check(name.casefold() not in {n.casefold() for n in by_name})
            _check(not zi.is_dir())
            _check(not zi.flag_bits & 0x1)
            _check(zi.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
            mode = zi.external_attr >> 16
            # Python's ZipInfo writes e.g. 0o600 with no type bits; accept that
            # or an explicit regular file, reject links/devices/dirs.
            _check(stat.S_IFMT(mode) in (0, stat.S_IFREG))
            by_name[name] = zi
        _check("release.json" in by_name)
        manifest = strict_json(
            _read_member(zf, by_name.pop("release.json"), MAX_MANIFEST).decode("utf-8")
        )
        _check(isinstance(manifest, dict) and set(manifest) == {"format", "release"})
        _check(
            manifest["format"] == "iec-cdd-tstm/1" and manifest["release"] == release
        )
        found: dict[str, tuple[str, zipfile.ZipInfo]] = {}
        for name, zi in by_name.items():
            m = _NAME.fullmatch(name)
            _check(m is not None and m.group(1) not in found)
            found[m.group(1)] = (m.group(2), zi)
        _check(set(found) == {"class", "property"})
        _check(found["class"][0] == found["property"][0])
        return {
            kind: _sheet_rows(_read_member(zf, found[kind][1], MAX_MEMBER))
            for kind in ("class", "property")
        }
