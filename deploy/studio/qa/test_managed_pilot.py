# SPDX-License-Identifier: MPL-2.0
"""A complete browser round trip and an independent buyer verdict are both required."""

import base64
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import managed_pilot as pilot
from pilot_buyer import combined_verdict, compare_inspection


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
            "combinedReports": "matched",
            "changedDeliveryUnit": "refused",
            "differentUnit": "refused",
        }

    def test_receipt_inputs_bind_the_browser_delivery_and_exact_terms(self):
        order = base64.b64encode(b"request").decode()
        plan = dict(self.contract, original=order)
        installed = Path("/separate/buyer/bin/python")
        proof = {
            "originalSha256": "b" * 64,
            "productSha256": "a" * 64,
            "deliverySha256": pilot.digest(b"zip"),
            "agreementSha256": pilot.digest(b"terms"),
            "attachments": 2,
        }
        cases = pilot.match_downloads([self.download], [plan])
        with tempfile.TemporaryDirectory() as work:
            wheel = Path(work) / "buyer.whl"
            wheel.write_bytes(b"wheel bytes")
            with self.assertRaises(ValueError):
                pilot.receipt_inputs(installed, wheel, [])
            with patch("file_receipt.installed_check", return_value=proof) as check:
                status = pilot.receipt_inputs(installed, wheel, cases)
                self.assertEqual(status["wheelSha256"], pilot.digest(b"wheel bytes"))
                self.assertEqual(status["checks"], [dict(proof, name="P05")])
                check.assert_called_once_with(
                    installed,
                    {
                        "verifier.whl": b"wheel bytes",
                        "order.json": b"request",
                        "delivery.zip": b"zip",
                        "agreement.json": b"terms",
                    },
                )
                for key in proof:
                    check.return_value = {**proof, key: None}
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        pilot.receipt_inputs(installed, wheel, cases)
                check.return_value = dict(proof, agreementSha256=None)
                pilot.receipt_inputs(installed, wheel, [dict(cases[0], agreement=None)])
                self.assertNotIn("agreement.json", check.call_args.args[1])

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
        for field in (
            "measurement",
            "agreementSha256",
            "differentUnit",
            "combinedReports",
            "changedDeliveryUnit",
        ):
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

    def test_agreement_downloads_and_network_silence(self):
        cases = [
            {"name": f"P{i:02}", "agreement": base64.b64encode(bytes([i])).decode()}
            for i in range(5, 9)
        ]
        rows = [
            {
                "name": f"P{i:02}",
                "agreementSha256": pilot.digest(bytes([i])),
                "requestsWhileEditing": 0,
            }
            for i in range(5, 9)
        ]
        pilot.check_issued_terms(rows, [{"name": "P01", "agreement": None}, *cases])
        for invalid in (
            rows[:-1],
            rows + rows[:1],
            rows[::-1],
            [dict(rows[0], agreementSha256=rows[1]["agreementSha256"]), *rows[1:]],
            [dict(rows[0], requestsWhileEditing=1), *rows[1:]],
            [dict(rows[0], requestsWhileEditing=False), *rows[1:]],
        ):
            with self.assertRaises(ValueError):
                pilot.check_issued_terms(invalid, cases)
        with self.assertRaises(ValueError):
            pilot.check_issued_terms(rows[:-1], cases[:-1])

    def test_require_the_whole_dialog_matrix(self):
        rows = [
            {
                "label": f"P0{i}-{language}-{variant}-{state}",
                "width": w,
                "height": h,
                "overflow": 0,
                "violations": [],
            }
            for i, language in enumerate(["en", "de", "en", "de"], 5)
            for variant in ["original", "changed"]
            for state in ["select", "selected", "result"]
            for w, h in [(320, 225), (1440, 900)]
        ]
        rows.extend(
            {
                "label": f"P0{i}-{language}-issuer-{state}",
                "width": w,
                "height": h,
                "overflow": 0,
                "violations": [],
            }
            for i, language in enumerate(["en", "de", "en", "de"], 5)
            for state in ["select", "entered", "invalid", "review", "download"]
            for w, h in [(320, 225), (1440, 900)]
        )
        self.assertEqual(len(rows), 88)
        pilot.check_screens(rows)
        for incomplete in [rows[:-1], [rows[1], *rows[1:]], rows + rows[:1]]:
            with self.assertRaises(ValueError):
                pilot.check_screens(incomplete)
        for change in (
            {"height": 240},
            {"overflow": 2},
            {"overflow": -1},
            {"violations": None},
            {"violations": ["contrast"]},
        ):
            with self.assertRaises(ValueError):
                pilot.check_screens([dict(rows[0], **change), *rows[1:]])

    def test_quantity_access_must_match_each_role(self):
        roles = {"issue": 403, "author": 403, "inspect": 415}
        pilot.check_roles(roles)
        for name in roles:
            with self.assertRaises(ValueError):
                pilot.check_roles({**roles, name: 200})
            with self.assertRaises(ValueError):
                pilot.check_roles({k: v for k, v in roles.items() if k != name})

    def test_combined_record_binds_both_results(self):
        base = {"passed": True, "checkedAt": "2026-01-01T10:00:00Z"}
        check = {
            "passed": False,
            "failures": [{"reason": "unit-mismatch", "index": 0}],
            "checkedAt": base["checkedAt"],
        }
        record = {
            "studioQuantityInspection": 1,
            "originalSource": "file",
            "passed": False,
            "inspection": base,
            "quantity": check,
        }
        combined_verdict(record, base, check)
        for changes in (
            {"passed": True},
            {"passed": 0},
            {"originalSource": "saved"},
            {"studioQuantityInspection": True},
            {"extra": 1},
            {"inspection": dict(base, originalSource="file")},
            {"inspection": dict(base, passed=False)},
            {"quantity": dict(check, failures=[])},
            {"quantity": dict(check, checkedAt="2026-01-01T11:00:00Z")},
        ):
            with self.assertRaises(ValueError):
                combined_verdict(dict(record, **changes), base, check)


