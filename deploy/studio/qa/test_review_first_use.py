# SPDX-License-Identifier: MPL-2.0
"""A worksheet is a claim. Recheck each selected ZIP in an independent installation."""

import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import first_use
import review_first_use as review

IMAGE = "sha256:" + "1" * 64


def receipt(source):
    return {
        "exercise": "P-402-first-use-v1",
        "request": first_use.REQUEST,
        "product": first_use.PRODUCT,
        "delivery": first_use.digest(source),
        "outcome": "reference-match",
    }


class FirstUseReviewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.study = self.root / "study.json"
        self.outbox = self.root / "deliveries"
        self.outbox.mkdir()
        self.fields = {
            "digest": IMAGE,
            "study": "S-01",
            "moderator": "Moderator-A",
            "inspector": "Inspector-B",
            "start": True,
            "repeatReview": "",
        }
        self.rows = []
        for n in range(1, 11):
            self.zip(n).write_bytes(bytes([n]))
            self.rows.append(receipt(self.zip(n)))
            self.slot(
                n,
                lang="en" if n <= 5 else "de",
                out="solo" if n <= 8 else "help",
                sec="490",
                ref=f"Observation-{n}",
                block="no",
                dec="",
                adj="",
            )
        for lang in ("en", "de"):
            for action in range(4):
                prefix = f"{lang}{action}"
                for mode in range(3):
                    self.fields[f"{prefix}m{mode}"] = "pass"
                self.fields[prefix + "ref"] = prefix
        self.record = {
            "version": "studio-P402-study-v2",
            "fields": self.fields,
            "receipts": self.rows,
        }
        self.recheck = [r.copy() for r in self.rows]

        def validate(python, source):
            self.assertEqual(python, self.root / "python")
            return self.recheck[source.read_bytes()[0] - 1]

        stub = patch.object(first_use, "check", side_effect=validate)
        self.check = stub.start()
        self.addCleanup(stub.stop)

    def slot(self, number, **fields):
        for key, value in fields.items():
            self.fields[f"s{number:02}{key}"] = value

    def zip(self, n):
        return self.outbox / f"{n:02}.buyer.zip"

    def run_review(self, *, status=0, raw=None, pin=None, image=IMAGE):
        raw = json.dumps(self.record).encode() if raw is None else raw
        self.study.write_bytes(raw)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = review.main(
                [
                    "--study",
                    str(self.study),
                    "--study-sha256",
                    pin or hashlib.sha256(raw).hexdigest(),
                    "--image",
                    image,
                    "--deliveries",
                    str(self.outbox),
                    "--buyer-python",
                    str(self.root / "python"),
                    "--synthetic",
                ]
            )
        self.assertEqual(code, status, err.getvalue())
        for secret in (
            str(self.root),
            "Observation-",
            "Inspector-B",
            "Moderator-A",
            "private",
        ):
            self.assertNotIn(secret, err.getvalue() + out.getvalue())
        if status == 2:
            self.assertEqual(out.getvalue(), "")
            self.assertIn("refused", err.getvalue())
            return None
        self.assertFalse(err.getvalue())
        result = json.loads(out.getvalue())
        self.assertTrue(result["humanReviewRequired"])
        self.assertTrue(result["synthetic"])
        return result

    def test_exact_threshold_and_both_languages(self):
        result = self.run_review()
        self.assertEqual(result["decision"], "review")
        self.assertEqual(result["unaidedValid"], 8)
        self.assertEqual(result["accessibilityPassed"], 24)
        self.assertEqual(result["verifiedReceipts"], 10)
        self.assertEqual(
            result["languages"]["de"], {"observations": 5, "unaidedValid": 3}
        )
        self.assertEqual(self.check.call_count, 10)
        self.record["version"] = "studio-P402-study-v1"
        self.fields.pop("repeatReview")
        self.fields["digest"] = IMAGE[7:]
        self.assertEqual(self.run_review()["decision"], "review")

    def test_failed_or_stopped_first_attempts_stay_in_the_denominator(self):
        self.slot(9, out="stop")
        self.rows[8] = None
        self.zip(9).unlink()
        self.rows[9].update(product=None, outcome="buyer-rejected")
        self.recheck[9] = self.rows[9].copy()
        report = self.run_review()
        self.assertEqual(report["observations"], 10)
        self.assertEqual(report["verifiedReceipts"], 9)
        self.assertEqual(report["unaidedValid"], 8)
        self.slot(3, out="help")
        self.assertEqual(self.run_review(status=1)["decision"], "stop")

    def test_differences_need_an_independent_decision_and_reference(self):
        self.rows[0].update(product="9" * 64, outcome="review-difference")
        self.recheck[0] = self.rows[0].copy()
        self.assertEqual(self.run_review(status=1)["decision"], "hold")
        self.slot(1, dec="equivalent")
        self.assertEqual(self.run_review(status=1)["observations"], 9)
        self.slot(1, adj="OBS-MATCH-1")
        self.assertEqual(self.run_review()["unaidedValid"], 8)
        self.slot(1, dec="different")
        self.assertEqual(self.run_review(status=1)["decision"], "stop")

    def test_registration_access_and_language_checks_remain_independent(self):
        controls = [
            ("start", False, "hold"),
            ("study", "", "hold"),
            ("de0m1", "pending", "hold"),
            ("en2ref", "", "hold"),
            ("de3m2", "fail", "stop"),
            ("s08block", "yes", "stop"),
            ("s03ref", "observation-2", "hold"),
        ]
        for key, value, decision in controls:
            with self.subTest(key=key):
                original = self.fields[key]
                self.fields[key] = value
                self.assertEqual(self.run_review(status=1)["decision"], decision)
                self.fields[key] = original
        for n in range(1, 11):
            self.slot(n, lang="en")
        self.assertEqual(self.run_review(status=1)["decision"], "hold")

    def test_repeat_needs_documented_review_and_distinct_observations(self):
        self.zip(2).write_bytes(self.zip(1).read_bytes())
        self.rows[1] = self.rows[0].copy()
        self.assertEqual(self.run_review(status=1)["repeatCount"], 1)
        self.fields["repeatReview"] = "Review-of-both-files"
        self.assertEqual(self.run_review()["decision"], "review")
        self.slot(2, ref="Observation-1")
        self.assertEqual(self.run_review(status=1)["decision"], "hold")

    def test_invalid_export_and_pin_stop_before_verifier(self):
        for raw in (
            b"",
            b"\xff",
            b"[]",
            b"null",
            b"[" * 1500 + b"]" * 1500,
            b'{"a":1,"a":2}',
            b'{"private":NaN}',
            b" " * 80001,
            json.dumps(self.record)
            .replace('"start": true', '"start": false, "start": true')
            .encode(),
        ):
            self.run_review(status=2, raw=raw)
        self.run_review(status=2, pin="0" * 64)
        self.run_review(status=2, image="sha256:" + "2" * 64)
        self.run_review(status=2, image="development")
        for key, value in [
            ("s01dec", "equivalent"),
            ("s02ref", "private\\n"),
            ("s01out", "other"),
            ("start", 1),
            ("s02sec", "-1"),
            ("s05sec", 0),
            ("en1m1", "yes"),
            ("s07lang", ["de"]),
            ("s03block", None),
            ("s10out", "stop"),
        ]:
            with self.subTest(key=key):
                old = self.fields[key]
                self.fields[key] = value
                self.run_review(status=2)
                self.fields[key] = old
        self.fields["repeatReview"] = "stale-review"
        self.run_review(status=2)
        self.fields["repeatReview"] = ""
        self.fields["hidden"] = "private"
        self.run_review(status=2)
        self.check.assert_not_called()

    def test_forged_receipt_and_replacement_are_refused(self):
        for key, value in [
            ("product", "4" * 64),
            ("request", "9" * 64),
            ("delivery", "8" * 64),
            ("outcome", "buyer-rejected"),
            ("exercise", "private"),
        ]:
            old = self.rows[0][key]
            self.rows[0][key] = value
            self.run_review(status=2)
            self.rows[0][key] = old
        self.recheck[0] = dict(self.rows[0], product=None, outcome="buyer-rejected")
        self.run_review(status=2)
        self.recheck[0] = self.rows[0].copy()
        self.zip(1).write_bytes(b"private")
        self.run_review(status=2)

    def test_exact_delivery_set_regular_files_and_bounded_reads(self):
        other = self.outbox / "extra.buyer.zip"
        other.write_bytes(b"private")
        self.run_review(status=2)
        other.unlink()
        self.zip(1).unlink()
        self.run_review(status=2)
        self.zip(1).symlink_to(self.zip(2))
        self.run_review(status=2)
        self.zip(1).unlink()
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.zip(1))
            self.run_review(status=2)
            self.zip(1).unlink()
        self.zip(1).touch()
        self.run_review(status=2)
        with self.zip(1).open("wb") as file:
            file.truncate(first_use.LIMIT + 1)
        self.run_review(status=2)

    def test_verifier_error_is_not_a_failed_participant(self):
        self.check.side_effect = RuntimeError("private")
        self.run_review(status=2)

    def test_candidate_workbook_has_the_same_case_and_no_external_script(self):
        html = Path(__file__).with_name("p402.study.html").read_text()
        self.assertIn(first_use.REQUEST, html)
        self.assertIn(first_use.PRODUCT, html)
        self.assertIn(review.CURRENT, html)
        self.assertIn(review.OLD, html)
        self.assertIn('href="p402.request.json"', html)
        self.assertEqual(html.count("<script>"), 1)
        self.assertNotIn("<script src", html)
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn("localStorage", html)

    def test_changes_during_later_inspection_do_not_leave_a_pass(self):
        def changed(python, source):
            n = source.read_bytes()[0]
            if n == 10:
                self.zip(1).write_bytes(b"private")
            return self.recheck[n - 1]

        self.check.side_effect = changed
        self.run_review(status=2)

    def test_partial_record_and_missing_evidence(self):
        self.rows[0] = None
        self.zip(1).unlink()
        result = self.run_review(status=1)
        self.assertEqual(result["observations"], 9)
        self.assertEqual(result["verifiedReceipts"], 9)
        self.assertEqual(result["decision"], "hold")

    def test_independent_record_cannot_be_a_link(self):
        real = self.root / "untrusted.json"
        real.write_bytes(b"{}")
        self.study.symlink_to(real)
        self.run_review(status=2)
        self.check.assert_not_called()
