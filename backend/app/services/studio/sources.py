"""Local data import. Return literal cells and text for explicit user selection."""

from __future__ import annotations

import csv
import io
import re
import zlib
from datetime import date, datetime
from zipfile import BadZipFile

import pdfplumber
from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.utils.exceptions import InvalidFileException

from .safety import StudioError, digest, read_zip, verify_media, xml_root

MAX_ROWS = 100
MAX_COLS = 60
MAX_TEXT = 250_000


def _text(cell: object) -> str:
    if isinstance(cell, datetime) and cell.time().isoformat() == "00:00:00":
        cell = cell.date()
    value = (
        cell.isoformat()
        if isinstance(cell, date)
        else str(cell)
        if cell is not None
        else ""
    )
    if len(value) > 4000:
        raise StudioError("One cell contains more than 4,000 characters.")
    return value.strip()


def _excel(data: bytes) -> list[list[str]]:
    try:
        parts = read_zip(data, spreadsheet=True)
        if "/xl/workbook.xml" not in parts or any(
            name.lower().endswith(".bin") for name in parts
        ):
            raise StudioError("Choose a standard XLSX workbook without macros.")
        # A worksheet dimension can be stale. Reject distant populated cells before
        # openpyxl applies its iteration bounds, even after long gaps in the sheet.
        for path, content in parts.items():
            if not (path.startswith("/xl/worksheets/") and path.endswith(".xml")):
                continue
            for xml_row in xml_root(content).iterfind(".//{*}row"):
                if int(xml_row.get("r", "1")) > MAX_ROWS + 1 or len(xml_row) > MAX_COLS:
                    raise StudioError(
                        "Use up to 100 data rows and 60 columns per import."
                    )
                for xml_cell in xml_row:
                    address = xml_cell.get("r")
                    if address:
                        r, c = coordinate_to_tuple(address)
                        if r > MAX_ROWS + 1 or c > MAX_COLS:
                            raise StudioError(
                                "Use up to 100 data rows and 60 columns per import."
                            )
        book = load_workbook(
            io.BytesIO(data), read_only=True, keep_links=False, data_only=False
        )
        try:
            if len(book.worksheets) != 1:
                raise StudioError(
                    "Save the sheet you need as a single-sheet XLSX or CSV."
                )
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            rows: list[list[str]] = []
            for cells in sheet.iter_rows(max_col=MAX_COLS + 1):
                if len(rows) > MAX_ROWS:
                    raise StudioError("Use up to 100 data rows per import.")
                if any(c.data_type in ("f", "e") for c in cells):
                    raise StudioError(
                        "Replace formulas and error cells with values before importing."
                    )
                row = []
                for cell in cells:
                    # Preserve displayed leading zeroes for numeric product IDs and postal codes.
                    fmt = cell.number_format or ""
                    if isinstance(cell.value, int) and re.fullmatch(r"0{2,24}", fmt):
                        row.append(str(cell.value).zfill(len(fmt)))
                    else:
                        row.append(_text(cell.value))
                while row and not row[-1]:
                    row.pop()
                rows.append(row)
            return rows
        finally:
            book.close()
    except StudioError:
        raise
    except (
        InvalidFileException,
        BadZipFile,
        KeyError,
        AttributeError,
        IndexError,
        ValueError,
        TypeError,
        OSError,
        zlib.error,
    ) as exc:
        raise StudioError(
            "Unable to read the workbook. Try a single-sheet XLSX or UTF-8 CSV."
        ) from exc


SEPARATORS = {"comma": ",", "semicolon": ";", "tab": "\t"}


def _csv(data: bytes, sep: str) -> list[list[str]]:
    try:
        text = data.decode("utf-8-sig")
        if "\0" in text:
            raise StudioError("Use UTF-8 CSV without binary data.")
        stream = csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True)
        rows: list[list[str]] = []
        for row in stream:
            if len(rows) > MAX_ROWS or len(row) > MAX_COLS:
                raise StudioError("Use up to 100 data rows and 60 columns per import.")
            rows.append([_text(cell) for cell in row])
        return rows
    except (UnicodeError, csv.Error) as exc:
        raise StudioError(
            "Use a UTF-8 CSV with comma, semicolon or tab separators."
        ) from exc


def _pdf(data: bytes) -> list[dict]:
    verify_media(data, "document.pdf")
    try:
        with pdfplumber.open(io.BytesIO(data)) as doc:
            if len(doc.pages) > 40:
                raise StudioError("Split the document into files of 40 pages or less.")
            pages = []
            count = 0
            for i, page in enumerate(doc.pages):
                text = (page.extract_text() or "").strip()
                count += len(text)
                if count > MAX_TEXT:
                    raise StudioError("Choose a shorter extract of the datasheet.")
                if text:
                    pages.append({"page": i + 1, "text": text})
                page.close()
            if not pages:
                raise StudioError(
                    "No selectable text found. Choose a text PDF, or enter values manually."
                )
            return pages
    except StudioError:
        raise
    except Exception as exc:
        raise StudioError("Choose an unencrypted PDF with selectable text.") from exc


def source(data: bytes, fmt: str, *, separator: str | None = None) -> dict:
    if fmt == "pdf":
        return {"sha256": digest(data), "pages": _pdf(data)}
    if fmt != "csv":
        return _sheet(data, _excel(data))
    if separator is not None:
        if separator not in SEPARATORS:
            raise StudioError("Select comma, semicolon or tab.")
        return _sheet(data, _csv(data, SEPARATORS[separator]))

    # A single-column parse is possible for almost any text. Only compare
    # separators that actually split the header into multiple valid columns.
    candidates = []
    errors = []
    for sep in SEPARATORS.values():
        try:
            rows = _csv(data, sep)
            if rows and len(rows[0]) > 1:
                candidates.append(_sheet(data, rows))
        except StudioError as exc:
            errors.append(exc)
    if len(candidates) > 1:
        raise StudioError(
            "Select the CSV separator. More than one produces valid columns."
        )
    if candidates:
        return candidates[0]
    if errors:
        raise errors[0]
    return _sheet(data, _csv(data, ","))


def _sheet(data: bytes, rows: list[list[str]]) -> dict:
    if len(rows) < 2:
        raise StudioError("Include a header and at least one product row.")
    headers = rows[0]
    if (
        not headers
        or len(headers) > MAX_COLS
        or not all(headers)
        or len(set(value.casefold() for value in headers)) != len(headers)
    ):
        raise StudioError("Use up to 60 distinct, non-empty column names.")
    if any(len(row) > len(headers) for row in rows[1:]):
        raise StudioError(
            "A row has more cells than the header. Check the column separators."
        )
    if sum(len(cell) for row in rows for cell in row) > MAX_TEXT:
        raise StudioError(
            "Split large catalogues into smaller sheets of up to 250,000 characters."
        )
    return {
        "sha256": digest(data),
        "columns": headers,
        "rows": [row + [""] * (len(headers) - len(row)) for row in rows[1:]],
    }
