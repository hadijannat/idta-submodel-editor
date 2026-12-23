# SPDX-License-Identifier: MPL-2.0
"""Synthetic IEC CDD TSTM fixture generator (test-only dependency: xlwt==1.3.0)."""

import io
import json
import zipfile
from pathlib import Path

import xlwt

OUT = Path(__file__).parent
P = "0112/2///99999_7#"
DT = (1980, 1, 1, 0, 0, 0)
RELEASE = {"format": "iec-cdd-tstm/1", "release": "lab-1"}

CLASS_HDR = [
    "MDC_P001_5",
    "MDC_P002_1",
    "MDC_P002_2",
    "MDC_P004_1.en",
    "MDC_P004_1.de",
    "MDC_P005.en",
    "MDC_P010",
    "MDC_P014",
    "MDC_P090",
]
CLASS_ROWS = [
    # Versions: one stored as text "001", one as the number 1.
    # The revision "7" is populated but must be ignored for the IRDI.
    [
        P + "ZZZ001",
        "001",
        "7",
        "FictionBase",
        "FiktionBasis",
        "Synthetic base class.",
        "",
        "(" + P + "ZZZ011)",
        "",
    ],
    [
        P + "ZZZ002",
        1,
        "",
        "FictionSub",
        "FiktionUnter",
        "Synthetic subclass.",
        P + "ZZZ001",
        "",
        "{" + P + "ZZZ012}",
    ],
]
PROP_HDR = [
    "MDC_P001_6",
    "MDC_P002_1",
    "MDC_P002_2",
    "MDC_P004_1.de",
    "MDC_P004_1.en",
    "MDC_P005.en",
    "MDC_P005.de",
    "MDC_P022",
    "MDC_P023",
    "MDC_P041",
]
PROP_ROWS = [
    [
        P + "ZZZ011",
        "001",
        "",
        "FiktionLaenge",
        "FictionLength",
        "Synthetic length.",
        "Synthetische Laenge.",
        "REAL_MEASURE_TYPE",
        "mm",
        P + "ZZZ099#001",
    ],
    [
        P + "ZZZ012",
        "001",
        "",
        "FiktionFarbe",
        "FictionColour",
        "Synthetic colour.",
        "Synthetische Farbe.",
        "STRING_TYPE",
        "",
        "",
    ],
]


def xls(header, rows, formula_at=None):
    wb = xlwt.Workbook()
    ws = wb.add_sheet("export")
    ws.write(0, 0, "synthetic comment row")
    ws.write(1, 0, "#PROPERTY_ID")
    for i, h in enumerate(header):
        ws.write(1, i + 1, h)
    for r, row in enumerate(rows, start=2):
        ws.write(r, 0, "")
        for i, v in enumerate(row):
            ws.write(r, i + 1, v)
    if formula_at:
        ws.write(*formula_at, xlwt.Formula("1+1"))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def write_zip(name, formula):
    members = {
        "release.json": json.dumps(RELEASE, sort_keys=True).encode(),
        "export_class_TSTM-LAB.xls": xls(
            CLASS_HDR, CLASS_ROWS, (0, 1) if formula else None
        ),
        "export_property_TSTM-LAB.xls": xls(PROP_HDR, PROP_ROWS),
    }
    with zipfile.ZipFile(OUT / name, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname, data in members.items():
            info = zipfile.ZipInfo(fname, date_time=DT)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)


if __name__ == "__main__":
    write_zip("fiction.cdd.zip", formula=False)
    write_zip("formula.cdd.zip", formula=True)
