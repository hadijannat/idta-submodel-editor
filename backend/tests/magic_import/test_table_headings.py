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
    columns = len(rows[0])
    table = [[title, "", ""][:columns], *rows] if title else rows
    for i, row in enumerate(table):
        for x, text in zip((72, 220, 340), row):
            if text:
                page.insert_text((x, 110 + i * 22), text)
    if lines:
        top, bottom, right = 95, 95 + len(table) * 22, (340, 440)[columns - 2]
        for i in range(len(table) + 1):
            page.draw_line((67, top + i * 22), (right, top + i * 22))
        for x in (67, right):
            page.draw_line((x, top), (x, bottom))
        for x in (215, 335)[: columns - 1]:  # The title spans all columns
            page.draw_line((x, top + (22 if title else 0)), (x, bottom))
    path = tmp_path / "table.pdf"
    doc.save(path)
    doc.close()
    tables = TableExtractor().extract_tables(path).tables
    assert [table.cols for table in tables] == [columns]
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


PAIRS = [("Description", "Motor controller"), ("Rated voltage", "24 V"), ("Cable type", "Data"), ("Housing", "Steel")]


@pytest.mark.parametrize("lines", [False, True], ids=["no lines", "lines"])
@pytest.mark.parametrize("title", [None, "Technical data"], ids=["no title", "title"])
@pytest.mark.parametrize(
    "headings",
    [[], [("Property", "Value")], [("Merkmal", "Wert")], [("Item", "DESCRIPTION")]],
    ids=["no headings", "English", "German", "capitals"],
)
def test_two_columns_list_every_pair_but_not_the_headings(headings, title, lines, tmp_path):
    assert suggestions(tmp_path, [*headings, *PAIRS], title, lines) == PAIRS


@pytest.mark.parametrize("heading", ["Property", ""], ids=["both headings", "first empty"])
def test_only_one_row_is_taken_for_the_headings(heading, tmp_path):
    pairs = [("Cable type", "Data"), ("Rated voltage", "24 V"), ("Housing", "Steel")]

    rows = [(heading, "Value"), *pairs, ("", "without a label")]
    assert suggestions(tmp_path, rows, lines=True) == pairs


def test_a_document_type_in_the_first_row_is_no_heading(tmp_path):
    pairs = [("Document type", "Specification"), ("Rated voltage", "24 V")]

    assert suggestions(tmp_path, pairs, lines=True) == pairs
