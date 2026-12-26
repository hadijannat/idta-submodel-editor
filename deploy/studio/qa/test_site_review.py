# SPDX-License-Identifier: MPL-2.0
"""Keep business evidence distinct from arithmetic and simulated successes."""

import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path

import site_records as records
import site_review as review
from site_example import example, make_examples, sign_example, stamp, token

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def reconcile(plan, exports):
    start, end, cutoff = records.window(plan, plan["phase"], True, NOW)
    return review.analyse(
        plan, token(plan["site"] + plan["phase"]), start, end, cutoff, exports, {}
    )


class SiteTest(unittest.TestCase):
    def setUp(self):
        self.plan, self.payload = example("S01")

    def check(self):
        return reconcile(self.plan, self.payload).summary

    def test_exact_boundaries_count_missing_minutes_once_and_keep_original_deadlines(
        self,
    ):
        result = self.check()
        self.assertEqual(result["status"], "review")
        self.assertEqual(
            result["minutes"],
            {
                "scheduled": 129600,
                "excluded": 0,
                "available": 128952,
                "outage": 600,
                "missing": 48,
                "rateMet": True,
            },
        )
        self.assertEqual(result["orders"]["onTime"], 199)
        self.assertEqual(result["orders"]["retries"], 20)
        self.assertEqual(result["orders"]["eligible"], 200)
        self.assertEqual(result["orders"]["late"], 1)
        self.payload["buyer"][1]["verifiedUTC"] = stamp(
            records.utc(self.payload["register"][1]["startedUTC"])
            + timedelta(seconds=301)
        )
        self.assertIn("timely-receipt-rate", self.check()["hold"])

    def test_no_rounding_a_miss_up(self):
        self.assertTrue(review.meets_rate(199, 200))
        self.assertFalse(review.meets_rate(198, 199))
        self.assertFalse(review.meets_rate(0, 0))
        op = self.payload["operator"]
        op["outages"][0][1] = "2025-01-01T10:49:00Z"
        self.assertIn("service-availability", self.check()["hold"])
        self.plan["maintenance"] = [["2025-01-01T00:00:00Z", "2025-01-01T00:02:00Z"]]
        self.assertEqual(self.check()["minutes"]["excluded"], 2)
        self.assertTrue(self.check()["minutes"]["rateMet"])
        self.plan["maintenance"] = self.plan["scheduled"]
        self.assertIn("no-scheduled-minutes", self.check()["hold"])

    def test_unavailable_and_absent_probes_do_not_double_count(self):
        self.payload["operator"]["healthy"] = []
        stats = self.check()["minutes"]
        self.assertEqual(stats["missing"], 129000)
        self.assertEqual(stats["outage"], 600)
        self.assertEqual(stats["available"], 0)

    def test_holds_when_evidence_is_incomplete_even_with_the_rate_met(self):
        for role, reason in [
            ("buyer", "missing-receipt"),
            ("supplier", "missing-supplier-audit"),
        ]:
            payload = deepcopy(self.payload)
            payload[role].pop(0)
            if role == "supplier":
                payload["buyer"].pop(0)
            result = reconcile(self.plan, payload).summary
            self.assertTrue(result["orders"]["onTimeRateMet"])
            self.assertEqual(result["status"], "hold")
            self.assertIn(reason, result["hold"])
        for role in ("register", "supplier", "buyer"):
            self.payload[role].pop(0)
        self.assertIn("order-volume", self.check()["hold"])

    def test_one_failed_attempt_distinct_from_unresolved_or_completed_transfers(self):
        self.payload["buyer"].pop(0)
        first = self.payload["supplier"][0]
        first.update(state="failed", productSha256=None, deliveredUTC=None)
        stats = self.check()
        self.assertEqual(stats["orders"]["failed"], 1)
        self.assertEqual(stats["orders"]["onTime"], 199)
        self.assertEqual(stats["orders"]["eligible"], 200)
        first["state"] = "pending"
        self.assertIn("unresolved-order", self.check()["hold"])

    def test_binding_changes_and_unregistered_activity_stop_the_review(self):
        for role, key in (
            ("supplier", "originalSha256"),
            ("buyer", "originalSha256"),
            ("buyer", "productSha256"),
        ):
            payload = deepcopy(self.payload)
            payload[role][0][key] = token("other")
            self.assertEqual(reconcile(self.plan, payload).summary["status"], "stop")
        self.payload["register"].pop(0)
        self.assertIn("unregistered-activity", self.check()["stop"])

    def test_every_incident_and_failed_access_control_overrides_good_rates(self):
        for name in review.INCIDENTS:
            payload = deepcopy(self.payload)
            payload["operator"]["incidents"][name] = 1
            result = reconcile(self.plan, payload).summary
            self.assertTrue(result["orders"]["onTimeRateMet"])
            self.assertEqual(result["status"], "stop")
        for test in ("deniedIdentity", "afterWithdrawal"):
            self.payload["operator"]["tests"][test]["passed"] = False
            self.assertIn(test, self.check()["stop"])

    def test_each_drill_is_assessed(self):
        self.plan["restoreDrills"].append("D02")
        self.assertIn("missing-restore", self.check()["hold"])
        restores = self.payload["operator"]["restores"]
        for change in (
            {"lossSeconds": 901},
            {"recoverySeconds": 14401},
            {"clean": False},
        ):
            restores["D02"] = dict(restores["D01"], **change)
            self.assertIn("recovery-target", self.check()["hold"])
        self.payload["operator"]["tests"]["onCall"] = None
        self.payload["operator"]["materialChange"] = True
        self.assertIn("missing-onCall", self.check()["hold"])
        self.assertIn("restart-after-material-change", self.check()["hold"])

    def test_reject_duplicates_inconsistent_intervals_and_invalid_utc(self):
        for role in ("register", "supplier", "buyer"):
            payload = deepcopy(self.payload)
            payload[role].append(payload[role][0])
            with self.assertRaises(ValueError):
                reconcile(self.plan, payload)
        for text in ("2025-02-29T00:00:00Z", "2025-02-01T01:00:00+01:00", "2025-02-01"):
            with self.assertRaises(ValueError):
                records.utc(text)
        for raw in (b'{"x":1,"x":1}', b'{"a":1.0}', b'{"a":NaN}'):
            with self.assertRaises(ValueError):
                records._load(raw)
        self.plan["scheduled"] *= 2
        with self.assertRaises(ValueError):
            self.check()

    def test_reject_invalid_counter_and_early_evidence_freeze(self):
        for value in (True, 0.0, -1, None):
            with self.assertRaises(ValueError):
                records.counter(value)
        with self.assertRaises(ValueError):
            records.window(self.plan, "pilot", True, records.utc(self.plan["endUTC"]))
        self.payload["buyer"][1]["verifiedUTC"] = self.plan["startUTC"]
        with self.assertRaises(ValueError):
            self.check()

    def test_receipt_must_be_unique_and_an_on_time_rejection_does_not_count(self):
        self.payload["buyer"][1]["decision"] = "rejected"
        self.assertEqual(self.check()["orders"]["onTime"], 198)
        self.payload["buyer"][0]["receiptSha256"] = self.payload["buyer"][1][
            "receiptSha256"
        ]
        result = self.check()
        self.assertIn("reused-receipt", result["stop"])
        self.assertEqual(result["orders"]["unmatchedReceipts"], 2)

    def test_calendar_months_and_short_windows(self):
        self.assertEqual(
            stamp(review.earliest_end(records.utc("2023-08-31T12:00:00Z"), "routine")),
            "2024-02-29T12:00:00Z",
        )
        self.plan["endUTC"] = "2025-03-31T23:59:00Z"
        self.plan["scheduled"][0][1] = self.plan["endUTC"]
        self.payload["operator"]["healthy"][0][1] = self.plan["endUTC"]
        self.assertIn("observation-duration", self.check()["hold"])


