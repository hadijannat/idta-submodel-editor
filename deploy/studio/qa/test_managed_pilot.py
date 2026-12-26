# SPDX-License-Identifier: MPL-2.0
"""A complete browser round trip and an independent buyer verdict are both required."""

import base64
import unittest
from copy import deepcopy

import managed_pilot as pilot
from pilot_buyer import compare_inspection


class ManagedPilotTest(unittest.TestCase):
    def setUp(self):
        self.contract = {
            "name": "P05",
            "expected": {"product": "a" * 64, "order": "b" * 64, "files": 2},
            "agreement": base64.b64encode(b"terms").decode(),
        }
        self.download = {
            "name": "P05",
            "archive": base64.b64encode(b"zip").decode(),
            "explicit": 2,
            "ordinary": "c" * 64,
            "inspection": {
                "passed": True,
                "originalSource": "file",
                "requestMatch": "matched",
                "reader": {"status": "passed"},
                "original": {"sha256": "b" * 64},
                "input": {"sha256": pilot.digest(b"zip")},
                "sha256": "a" * 64,
            },
        }
        self.buyer = {
            "name": "P05",
            "productSha256": "a" * 64,
            "zipSha256": pilot.digest(b"zip"),
            "attachments": 2,
            "buyerZip": "matched",
            "sharedInspectionFields": "matched",
            "barePackage": "passed",
            "differentOrder": "refused",
            "agreementSha256": pilot.digest(b"terms"),
            "measurement": "matched",
            "differentUnit": "refused",
        }

    def test_same_product_and_same_original_required(self):
        for update in (
            {"name": "P04"},
            {"ordinary": "a" * 64},
            {"explicit": 0},
            {"explicit": True},
            {"archive": base64.b64encode(b"other").decode()},
        ):
            with self.assertRaises(ValueError):
                pilot.match_downloads([{**self.download, **update}], [self.contract])
        for key in ("original", "input"):
            altered = deepcopy(self.download)
            altered["inspection"][key]["sha256"] = "0" * 64
            with self.assertRaises(ValueError):
                pilot.match_downloads([altered], [self.contract])
        self.assertNotIn("archive", self.contract)

    def test_no_partial_results(self):
        for received, expected in (
            ([], []),
            ([], [self.contract]),
            ([self.download], []),
        ):
            with self.assertRaises(ValueError):
                pilot.match_downloads(received, expected)
        with self.assertRaises(ValueError):
            pilot.check_buyer([], [self.download], [self.contract])

    def test_require_attachments_and_negative_checks(self):
        controls = pilot.match_downloads([self.download], [self.contract])
        for key in self.buyer:
            with self.subTest(field=key), self.assertRaises(ValueError):
                pilot.check_buyer(
                    [{**self.buyer, key: None}], [self.download], controls
                )
        [checked] = pilot.check_buyer([self.buyer], [self.download], controls)
        self.assertEqual(checked["orderSha256"], "b" * 64)
        self.assertEqual(checked["explicitOrderDefaults"], 2)
        self.assertNotIn("archive", checked)

    def test_unchanged_product_when_defaults_were_explicit(self):
        same = dict(self.download, ordinary="a" * 64, explicit=0)
        controls = pilot.match_downloads([same], [dict(self.contract, agreement=None)])
        for field in ("measurement", "agreementSha256", "differentUnit"):
            self.buyer.pop(field)
        [row] = pilot.check_buyer([self.buyer], [same], controls)
        self.assertEqual(row["initialProductSha256"], row["productSha256"])

    def test_compare_every_shared_verdict_field(self):
        saved = dict(self.download["inspection"], checkedAt="2026-01-01T10:00:00Z")
        installed = dict(saved, checkedAt="2026-01-01T10:10:00+00:00")
        installed.pop("originalSource")
        compare_inspection(saved, installed)
        for change in (
            {"originalSource": "saved"},
            {"passed": 1},
            {"reader": {"status": "unavailable"}},
            {"extra": 1},
            {"checkedAt": "2026-01-01T10:10:00"},
        ):
            with self.assertRaises(ValueError):
                compare_inspection({**saved, **change}, installed)
        with self.assertRaises(ValueError):
            compare_inspection(installed, installed)
