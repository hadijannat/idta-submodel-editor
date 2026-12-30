"""Dataset readers for Smart Mapper."""

from __future__ import annotations

import csv
import io
import re
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import BinaryIO, Iterable

try:
    import openpyxl
except ImportError:  # pragma: no cover - optional dependency
    openpyxl = None


def normalize_header(value: str) -> str:
    normalized = re.sub(r"[^0-9a-zA-Z]+", "_", value.strip().lower())
    return re.sub(r"_+", "_", normalized).strip("_")


class DatasetReader:
    def __init__(
        self,
        file_path: Path,
        file_type: str,
        sheet: str | None = None,
        header_row: int = 1,
        *,
        contents: bytes | None = None,
    ) -> None:
        self.file_path = file_path
        self.file_type = file_type
        self.sheet = sheet
        self.header_row = header_row
        self._contents = contents

    def _open(self) -> BinaryIO:
        """Read the exact upload already examined by the service, if available."""
        if self._contents is not None:
            return io.BytesIO(self._contents)
        return self.file_path.open("rb")

    def list_sheets(self) -> list[tuple[str, int | None, int | None]]:
        if self.file_type == "csv":
            return [(self.file_path.name, None, None)]
        if openpyxl is None:
            return []
        with self._open() as raw, closing(
            openpyxl.load_workbook(raw, read_only=True, data_only=True)
        ) as wb:
            # Chart sheets have no rows. Only wb.worksheets leaves them out.
            return [(ws.title, ws.max_row, ws.max_column) for ws in wb.worksheets]

    def iter_rows(self) -> Iterable[list[object | None]]:
        if self.file_type == "csv":
            return self._iter_csv()
        return self._iter_xlsx()

    def read_rows(self, max_rows: int | None = None) -> list[list[object | None]]:
        rows = []
        for idx, row in enumerate(self.iter_rows(), start=1):
            rows.append(row)
            if max_rows is not None and idx >= max_rows:
                break
        return rows

    def _iter_csv(self) -> Iterable[list[object | None]]:
        with self._open() as raw:
            sample = raw.read(8192)
            raw.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample.decode("utf-8", errors="ignore"))
            except csv.Error:
                dialect = csv.get_dialect("excel")

            with io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as handle:
                for row in csv.reader(handle, dialect):
                    yield [cell if cell != "" else None for cell in row]

    def _iter_xlsx(self) -> Iterable[list[object | None]]:
        if openpyxl is None:
            raise RuntimeError("openpyxl is required to parse .xlsx files")
        with self._open() as raw, closing(
            openpyxl.load_workbook(raw, read_only=True, data_only=True)
        ) as wb:
            ws = wb[self.sheet] if self.sheet else wb.worksheets[0]
            for row in ws.iter_rows(values_only=True):
                yield list(row)


def infer_value_type(value: object) -> str:
    if value is None:
        return "empty"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, (datetime, date)):
        return "date"
    text = str(value).strip()
    if not text:
        return "empty"
    lowered = text.lower()
    if lowered in {"true", "false", "yes", "no", "0", "1"}:
        return "boolean"
    try:
        float(text.replace(",", ""))
        return "number"
    except ValueError:
        pass
    try:
        datetime.fromisoformat(text)
        return "date"
    except ValueError:
        return "string"


def summarize_types(values: list[object | None]) -> str:
    types = {infer_value_type(v) for v in values if infer_value_type(v) != "empty"}
    if not types:
        return "empty"
    if len(types) == 1:
        return types.pop()
    return "mixed"


def build_examples(values: list[object | None], limit: int = 5) -> list[str]:
    seen: set[str] = set()
    examples: list[str] = []
    for value in values:
        if value is None:
            continue
        text = str(value)
        if text in seen:
            continue
        seen.add(text)
        examples.append(text)
        if len(examples) >= limit:
            break
    return examples
