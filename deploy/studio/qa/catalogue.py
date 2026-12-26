# SPDX-License-Identifier: MPL-2.0
"""Import CSV and XLSX, reopen browser storage and inspect the downloaded AASX files."""

from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from catalogue_buyer import digest, require
from lab import KEYCLOAK, Lab
from rehearse import AXE, FRONTEND, ROOT, image_id, lab_config

ASSETS = FRONTEND / "public/studio-assets"


def products(mixed=False):
    with (ASSETS / "example-catalogue.csv").open(
        encoding="utf-8-sig", newline=""
    ) as file:
        first = next(csv.DictReader(file))
    rows = []
    for i in range(1, 9 if mixed else 101):
        row = {key: value.replace("402", str(400 + i)) for key, value in first.items()}
        row["postal_code"] = "0" + str(1000 + i)
        row["manufacturer_en"] = f"Example Pumps, Plant {i}"
        row["city_en"] = "Köln"
        rows.append(row)
    if mixed:
        rows[1]["serial_number"] = ""
        rows[3]["global_asset_id"] = rows[4]["global_asset_id"]
        rows[5]["asset_kind"] = "Unknown"
        rows[7]["logo"] = "omitted.svg"
    return rows


def spreadsheet(mixed=False):
    from openpyxl import Workbook

    rows = products(mixed)
    cells = [list(rows[0]), *[list(row.values()) for row in rows]]
    if mixed:
        workbook = Workbook()
        for row in cells:
            workbook.active.append(row)
        stream = io.BytesIO()
        workbook.save(stream)
        data = stream.getvalue()
        name = "mixed.xlsx"
    else:
        text = io.StringIO()
        csv.writer(text).writerows(cells)
        data = text.getvalue().encode("utf-8-sig")
        name = "hundred.csv"
    expected = {str(number): row for number, row in enumerate(rows, 2)}
    if mixed:
        for number, reason in {
            3: "buyer",
            5: "identity",
            6: "identity",
            7: "input",
            9: "input",
        }.items():
            expected[str(number)]["blocked"] = reason
    sheet = {
        "name": name,
        "rows": len(rows),
        "contents": base64.b64encode(data).decode(),
    }
    return sheet, expected


def update_sheets() -> list[dict]:
    first, second, third = products()[:3]
    changed = {
        **first,
        "postal_code": "00999",
        "manufacturer_en": "Alternate pump works",
    }
    result = []
    for name, rows in (
        ("original.csv", [first]),
        ("changed.csv", [changed, second]),
        ("another.csv", [third]),
    ):
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=list(first))
        writer.writeheader()
        writer.writerows(rows)
        result.append(
            {
                "name": name,
                "contents": base64.b64encode(
                    text.getvalue().encode("utf-8-sig")
                ).decode(),
            }
        )
    return result


def exercise(image: str, verifier: Path):
    if not AXE.is_file():
        raise FileNotFoundError("Run npm ci in frontend before the rehearsal.")
    current = image_id(image)
    cases = [spreadsheet(), spreadsheet(mixed=True)]
    proof = {
        "started": datetime.now(UTC).isoformat(),
        "image": current,
        "identity": KEYCLOAK,
        "scope": "Local Studio. Synthetic Buyer A v1 nameplates. Transfer into fresh browser profiles, reload, then export. Independent wheel installation on the same host.",
    }
    with Lab() as lab:
        lab.start_web(current)
        request = dict(
            lab_config(lab),
            axe=str(AXE),
            sheets=[sheet for sheet, _ in cases],
            updateSheets=update_sheets(),
        )
        result = subprocess.run(
            ["node", str(FRONTEND / "scripts/catalogue-studio-web.mjs")],
            cwd=ROOT,
            check=False,
            input=json.dumps(request),
            text=True,
            capture_output=True,
            timeout=240,
        )
        if result.returncode:
            stage = next(
                (
                    x
                    for x in result.stderr.splitlines()
                    if x.startswith("Catalogue exercise failed at ")
                ),
                "Browser step failed.",
            )
            raise RuntimeError(stage)
        report = json.loads(result.stdout)
    proof["browser"] = report["browser"]
    proof["cases"] = []
    parts = {
        "/aasx/files/" + name: digest((ASSETS / name).read_bytes())
        for name in ("company-logo.svg", "test-marking.svg")
    }
    for item, (sheet, expected) in zip(report["cases"], cases, strict=True):
        require(item["name"] == sheet["name"], "Wrong source sheet.")
        payload = {"expected": expected, "parts": parts, "archive": item.pop("archive")}
        output = subprocess.run(
            [str(verifier), "-I", str(Path(__file__).with_name("catalogue_buyer.py"))],
            input=json.dumps(payload),
            text=True,
            stdout=subprocess.PIPE,
            timeout=180,
            check=True,
        )
        proof["cases"].append({**item, **json.loads(output.stdout)})
    proof["finished"] = datetime.now(UTC).isoformat()
    proof["sourceOrderPreserved"] = all(case["sourceOrder"] for case in proof["cases"])
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument(
        "--buyer-python",
        type=Path,
        required=True,
        help="Python from a separate verifier installation.",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    proof = exercise(args.image, args.buyer_python)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(proof, file, indent=2)
        file.write("\n")
    if not proof["sourceOrderPreserved"]:
        raise SystemExit("The catalogue order changed after reload.")


if __name__ == "__main__":
    main()
