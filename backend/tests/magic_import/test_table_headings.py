"""Suggestions from a table must name the heading of their own column."""

from pathlib import Path

import fitz
import pytest

from app.services.magic_import.table_extractor import TableExtractor
from app.services.magic_import.tasks import _build_unmapped_findings

VALUES = [
    ["Rated voltage", "24 V", "230 V"],
    ["Rated current", "1.5 A", "16 A"],
    ["Net weight", "2 kg", "12 kg"],
]


def suggestions(tmp_path: Path, rows, title=None, lines=False):
    """(heading, value) of each suggestion for a table in a PDF."""
    doc = fitz.open()
    page = doc.new_page()
    table = [[title, "", ""], *rows] if title else rows
    for i, row in enumerate(table):
        for x, text in zip((72, 220, 340), row):
            if text:
                page.insert_text((x, 110 + i * 22), text)
    if lines:
        top, bottom = 95, 95 + len(table) * 22
        for i in range(len(table) + 1):
            page.draw_line((67, top + i * 22), (440, top + i * 22))
        for x in (67, 440):
            page.draw_line((x, top), (x, bottom))
        for x in (215, 335):  # The title spans all columns
            page.draw_line((x, top + (22 if title else 0)), (x, bottom))
    path = tmp_path / "table.pdf"
    doc.save(path)
    doc.close()
    tables = TableExtractor().extract_tables(path).tables
    assert [table.cols for table in tables] == [3]
    return [(finding.context, finding.value) for finding in _build_unmapped_findings([], tables, [])]


@pytest.mark.parametrize("lines", [False, True], ids=["no lines", "lines"])
@pytest.mark.parametrize("title", [None, "Technical data"], ids=["no title", "title"])
@pytest.mark.parametrize(
    "headings",
    [["Property", "Model A", "Model B"], ["", "Model A", "Model B"], ["Property", "", "Model B"]],
    ids=["all headings", "first empty", "middle empty"],
)
def test_values_are_listed_under_their_own_heading(headings, title, lines, tmp_path):
    expected = [
        (heading, row[column])
        for column, heading in enumerate(headings)
        if heading
        for row in VALUES
    ]

    assert suggestions(tmp_path, [headings, *VALUES], title, lines) == expected


def test_two_title_lines_are_not_headings(tmp_path):
    headings = ["Property", "Model A", "Model B"]
    rows = [["Data sheet", "", ""], headings, *VALUES]

    assert suggestions(tmp_path, rows, title="ACME GmbH") == [
        (heading, row[column]) for column, heading in enumerate(headings) for row in VALUES
    ]


def test_a_table_without_headings_or_values_gives_no_suggestions(tmp_path):
    rows = [["A", "", ""], ["", "B", ""], ["", "", "C"], ["D", "", ""]]

    assert suggestions(tmp_path, rows, lines=True) == []
