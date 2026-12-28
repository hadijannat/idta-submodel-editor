# SPDX-License-Identifier: MPL-2.0
"""A complete, independently pinned set of individual approvals is essential."""

from __future__ import annotations

import argparse
import tempfile
import unittest
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import file_receipt
import file_review as review
import site_records
from file_receipt import encode, hash_bytes
from site_example import example, token
from site_records import EvidenceProblem


class FileReviewTests(unittest.TestCase):
    def test_strict_input_pairing_requires_the_signed_refusal_review(self):
        args = argparse.Namespace(require_review_inputs=True)
        with self.assertRaises(EvidenceProblem):
            review.compare_refusals(args, None, None, self.originals)
        self.selection[1].mkdir()
        folder = self.root / "refusals"
        folder.mkdir()
        args.pilot_refusals = (str(folder), token("signed"))
        args.window, args.cases, args.ledger = self.selection, self.cases, self.ledger
        with patch.object(review.pilot_refusals, "verify") as verify:
            review.compare_refusals(args, "window", "matrix", self.originals)
            verify.assert_called_once_with(
                args.pilot_refusals,
                "window",
                self.originals,
                "matrix",
                require_review_inputs=True,
            )

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.plan, self.data = example("S03")
        self.site_pin = hash_bytes(encode(self.plan))
        self.selection = ("pilot", self.root / "window", self.site_pin)
        self.cases = self.root / "cases"
        self.originals = self.root / "retained"
        self.ledger = self.root / "ledger"
        for folder in (self.cases, self.originals, self.ledger):
            folder.mkdir()
        self.index = {
            "fileReview": 1,
            "evidenceClass": "synthetic",
            "sitePlanSha256": self.site_pin,
            "verifierWheelSha256": token("wheel"),
            "receiverSha256": token("receiver"),
            "recoveryLimits": dict.fromkeys(file_receipt.LIMITS.split(), 1),
            "orders": [
                {
                    "folder": f"P{i:03}",
                    "orderKey": item["orderKey"],
                    "planSha256": token(str(i)),
                }
                for i, item in enumerate(self.data["buyer"])
            ],
        }
        self.load = self.enterContext(patch("site_records.load"))
        self.load.return_value = (
            self.plan,
            self.site_pin,
            *site_records.window(self.plan, "pilot", True, datetime.now(UTC)),
            self.data,
            {},
        )

    def check(self, index, pin=None):
        raw = encode(index)
        window = file_receipt.SignedWindow(self.selection, True)
        return review.load_index(raw, pin or hash_bytes(raw), window)

    def test_exact_set_limits_unique_case_and_policy_identifiers(self):
        self.assertEqual(self.check(self.index), self.index)
        with self.assertRaises(EvidenceProblem):
            self.check(self.index, token("wrong"))
        for change in (
            lambda v: v.update(fileReview=True),
            lambda v: v.update(evidenceClass="field"),
            lambda v: v.update(sitePlanSha256=token("different")),
            lambda v: v.update(receiverSha256="unknown"),
            lambda v: v["recoveryLimits"].update(movedFiles=True),
            lambda v: v["orders"].pop(),
            lambda v: v["orders"].append(v["orders"][0]),
            lambda v: v["orders"][1].update(folder="../PRIVATE"),
            lambda v: v["orders"][1].update(folder="P000"),
            lambda v: v["orders"][1].update(planSha256=token("0")),
            lambda v: v["orders"][1].update(orderKey=token("other")),
        ):
            index = deepcopy(self.index)
            change(index)
            with self.assertRaises(EvidenceProblem):
                self.check(index)
        self.data["buyer"][-1]["decision"] = "rejected"
        with self.assertRaises(EvidenceProblem):
            self.check(self.index)
        self.index["orders"].pop()
        self.assertEqual(len(self.check(self.index)["orders"]), 199)

    def test_ledger_requires_every_accepted_order_and_no_others(self):
        items = self.index["orders"][:2]
        for item in items:
            with self.assertRaises(EvidenceProblem):
                review.check_ledger(self.ledger, items)
            (self.ledger / (item["orderKey"] + ".json")).touch()
        review.check_ledger(self.ledger, items)
        (self.ledger / (token("other") + ".json")).touch()
        with self.assertRaises(EvidenceProblem):
            review.check_ledger(self.ledger, items)

    def test_report_does_not_change_the_evidence_set(self):
        self.selection[1].mkdir()
        args = argparse.Namespace(
            cases=self.cases,
            originals=self.originals,
            ledger=self.ledger,
            window=self.selection,
            output=self.root / "summary.json",
        )
        review.separate_output(args)
        for folder in (self.cases, self.originals, self.ledger, self.selection[1]):
            args.output = folder / "result.json"
            with self.assertRaises(EvidenceProblem):
                review.separate_output(args)
        alias = self.root / "redirect"
        alias.symlink_to(self.ledger, target_is_directory=True)
        args.output = alias / "file.json"
        with self.assertRaises(EvidenceProblem):
            review.separate_output(args)

    def test_order_policy_may_only_tighten_the_review_limits(self):
        item = self.index["orders"][0]
        self.cases.joinpath("plan.json").write_bytes(b"test")
        args = argparse.Namespace(
            synthetic=True,
            window=self.selection,
            originals=self.originals,
            ledger=self.ledger,
            wheel=self.root / "wheel",
            python=self.root / "python",
        )
        policy = {
            k: self.index[k]
            for k in ("sitePlanSha256", "receiverSha256", "verifierWheelSha256")
        }
        policy.update(
            orderKey=item["orderKey"],
            agreementSha256=None,
            recoveryLimits={"movedFiles": 0},
        )
        with patch.object(file_receipt, "policy", return_value=policy):
            _, action = review.order_inputs(args, self.index, item, self.cases)
            self.assertEqual(action.action, "audit")
            self.assertIsNone(action.agreement)
            for key in (
                "receiverSha256",
                "verifierWheelSha256",
                "sitePlanSha256",
                "orderKey",
            ):
                before = policy[key]
                policy[key] = token("other")
                with self.assertRaises(EvidenceProblem):
                    review.order_inputs(args, self.index, item, self.cases)
                policy[key] = before
            policy["recoveryLimits"]["movedFiles"] = 2
            with self.assertRaises(EvidenceProblem):
                review.order_inputs(args, self.index, item, self.cases)
            policy["recoveryLimits"]["movedFiles"] = 0
            policy["agreementSha256"] = token("agreement")
            with self.assertRaises(EvidenceProblem):
                review.order_inputs(args, self.index, item, self.cases)

    def test_complete_reconciliation_cannot_erase_a_rejection_or_an_incident(self):
        # The individual signing and inspection tests cover their own cryptographic
        # and file checks. Exercise the operating denominator at the 199/200 boundary.
        for item in self.index["orders"]:
            (self.cases / item["folder"]).mkdir()
            (self.ledger / (item["orderKey"] + ".json")).touch()
        index_file = self.root / "approved.json"

        def args():
            index_file.write_bytes(encode(self.index))
            return argparse.Namespace(
                window=self.selection,
                index=(index_file, hash_bytes(index_file.read_bytes())),
                cases=self.cases,
                originals=self.originals,
                ledger=self.ledger,
                synthetic=True,
            )

        def inputs(_args, _index, item, _folder):
            return {"transferKey": token(item["folder"])}, item

        def match(item, *, signed_window):
            key = item["orderKey"]
            self.assertIn(key, signed_window.buyer)
            return {
                "state": "audited",
                "record": {"orderKey": key},
                "window": {"matched": True, "timely": item["folder"] != "P000"},
            }

        with (
            patch.object(review, "order_inputs", side_effect=inputs) as policies,
            patch.object(file_receipt, "process", side_effect=match) as audited,
        ):
            result = review.review(args())
            self.assertEqual(result["status"], "review")
            self.assertEqual(result["acceptancesChecked"], 200)
            self.assertEqual(audited.call_count, 200)
            self.assertEqual(self.load.call_count, 1)
            self.assertNotIn("pilotRefusals", result)
            with (
                patch.object(review.pilot_matrix, "from_args") as matrix,
                patch.object(review, "compare_refusals") as controls,
            ):
                for earlier, refusal, expected in (
                    ("review", "hold", "hold"),
                    ("hold", "stop", "stop"),
                    ("stop", "review", "stop"),
                ):
                    matrix.return_value.summary.return_value = {"status": earlier}
                    controls.return_value = {"status": refusal, "ordersCounted": 0}
                    checked = review.review(args())
                    self.assertEqual(checked["status"], expected)
                    self.assertEqual(checked["pilotRefusals"]["status"], refusal)
                    self.assertEqual(checked["siteReview"], result["siteReview"])
                    self.assertEqual(checked["acceptancesChecked"], 200)
            self.data["buyer"][-1]["decision"] = "rejected"
            denied = self.index["orders"].pop()
            (self.ledger / (denied["orderKey"] + ".json")).unlink()
            result = review.review(args())
            self.assertEqual(result["acceptancesChecked"], 199)
            self.assertEqual(result["siteReview"]["orders"]["eligible"], 200)
            self.assertEqual(result["siteReview"]["orders"]["rejected"], 1)
            self.assertEqual(result["status"], "hold")
            self.data["operator"]["incidents"]["falseApprovals"] = 1
            self.assertEqual(review.review(args())["status"], "stop")
            policies.side_effect = lambda _args, _index, item, _folder: (
                {"transferKey": token("repeated")},
                item,
            )
            with self.assertRaises(EvidenceProblem):
                review.review(args())
