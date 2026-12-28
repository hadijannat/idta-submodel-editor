# SPDX-License-Identifier: MPL-2.0
"""Exercise the synthetic buyer's row checks without a browser or external services."""

import base64
import csv
import io
import json
import unittest
import zipfile

from catalogue import spreadsheet, update_sheets
from catalogue_buyer import BUYER, contents, digest
from openpyxl import load_workbook


class CatalogueTest(unittest.TestCase):
    def test_synthetic_inputs_keep_unicode_quoted_fields_and_leading_zeroes(self):
        full, rows = spreadsheet()
        raw = base64.b64decode(full["contents"])
        csv_rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        self.assertEqual(len(csv_rows), 100)
        self.assertEqual(csv_rows, list(rows.values()))
        self.assertEqual(len({r["global_asset_id"] for r in csv_rows}), 100)
        self.assertEqual(csv_rows[0]["manufacturer_en"], "Example Pumps, Plant 1")
        self.assertEqual(csv_rows[-1]["postal_code"], "01100")
        self.assertEqual(csv_rows[-1]["city_en"], "Köln")

    def test_undo_exercises_one_update_one_create_and_one_distinct_import(self):
        def read(sheet):
            raw = base64.b64decode(sheet["contents"]).decode("utf-8-sig")
            return list(csv.DictReader(io.StringIO(raw)))

        (old,), (changed, added), (third,) = map(read, update_sheets())
        difference = {key for key, value in old.items() if changed[key] != value}
        self.assertEqual(difference, {"postal_code", "manufacturer_en"})
        self.assertEqual(changed["postal_code"], "00999")
        for field in ("global_asset_id", "shell_id", "submodel_id"):
            self.assertEqual(len({row[field] for row in [old, added, third]}), 3)

    def test_workbook_has_eight_rows_and_exactly_five_expected_refusals(self):
        mixed, rows = spreadsheet(True)
        book = load_workbook(io.BytesIO(base64.b64decode(mixed["contents"])))
        values = list(book.active.values)
        self.assertEqual(len(values), 9)
        self.assertEqual(
            [k for k, v in rows.items() if "blocked" in v], ["3", "5", "6", "7", "9"]
        )
        self.assertIsNone(values[2][values[0].index("serial_number")])
        self.assertEqual(rows["5"]["global_asset_id"], rows["6"]["global_asset_id"])

    def test_manifest_cannot_hide_a_lost_product_or_silently_deliver_a_blocked_row(
        self,
    ):
        sample = b"test product"
        name = "001-First.aasx"
        success = {
            "index": 1,
            "label": "First",
            "sourceRow": 2,
            "file": name,
            "report": {
                "buyer": BUYER,
                "issues": [],
                "ready": True,
                "roundtrip": True,
                "size": len(sample),
                "sha256": digest(sample),
            },
        }
        refused = {
            "index": 2,
            "label": "Second",
            "sourceRow": 3,
            "report": {
                "ready": False,
                "issues": [{"severity": "error", "group": "input"}],
            },
        }
        expected = {"2": {"unit": "First"}, "3": {"unit": "Second", "blocked": "input"}}

        def read(entries, extra=False, product=sample):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr("manifest.json", json.dumps({"products": entries}))
                archive.writestr(name, product)
                if extra:
                    archive.writestr("unlisted.aasx", sample)
            with zipfile.ZipFile(buffer) as archive:
                return list(contents(archive, expected))

        self.assertEqual([r[-1] for r in read([success, refused])], [sample, None])
        for check in (
            lambda: read([success]),
            lambda: read([success, dict(refused, sourceRow=2)]),
            lambda: read([success, dict(refused, file=name)]),
            lambda: read([success, refused], extra=True),
            lambda: read([success, refused], product=b"other product"),
            lambda: read([dict(success, index=2), refused]),
        ):
            with self.assertRaises(ValueError):
                check()
