# SPDX-License-Identifier: MPL-2.0
"""A plan check has no operating evidence and must never manufacture it."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import site_records as records
import site_review as review
from site_example import make_examples, token


class PlanCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.example = (
            Path(cls.enterClassContext(tempfile.TemporaryDirectory())) / "demo"
        )
        cls.pins = make_examples(cls.example)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folders = {}
        for label in self.pins:
            folder = self.root / label
            folder.mkdir()
            self.folders[label] = folder
            body = (self.example / label / "plan.json").read_bytes()
            (folder / "plan.json").write_bytes(body)

    def plan(self, label="pilot-S01"):
        return json.loads((self.folders[label] / "plan.json").read_bytes())

    def replace(self, data, label="pilot-S01"):
        (self.folders[label] / "plan.json").write_text(json.dumps(data))

    def run_check(
        self,
        expected=0,
        *,
        sites=2,
        routine=False,
        synthetic=True,
        flags=(),
        pin=None,
        output="report.json",
        plan_only=True,
    ):
        dest = self.root / output
        existed = dest.read_bytes() if dest.exists() else None
        command = [sys.executable, "-B", review.__file__, "--output", str(dest), *flags]
        if plan_only:
            command.append("--plans-only")
        if synthetic:
            command.append("--synthetic")
        for label, folder in self.folders.items():
            phase, site = label.split("-")
            if int(site[1:]) > sites or (phase == "routine" and not routine):
                continue
            actual = records.hash_bytes((folder / "plan.json").read_bytes())
            command.extend(("--" + phase, str(folder), pin or actual))
        run = subprocess.run(command, check=False, capture_output=True, timeout=30)
        self.assertEqual(run.returncode, expected, run.stderr[:200])
        self.assertNotIn(str(self.root).encode(), run.stderr + run.stdout)
        self.assertNotIn(b"unrecognized arguments", run.stderr)
        if expected == 2:
            if existed is not None:
                self.assertEqual(dest.read_bytes(), existed)
            else:
                self.assertFalse(dest.exists())
            return None
        self.assertIn(b"plans only", run.stdout)
        self.assertIn(b"no automatic approval", run.stdout)
        data = json.loads(dest.read_bytes())
        self.assertEqual(data["sitePlanCheck"], 1)
        self.assertNotIn("siteReview", data)
        self.assertNotIn("windows", data)
        self.assertFalse(data["approvalGranted"])
        self.assertIsNone(data["trlAwarded"])
        self.assertFalse(data["observationsChecked"])
        self.assertEqual(data["status"], "hold" if expected else "review")
        for field in (
            "ssh-ed25519",
            "publicKeys",
            "deploymentSha256",
            "configurationSha256",
            "exportSha256",
        ):
            self.assertNotIn(field, dest.read_text())
        return data

    def test_plans_only_never_needs_or_credits_exports(self):
        d = self.run_check(routine=True)
        self.assertEqual(d["sites"], 2)
        self.assertEqual(d["routineWindows"], 2)
        self.assertEqual(len(d["plans"]), 4)
        one = d["plans"][0]
        self.assertEqual(one["planSha256"], self.pins["pilot-S01"])
        self.assertEqual(one["scheduledMinutes"], 90 * 24 * 60)
        self.assertEqual(one["excludedMinutes"], 0)
        self.assertEqual(one["maximumUnavailableMinutes"], 648)
        self.assertEqual(one["maximumLateAtMinimumVolume"], 1)
        self.assertEqual(one["earliestEndUTC"], "2025-04-01T00:00:00Z")
        self.assertEqual(one["cutoffUTC"], "2025-04-01T00:05:00Z")
        self.run_check(2, plan_only=False, output="missing.json")
        self.run_check(2, output="report.json")

    def test_field_and_synthetic_modes_cannot_substitute(self):
        self.run_check(2, synthetic=False)
        self.run_check(2, flags=("--monthly",))
        self.run_check(2, pin=token("different plan"))

    def test_quiet_and_short_windows_and_rounding(self):
        p = self.plan()
        p["endUTC"] = "2025-01-02T00:00:00Z"
        p["scheduled"] = [[p["startUTC"], "2025-01-01T03:20:00Z"]]
        p["maintenance"] = [["2025-01-01T03:19:00Z", "2025-01-01T06:00:00Z"]]
        p["minimumOrders"] = 399
        self.replace(p)
        d = self.run_check(1, sites=1)
        self.assertEqual(d["hold"], ["observation-duration", "second-pilot"])
        self.assertEqual(d["plans"][0]["scheduledMinutes"], 199)
        self.assertEqual(d["plans"][0]["excludedMinutes"], 1)
        self.assertEqual(d["plans"][0]["maximumUnavailableMinutes"], 0)
        self.assertEqual(d["plans"][0]["maximumLateAtMinimumVolume"], 1)
        p["maintenance"] = p["scheduled"]
        self.replace(p)
        d = self.run_check(1, output="empty.json")
        self.assertIn("no-scheduled-minutes", d["hold"])
        self.assertEqual(d["plans"][0]["scheduledMinutes"], 0)

    def test_repeated_signers_held_except_for_same_supplier(self):
        first = self.plan()
        p = self.plan("pilot-S02")
        p["publicKeys"]["supplier"] = first["publicKeys"]["supplier"]
        self.replace(p, "pilot-S02")
        self.run_check()
        p["publicKeys"]["buyer"] = first["publicKeys"]["buyer"]
        self.replace(p, "pilot-S02")
        self.assertEqual(
            self.run_check(1, output="repeat.json")["hold"], ["independent-signers"]
        )

    def test_minute_and_order_budgets_agree_with_the_rate_check(self):
        for size in (1, 199, 200, 201, 399, 400, 129600):
            with self.subTest(size=size):
                budget = size // review.RATE_DENOMINATOR
                self.assertTrue(review.meets_rate(size - budget, size))
                self.assertFalse(review.meets_rate(size - budget - 1, size))

    def test_plan_check_never_opens_an_export_or_reports_observations(self):
        # A regular review must reject the same unusable export.
        bad_export = self.folders["pilot-S01"] / "buyer.json"
        bad_export.write_bytes(b"not an export")
        d = self.run_check()
        self.assertNotIn("orders", d["plans"][0])
        self.assertNotIn("available", d["plans"][0])
        self.run_check(2, output="observed.json", plan_only=False)
        self.assertEqual(bad_export.read_bytes(), b"not an export")

    def test_bad_key_is_refused_before_any_order_is_sent(self):
        for value in ("not-a-public-key", "ssh-ed25519 " + "A" * 68):
            with self.subTest(value=value[:11]):
                p = self.plan()
                p["publicKeys"]["buyer"] = value
                self.replace(p)
                self.run_check(2)

    def test_no_scope_pooling_or_ambiguous_schedule(self):
        p = self.plan()
        p["scheduled"].append(p["scheduled"][0])
        self.replace(p)
        self.run_check(2)
        p["scheduled"].pop()
        p["profileSha256"] = token("different profile")
        self.replace(p)
        self.run_check(2)
        p["profileSha256"] = self.plan("pilot-S02")["profileSha256"]
        p["site"] = "S02"
        self.replace(p)
        self.run_check(2)

    def test_routine_requires_a_joint_decision_after_both_receipt_cutoffs(self):
        p = self.plan("routine-S02")
        p["qualification"]["qualifiedUTC"] = "2025-04-02T00:04:59Z"
        self.replace(p, "routine-S02")
        self.run_check(2, routine=True)
        p["qualification"]["qualifiedUTC"] = "2025-05-01T00:00:00Z"
        p["qualification"]["pilotPlanSha256"] = self.pins["pilot-S01"]
        self.replace(p, "routine-S02")
        self.run_check(2, routine=True)

    def test_future_plan_can_be_checked_but_yields_no_operating_report(self):
        for label in ("pilot-S01", "pilot-S02"):
            p = self.plan(label)
            p.update(startUTC="2096-02-29T00:00:00Z", endUTC="2096-05-29T00:00:00Z")
            p["scheduled"] = [[p["startUTC"], p["endUTC"]]]
            self.replace(p, label)
        d = self.run_check()
        self.assertEqual(d["plans"][0]["earliestEndUTC"], "2096-05-29T00:00:00Z")
        self.run_check(2, plan_only=False, output="operational.json")
