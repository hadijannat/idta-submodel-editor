import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook

from app.services.mapper.parsers import DatasetReader


def _write_workbook(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Products"
    sheet.append(["Name", "Weight", "Active"])
    sheet.append(["Widget", 12.5, True])
    sheet.append(["Gadget", 7, False])

    summary = workbook.create_sheet("Summary")
    summary.append(["Total"])
    summary.append([2])

    workbook.save(path)


def test_dataset_reader_lists_xlsx_sheets(tmp_path: Path) -> None:
    workbook_path = tmp_path / "sample.xlsx"
    _write_workbook(workbook_path)

    reader = DatasetReader(workbook_path, file_type="xlsx")

    assert reader.list_sheets() == [
        ("Products", 3, 3),
        ("Summary", 2, 1),
    ]


def test_dataset_reader_reads_xlsx_rows_from_selected_sheet(tmp_path: Path) -> None:
    workbook_path = tmp_path / "sample.xlsx"
    _write_workbook(workbook_path)

    reader = DatasetReader(workbook_path, file_type="xlsx", sheet="Products")

    assert reader.read_rows(max_rows=3) == [
        ["Name", "Weight", "Active"],
        ["Widget", 12.5, True],
        ["Gadget", 7, False],
    ]


def test_workbook_with_an_entity_declaration_is_refused(tmp_path):
    """openpyxl refuses entities only while defusedxml is installed."""
    plain, crafted = tmp_path / "plain.xlsx", tmp_path / "crafted.xlsx"
    workbook = Workbook()
    workbook.active.append(["name"])
    workbook.save(plain)
    with zipfile.ZipFile(plain) as source, zipfile.ZipFile(crafted, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data = b'<!DOCTYPE worksheet [<!ENTITY a "text">]>' + data[data.index(b"<worksheet"):]
            target.writestr(name, data)

    assert DatasetReader(plain, "xlsx").read_rows() == [["name"]]
    with pytest.raises(ValueError, match="could not read worksheets"):
        DatasetReader(crafted, "xlsx").read_rows()