class CombinedTest(unittest.TestCase):
    def setUp(self):
        self.pairs = [reconcile(*example(site)) for site in ("S01", "S02")]
        self.routine = [
            reconcile(*example(p.plan["site"], "routine", p.summary["planSha256"]))
            for p in self.pairs
        ]

    def test_no_single_site_or_signer_can_supply_both_observations(self):
        self.assertIn("second-pilot", review.joint(self.pairs[:1], [])["hold"])
        with self.assertRaises(ValueError):
            review.joint([self.pairs[0]] * 2, [])
        self.pairs[1].plan["publicKeys"]["buyer"] = self.pairs[0].plan["publicKeys"][
            "operator"
        ]
        self.assertIn("independent-signers", review.joint(self.pairs, [])["hold"])

    def test_change_in_profile_disallows_pooling(self):
        self.pairs[0].plan["profileSha256"] = token("other")
        with self.assertRaises(ValueError):
            review.joint(self.pairs, [])

    def test_orders_and_receipts_cannot_be_counted_in_both_phases(self):
        self.assertEqual(review.joint(self.pairs, self.routine)["status"], "review")
        self.routine[0].orders.update(self.pairs[0].orders)
        self.assertIn(
            "orders-counted-twice", review.joint(self.pairs, self.routine)["hold"]
        )
        self.routine[0].receipts.update(self.pairs[0].receipts)
        self.assertIn(
            "receipt-reused-across-windows",
            review.joint(self.pairs, self.routine)["stop"],
        )

    def test_qualified_decision_must_cover_both_completed_pilots(self):
        for key, value in (
            ("qualifiedUTC", "2025-04-01T12:00:00Z"),
            ("decisionSha256", token("other")),
            ("pilotPlanSha256", token("other")),
        ):
            routine = deepcopy(self.routine)
            routine[0].plan["qualification"][key] = value
            with self.assertRaises(ValueError):
                review.joint(self.pairs, routine)

    def test_a_passing_site_does_not_absorb_the_other_sites_failures(self):
        plan, group = example("S02")
        group["buyer"][2]["decision"] = "rejected"
        self.assertEqual(
            review.joint([self.pairs[0], reconcile(plan, group)], [])["status"], "hold"
        )


class SignedTrialTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_four_signed_exports_at_two_sites_for_each_phase(self):
        pins = make_examples(self.root / "demo")
        out = self.root / "report.json"
        args = [sys.executable, review.__file__, "--synthetic", "--output", str(out)]
        for label, pin in pins.items():
            args.extend(
                ["--" + label.split("-")[0], str(self.root / "demo" / label), pin]
            )
        passed = subprocess.run(args, capture_output=True, check=True, timeout=30)
        self.assertIn(b"no automatic approval", passed.stdout)
        before = out.read_bytes()
        report = json.loads(before)
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["routineWindows"], 2)
        self.assertFalse(report["approvalGranted"])
        self.assertIsNone(report["trlAwarded"])
        for private_field in (
            b"orderKey",
            b"originalSha256",
            b"receiptSha256",
            b"ssh-ed25519",
        ):
            self.assertNotIn(private_field, before)
        self.assertEqual(
            subprocess.run(
                args, capture_output=True, check=False, timeout=30
            ).returncode,
            2,
        )
        self.assertEqual(out.read_bytes(), before)
        folder = self.root / "demo" / "pilot-S01"
        with self.assertRaises(ValueError):
            records.load(folder, pins[folder.name], "pilot", False)
        with self.assertRaises(ValueError):
            records.load(folder, pins["pilot-S02"], "pilot", True)

    def test_changed_bytes_wrong_authority_and_missing_files(self):
        folder = self.root / "example"
        plan, entries = example("S01")
        pin = sign_example(folder, plan, entries)
        records.load(folder, pin, "pilot", True)
        path = folder / "buyer.json"
        content = path.read_bytes()
        path.write_bytes(content + b" ")
        with self.assertRaises(ValueError):
            records.load(folder, pin, "pilot", True)
        path.write_bytes(content)
        sig = folder / "buyer.json.sig"
        sig.write_bytes((folder / "operator.json.sig").read_bytes())
        with self.assertRaises(ValueError):
            records.load(folder, pin, "pilot", True)
        sig.rename(folder / "superseded")
        with self.assertRaises(ValueError):
            records.load(folder, pin, "pilot", True)