class ManagedBrowserFailureTest(unittest.TestCase):
    def failure(self, message):
        with (
            patch("managed_pilot.lab_config", return_value={}),
            patch("rehearse._wait_for_browser_network") as ready,
            patch("rehearse.subprocess.run") as process,
        ):
            process.return_value.returncode = 1
            process.return_value.stderr = message
            with self.assertRaises(RuntimeError) as failure:
                pilot.run_browser(None, [])
            ready.assert_called_once_with()
            process.assert_called_once()
            self.assertEqual(
                process.call_args.args[0],
                ["node", str(pilot.FRONTEND / "scripts/managed-pilot.mjs")],
            )
            self.assertEqual(process.call_args.kwargs["timeout"], 360)
            self.assertTrue(process.call_args.kwargs["capture_output"])
            return str(failure.exception)

    def test_network_change_during_authorization_fails_without_a_retry(self):
        message = (
            "Checking pilot denied sign-in\n"
            "Sign-in step authorization network-changed\n"
            "https://example.invalid/callback?code=private\n"
        )
        self.assertEqual(
            self.failure(message),
            "Checking pilot denied sign-in failed. Sign-in step authorization network-changed.",
        )

    def test_denied_sign_in_before_any_case(self):
        message = (
            "Checking pilot denied page\n"
            "Checking pilot denied sign-in\n"
            "Sign-in step discovery GET reset\n"
            "https://example.invalid/callback?code=private\n"
        )
        self.assertEqual(
            self.failure(message),
            "Checking pilot denied sign-in failed. Sign-in step discovery GET reset.",
        )

    def test_issuer_sign_in_before_the_first_synthetic_order(self):
        for step in ("popup closed", "authentication POST timeout", "session 503"):
            with self.subTest(step=step):
                self.assertEqual(
                    self.failure("Checking pilot issuer login\nSign-in step " + step),
                    "Checking pilot issuer login failed. Sign-in step " + step + ".",
                )

    def test_sign_in_step_after_a_known_case(self):
        self.assertEqual(
            self.failure(
                "Checking P12 inspect in fresh buyer profile\n"
                "Sign-in step authorization refused\n"
            ),
            "Checking P12 inspect in fresh buyer profile failed."
            " Sign-in step authorization refused.",
        )

    def test_progress_discards_earlier_sign_in_context(self):
        self.assertEqual(
            self.failure(
                "Sign-in step authentication POST timeout\n"
                "Checking P01 issue synthetic order through API\n"
            ),
            "Checking P01 issue synthetic order through API failed.",
        )

    def test_changed_url_or_fabricated_marker_never_passes_through(self):
        for message in (
            "Sign-in step authentication POST timeout private",
            "Sign-in step popup closed?code=private",
            "Sign-in step session 000",
            "Checking P04 private details",
            "Checking P00 prepare buyer agreement",
            "Checking P13 prepare buyer agreement",
            "Checking pilot denied sign-in private",
            "Dialog check private",
            "Error: https://example.invalid/callback?code=private",
            "Sign-in step discovery GET reset\tprivate",
            "",
        ):
            with self.subTest(message=message):
                self.assertEqual(self.failure(message), "Browser setup failed.")

    def test_dialog_progress_drops_untrusted_text_and_stale_step(self):
        self.assertEqual(
            self.failure(
                "Checking P05 prepare buyer agreement\n"
                "Sign-in step session 403\n"
                "Dialog check P05-en-issuer-select-1440-overflow-0-private-label\n"
            ),
            "Dialog check P05-en-issuer-select-1440-overflow-0 failed.",
        )
        self.assertEqual(
            self.failure("Dialog check P08-de-changed-result-320-overflow-12-"),
            "Dialog check P08-de-changed-result-320-overflow-12 failed.",
        )

    def test_non_browser_failure_does_not_invent_a_sign_in(self):
        self.assertEqual(
            self.failure("Checking pilot denied response\nAssertionError: private"),
            "Checking pilot denied response failed.",
        )
