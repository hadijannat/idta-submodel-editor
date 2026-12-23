"""A table cell must hold the whole text, however the table is drawn."""

from pathlib import Path

import fitz
import pytest

from app.services.magic_import.table_extractor import TableExtractor

ROWS = [
    ["Property", "Value"],
    ["Manufacturer", "ACME GmbH"],
    ["Warranty", "24 months"],
    ["Housing", "Stainless steel 1.4404"],
    ["Mass", "12.5 kg"],
    ["Address", "Industriestrasse 12, 12345 Musterstadt, Germany"],
]
LEFT = [72, 220, 540]
TOP = 110
HEIGHT = 22
FONT = fitz.Font("helv")
BLUE = (0.85, 0.9, 1)


def draw(rows, left=LEFT, style="no lines", align_right=False, single_words=False):
    """A page with a title and a table. `left` also holds the right border."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Technical data sheet for the product")
    right_border, bottom = left[-1] - 5, TOP + len(rows) * HEIGHT - 15
    for i, row in enumerate(rows):
        top = TOP + i * HEIGHT - 15
        for j, text in enumerate(row):
            box = fitz.Rect(left[j] - 5, top, left[j + 1] - 5, top + HEIGHT)
            if style == "boxes":
                page.draw_rect(box)
            if style == "striped" and (i == 0 or i % 2):
                page.draw_rect(box, color=None, fill=BLUE)
            x = left[j]
            if align_right and j:
                x = left[j + 1] - 10 - FONT.text_length(text, 11)
            for part in text.split(" ") if single_words else [text]:
                page.insert_text((x, TOP + i * HEIGHT), part)
                x += FONT.text_length(part + " ", 11)
        if style in ("rules", "bars"):
            page.draw_rect(
                fitz.Rect(67, top - 0.3, right_border, top + 0.3), color=None, fill=(0, 0, 0)
            )
    if style == "bars":
        page.draw_rect(
            fitz.Rect(67, bottom - 0.3, right_border, bottom + 0.3), color=None, fill=(0, 0, 0)
        )
        for x in left:
            page.draw_rect(
                fitz.Rect(x - 5.3, TOP - 15, x - 4.7, bottom), color=None, fill=(0, 0, 0)
            )
    return doc


def read(doc, tmp_path: Path):
    path = tmp_path / "table.pdf"
    doc.save(path)
    doc.close()
    (table,) = TableExtractor().extract_tables(path).tables
    return table


def rows_of(table):
    return TableExtractor().get_table_rows(table)


@pytest.mark.parametrize("single_words", [False, True], ids=["phrases", "single words"])
@pytest.mark.parametrize("style", ["boxes", "bars", "rules", "striped", "no lines"])
def test_values_are_complete_however_the_table_is_drawn(style, single_words, tmp_path):
    table = read(draw(ROWS, style=style, single_words=single_words), tmp_path)

    assert rows_of(table)[-len(ROWS) :] == ROWS


@pytest.mark.parametrize("align_right", [False, True])
def test_columns_stay_apart(align_right, tmp_path):
    rows = [
        ["Type", "Voltage", "Current", "Weight"],
        ["A 100", "24 V DC", "1.5 A", "0.8 kg"],
        ["A 200 S", "230 V AC", "16 A max", "12.5 kg"],
        ["B 300 long", "400 V AC", "32 A", "104 kg"],
    ]
    table = read(draw(rows, [72, 170, 270, 370, 470], align_right=align_right), tmp_path)

    assert rows_of(table)[-len(rows) :] == rows


def test_text_around_a_table_is_not_cut(tmp_path):
    doc = draw(ROWS)
    sentences = [
        "The housing is made of stainless steel and resists common cleaning",
        "agents. Mount the device in a dry place and keep the vents free at",
        "all times. Only trained staff may open the cover, because parts inside",
    ]
    for i, sentence in enumerate(sentences):
        doc[0].insert_text((72, 270 + i * 14), sentence)
    rows = rows_of(read(doc, tmp_path))

    assert [row for row in rows if row in ROWS] == ROWS
    assert [sentence for row in rows for sentence in row if sentence in sentences] == sentences


@pytest.mark.parametrize("x", [20, 430], ids=["left", "right"])
def test_text_beside_a_table_does_not_become_part_of_it(x, tmp_path):
    doc = draw(ROWS[:5])
    doc[0].insert_text((x, TOP + HEIGHT), "Note 4")
    doc[0].insert_text((x, TOP + 1.5 * HEIGHT), "(new)")

    assert rows_of(read(doc, tmp_path))[-5:] == ROWS[:5]


def test_a_wide_gap_in_a_cell_does_not_move_the_next_values(tmp_path):
    rows = [
        ["Electrical data", "Value", "Unit"],
        ["Rated voltage", "24", "V"],
        ["Rated current", "1.5", "A"],
        ["Power", "36", "W"],
        ["Frequency", "50", "Hz"],
    ]
    doc = draw(rows, [72, 260, 330, 400])
    doc[0].insert_text((170, TOP + HEIGHT), "Un")
    rows[1][0] += " Un"

    assert rows_of(read(doc, tmp_path))[-len(rows) :] == rows


def test_values_close_to_their_labels_stay_apart(tmp_path):
    rows = [
        ["Rated operational voltage", "400 V"],
        ["Rated operational current", "16 A"],
        ["Mechanical service life", "10 a"],
        ["Rated insulation voltage", "690 V"],
    ]
    value_x = 72 + max(FONT.text_length(label, 11) for label, _ in rows) + 9

    assert rows_of(read(draw(rows, [72, value_x, 400]), tmp_path))[-len(rows) :] == rows


def draw_with_gap(rows, gap, size):
    """Left-aligned columns, `gap` points apart at the longest text."""
    doc = fitz.open()
    page = doc.new_page()
    x = 72
    for column in zip(*rows):
        for i, text in enumerate(column):
            page.insert_text((x, TOP + i * HEIGHT), text, fontsize=size)
        x += max(FONT.text_length(text, size) for text in column) + gap
    return doc


@pytest.mark.parametrize(
    ("size", "gap", "rows"),
    [
        (
            11,
            9,
            [
                ["TYPE", "VOLTAGE", "CURRENT", "MASS"],
                ["A100", "24 V", "1.5 A", "2 kg"],
                ["B200", "230 V", "16 A", "12 kg"],
                ["C300", "400 V", "32 A", "104 kg"],
            ],
        ),
        (
            9,
            6,
            [["Size", "d1", "d2", "d3"], ["15", "70", "85", "90"], ["20", "75", "90", "95"], ["25", "80", "95", "99"]],
        ),
    ],
    ids=["capital headings", "whole numbers"],
)
def test_narrow_columns_stay_apart(size, gap, rows, tmp_path):
    assert rows_of(read(draw_with_gap(rows, gap, size), tmp_path)) == rows


@pytest.mark.parametrize("unit", ["", " A"], ids=["digits only", "digits and one letter"])
def test_narrow_columns_stay_apart_in_a_bold_font_for_values(unit, tmp_path):
    values = [["15", "70", "85", "90"], ["20", "75", "90", "95"], ["25", "80", "95", "99"]]
    rows = [["Size", "d1", "d2", "d3"], *([value + unit for value in row] for row in values)]
    column = fitz.Font("hebo").text_length(rows[1][0], 9) + 6
    doc = fitz.open()
    page = doc.new_page()
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            page.insert_text(
                (72 + j * column + (j > 0) * 10, TOP + i * HEIGHT),
                text,
                fontsize=9,
                fontname="helv" if i == 0 else "hebo",
            )

    assert rows_of(read(doc, tmp_path)) == rows


def test_a_large_value_stays_in_the_row_of_its_label(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    for i, (label, value) in enumerate(ROWS[1:5]):
        page.insert_text((72, TOP + i * 40), label, fontsize=9)
        page.insert_text((220, TOP + i * 40), value, fontsize=24)

    assert rows_of(read(doc, tmp_path)) == ROWS[1:5]


def test_a_slightly_shifted_value_without_a_label_keeps_its_column(tmp_path):
    rows = [
        ["Maker", "ACME GmbH"],
        ["", "Musterstadt"],
        ["Colour", "Light grey"],
        ["Mass", "12.5 kg"],
        ["Depth", "40 mm"],
        ["Width", "80 mm"],
    ]
    doc = fitz.open()
    page = doc.new_page()
    for i, (label, value) in enumerate(rows):
        page.insert_text((72, TOP + i * HEIGHT), label or " ")
        page.insert_text((220 if i < 3 else 224, TOP + i * HEIGHT), value)

    assert rows_of(read(doc, tmp_path)) == rows


def test_right_aligned_labels_are_complete(tmp_path):
    rows = [["Rated voltage", "24 V"], ["Rated current", "16 A"], ["Mechanical life", "10 a"], ["Mass", "5 kg"]]
    doc = fitz.open()
    page = doc.new_page()
    for i, (label, value) in enumerate(rows):
        page.insert_text((205 - FONT.text_length(label, 11), TOP + i * HEIGHT), label)
        page.insert_text((220, TOP + i * HEIGHT), value)
    table = read(doc, tmp_path)

    assert rows_of(table) == rows
    longest = max(FONT.text_length(label, 11) for label, _ in rows)
    assert table.bbox.x0 * 595 == pytest.approx(205 - longest, abs=1)


def test_words_in_a_typewriter_font_stay_together(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    for i, row in enumerate(ROWS):
        for x, text in zip(LEFT, row):
            page.insert_text((x, TOP + i * HEIGHT), text, fontname="cour", fontsize=12)

    assert rows_of(read(doc, tmp_path)) == ROWS


def test_a_line_with_different_fonts_keeps_its_order(tmp_path):
    rows = [["Step", "Tests", "Commit"], ["One", "4,970", ""], ["Two", "5,003", ""], ["Three", "5,039", ""]]
    commits = ["608394b", "301d62d", "ca2c90f"]
    doc = draw(rows, [72, 300, 180, 400])
    for i, commit in enumerate(commits, 1):
        doc[0].insert_text((180, TOP + i * HEIGHT), commit, fontsize=6)

    expected = [["Step", "Commit", "Tests"]] + [
        [row[0], commit, row[1]] for row, commit in zip(rows[1:], commits)
    ]
    assert rows_of(read(doc, tmp_path))[-4:] == expected


def test_the_marked_area_covers_the_whole_value(tmp_path):
    table = read(draw(ROWS), tmp_path)

    width = 72 + 148 + FONT.text_length(ROWS[-1][1], 11)
    assert table.bbox.x1 * 595 == pytest.approx(width, abs=2)


def test_key_value_pairs_hold_the_whole_value(tmp_path):
    table = read(draw(ROWS), tmp_path)
    pairs = {key: value for key, value, _ in TableExtractor().get_key_value_pairs(table)}

    assert {key: pairs.get(key) for key, _ in ROWS[1:]} == dict(ROWS[1:])


def test_empty_rows_do_not_use_up_the_text_for_the_ai(tmp_path):
    table = read(draw(ROWS), tmp_path)
    (text,) = TableExtractor().table_to_snippets(table, max_rows=len(ROWS) + 1)

    assert text.splitlines()[-1] == " | ".join(ROWS[-1])
