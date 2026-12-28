# SPDX-License-Identifier: MPL-2.0
"""Exercise the two real signature domains and the six pilot service decisions."""

import argparse
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from shutil import copytree
from types import SimpleNamespace

import file_review
import pilot_matrix
import pilot_refusals as review
import refusal_results
import site_records as records
from file_receipt import encode
from site_example import example, token
from site_records import EvidenceProblem, hash_bytes

WHEN = "2025-01-02T00:01:00Z"
AFTER = "2025-01-02T00:04:00Z"


def exercise(code):
    """Small synthetic calls. No industrial identities, keys or records."""
    case, fmt = code.split("-")
    guide, version, pin = refusal_results.GUIDES[case]
    order = {
        "guides": [{"guide": guide, "version": version, "releaseHash": pin}],
        "format": "aasx-" + fmt.lower(),
        "require": ["reader"],
    }
    source = {"number": guide[:5], "version": "2.0.3" if case == "N04" else version}
    report = {
        "format": order["format"],
        "templateSources": [source],
        "requirements": [{"guide": guide, "matches": 0 if case == "N04" else 1}],
        "issues": [],
    }
    data = {"original": encode(order), "input": encode({"buyer": order, "case": code})}
    issue = {"severity": "error", "group": "buyer"}
    if case in ("N02", "N03", "N04"):
        if case == "N02":
            issue.update(
                group="identity",
                path="asset",
                message="Replace the inherited template ID.",
            )
        elif case == "N03":
            issue.update(group="files", message="Select the missing file private.pdf.")
        else:
            issue.update(path=guide)
            report["templates"] = ["02004"]
        report.update(ready=False, roundtrip=False, issues=[issue])
    else:
        data["input"] = ("synthetic delivery " + code).encode()
        key, product = hash_bytes(data["original"]), token(code)
        attempt = hash_bytes(data["input"])
        report.update(
            studioInspection=1,
            checkedAt=WHEN,
            original={"sha256": key},
            input={"kind": "zip", "sha256": attempt},
            sha256=product,
            passed=False,
            omittedIssues=0,
            enclosed=deepcopy(order),
            requestMatch="matched",
        )
        if case == "N01":
            report["enclosed"]["name"] = "changed"
            report.update(
                requestMatch="different", issues=[dict(issue, path="request")]
            )
        if case == "N05":
            data["agreement"] = encode(
                {"quantityAgreement": 1, "requestSha256": key, "quantities": [{}]}
            )
            report.update(passed=True, reader={"status": "passed"})
            report = {
                "studioQuantityInspection": 1,
                "passed": False,
                "inspection": report,
                "quantity": {
                    "quantityCheck": 1,
                    "passed": False,
                    "expected": 1,
                    "checkedAt": WHEN,
                    "inputSha256": attempt,
                    "productSha256": product,
                    "requestSha256": key,
                    "agreementSha256": hash_bytes(data["agreement"]),
                    "failures": [{"reason": "unit-mismatch", "index": 0}],
                },
            }
        if case == "N06":
            data["restored"] = encode(
                dict(report, passed=True, checkedAt=AFTER, reader={"status": "passed"})
            )
            report.update(
                reader={"status": "unreadable", "reason": "ReaderUnavailable"},
                issues=[dict(issue, path="reader")],
            )
    data["result"] = encode(report)
    return data


class RefusalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.keys = Path(temp.name)
        cls.plan, _ = example("S01")
        for role in records.ROLES:
            key = cls.keys / role
            subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key],
                capture_output=True,
                check=True,
                timeout=15,
            )
            cls.plan["publicKeys"][role] = " ".join(
                key.with_suffix(".pub").read_text().split()[:2]
            )

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "evidence"
        self.originals = self.root / "originals"
        for path in (self.folder, self.originals):
            path.mkdir()
        (self.root / "plan.json").write_bytes(encode(self.plan))
        self.pin = hash_bytes(encode(self.plan))
        self.window = review.Pilot((self.root, self.pin), True)
        self.times = review.timeline()
        for code, row in self.times.items():
            row["observedUTC"] = WHEN
            if "restoredUTC" in row:
                row["restoredUTC"] = AFTER
            files = exercise(code)
            (self.originals / (code + ".request.json")).write_bytes(files["original"])
            for part, ext in (
                ("input", ".input"),
                ("result", ".result.json"),
                ("agreement", ".terms.json"),
                ("restored", ".restored.json"),
            ):
                if part in files:
                    (self.folder / (code + ext)).write_bytes(files[part])

    def prepare(self):
        return review._check(
            self.plan,
            self.pin,
            self.window.start,
            self.window.end,
            self.folder,
            self.originals,
            self.times,
            False,
        )

    def sign(self, manifest, *, buyer="buyer", namespace=None, copy_to=None):
        folder = self.folder if copy_to is None else copytree(self.folder, copy_to)
        raw = manifest if isinstance(manifest, bytes) else encode(manifest)
        (folder / review.MANIFEST).write_bytes(raw)
        for role, name in records.REFUSAL_NAMESPACES.items():
            key = self.keys / (buyer if role == "buyer" else role)
            sig = subprocess.check_output(
                [
                    "ssh-keygen",
                    "-q",
                    "-Y",
                    "sign",
                    "-f",
                    key,
                    "-n",
                    namespace or name,
                    "-",
                ],
                input=raw,
                timeout=15,
            )
            (folder / (role + ".sig")).write_bytes(sig)
        return folder, hash_bytes(raw)

    def check(self, selection, matrix=None):
        return review.verify(selection, self.window, self.originals, matrix)

    def bind_inputs(self):
        codes = [k for k in self.times if k.startswith(("N02-", "N03-", "N04-"))]
        for code in codes:
            path = self.folder / (code + ".result.json")
            result = json.loads(path.read_bytes())
            raw = (self.folder / (code + ".input")).read_bytes()
            path.write_bytes(encode(dict(result, reviewInputSha256=hash_bytes(raw))))
        return codes

    def test_manual_pairing_is_visible_and_can_be_held_by_the_reviewer(self):
        manifest, report = self.prepare()
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["reviewInputsMatched"], 0)
        codes = [k for k in self.times if k.startswith(("N02-", "N03-", "N04-"))]
        self.assertEqual(report["unboundReviewInputs"], codes)
        signed = self.sign(manifest)
        strict = review.verify(
            signed, self.window, self.originals, require_review_inputs=True
        )
        self.assertEqual(strict["status"], "hold")
        self.assertEqual(strict["missing"], codes)
        self.assertEqual(strict["matched"], 6)
        self.assertEqual(strict["ordersCounted"], 0)
        self.assertFalse(strict["releaseApproved"])
        self.assertEqual(self.check(signed)["status"], "review")

    def test_resigned_review_body_still_has_to_match_the_saved_response(self):
        codes = self.bind_inputs()
        manifest, _ = self.prepare()
        report = review.verify(
            self.sign(manifest, copy_to=self.root / "intact"),
            self.window,
            self.originals,
            require_review_inputs=True,
        )
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["reviewInputsMatched"], 6)
        self.assertEqual(report["matched"], 12)
        self.assertEqual(report["unboundReviewInputs"], [])
        self.assertFalse(report["releaseApproved"])
        for code in codes:
            with self.subTest(code=code):
                path = self.folder / (code + ".input")
                raw = path.read_bytes()
                path.write_bytes(raw + b"\n")
                changed, prepared = self.prepare()
                self.assertEqual(prepared["conflicts"], [code])
                self.assertEqual(prepared["status"], "stop")
                report = self.check(self.sign(changed, copy_to=self.root / code))
                self.assertEqual(report["status"], "stop")
                self.assertEqual(report["conflicts"], [code])
                self.assertEqual(report["reviewInputsMatched"], 5)
                self.assertEqual(report["matched"], 11)
                path.write_bytes(raw)

    def test_missing_and_invalid_review_digests_are_distinct(self):
        self.bind_inputs()
        path = self.folder / "N02-JSON.result.json"
        result = json.loads(path.read_bytes())
        del result["reviewInputSha256"]
        path.write_bytes(encode(result))
        signed = self.sign(self.prepare()[0], copy_to=self.root / "missing")
        report = review.verify(
            signed, self.window, self.originals, require_review_inputs=True
        )
        self.assertEqual(report["missing"], ["N02-JSON"])
        self.assertEqual(report["status"], "hold")
        for value in (None, False, [], "", "private", token("unrelated")):
            with self.subTest(value=value):
                path.write_bytes(encode(dict(result, reviewInputSha256=value)))
                _, report = self.prepare()
                self.assertEqual(report["status"], "stop")
                self.assertEqual(report["conflicts"], ["N02-JSON"])
                self.assertEqual(report["unboundReviewInputs"], [])
                self.assertNotIn("private", json.dumps(report))

    def test_complete_real_signatures_do_not_authorise_operations(self):
        manifest, prepared = self.prepare()
        self.assertEqual(tuple(manifest["cases"]), pilot_matrix.NEGATIVES)
        self.assertEqual(prepared["matched"], 12)
        selection = self.sign(manifest)
        report = self.check(selection)
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["readerRecoveries"], 2)
        self.assertEqual(report["ordersCounted"], 0)
        self.assertFalse(report["releaseApproved"])
        self.assertFalse(report["workbookCompared"])
        self.assertNotIn("private", json.dumps(report))
        self.assertNotIn(
            manifest["cases"]["N05-JSON"]["inputSha256"], json.dumps(report)
        )
        refs = {
            k: {
                "evidence": "sha256:" + v["resultSha256"],
                "original": v["originalSha256"],
            }
            for k, v in manifest["cases"].items()
        }
        matrix = SimpleNamespace(
            approved={"refusals": refs}, conflicts=set(), missing=set()
        )
        self.assertTrue(self.check(selection, matrix)["workbookCompared"])
        matrix.missing.add("N03-XML")
        self.assertEqual(self.check(selection, matrix)["status"], "hold")
        refs["N06-JSON"]["original"] = token("wrong")
        refs["N01-XML"]["evidence"] = "different"
        matrix.conflicts.add("N02-JSON")
        report = self.check(selection, matrix)
        self.assertEqual(report["status"], "stop")
        self.assertEqual(report["matched"], 8)
        self.assertEqual(report["conflicts"], ["N01-XML", "N02-JSON", "N06-JSON"])

    def test_wrong_role_namespace_or_approval_cannot_be_substituted(self):
        manifest, _ = self.prepare()
        for override in (
            {"buyer": "operator"},
            {"namespace": records.NAMESPACE},
            {"namespace": records.FILE_NAMESPACES["buyer"]},
            {"namespace": records.REFUSAL_NAMESPACES["buyer"]},
        ):
            with self.subTest(override=override), self.assertRaises(EvidenceProblem):
                self.check(self.sign(manifest, **override))
        for change in (
            {"sitePlanSha256": token("changed")},
            {"evidenceClass": "field"},
            {"pilotRefusals": True},
            {"additional": "unapproved"},
        ):
            with self.assertRaises(EvidenceProblem):
                self.check(self.sign(dict(manifest, **change)))
        for kwargs in (
            {"pilot_refusals": True},
            {"pilot_refusals": True, "file_receipt": True},
        ):
            with self.assertRaises(EvidenceProblem):
                records.verify("register", "invalid", b"", b"", **kwargs)

    def test_signature_is_over_exact_raw_bytes_and_both_are_required(self):
        manifest, _ = self.prepare()
        folder, _ = self.sign(manifest)
        with self.assertRaises(EvidenceProblem):
            self.check((folder, token("different pin")))
        raw = encode(manifest) + b" "
        (folder / review.MANIFEST).write_bytes(raw)
        with self.assertRaises(EvidenceProblem):
            self.check((folder, hash_bytes(raw)))
        selection = self.sign(manifest)
        (folder / "operator.sig").unlink()
        with self.assertRaises(EvidenceProblem):
            self.check(selection)
        with self.assertRaises(EvidenceProblem):
            self.check(self.sign(b'{"pilotRefusals":1,' + encode(manifest)[1:]))

    def test_no_hidden_or_reused_evidence_and_no_following_links(self):
        manifest, _ = self.prepare()
        extra = self.folder / "N07-JSON.input"
        extra.write_bytes(b"unexpected")
        with self.assertRaises(EvidenceProblem):
            self.prepare()
        extra.unlink()
        item = self.folder / "N03-JSON.input"
        original = item.read_bytes()
        item.write_bytes((self.folder / "N04-JSON.input").read_bytes())
        self.assertEqual(self.prepare()[1]["conflicts"], ["N03-JSON", "N04-JSON"])
        item.unlink()
        copy = self.root / "outside"
        copy.write_bytes(original)
        item.symlink_to(copy)
        selection = self.sign(manifest)
        with self.assertRaises(EvidenceProblem):
            self.check(selection)
        item.unlink()
        item.write_bytes(original + b" ")
        with self.assertRaises(EvidenceProblem):
            self.check(selection)

    def test_wrong_expectation_rejected_even_when_resigned(self):
        cases = {
            "N01-JSON": {"requestMatch": "matched"},
            "N02-XML": {"ready": True},
            "N03-JSON": {"issues": []},
            "N04-XML": {"templateSources": [{"number": "02004", "version": "2.0.4"}]},
            "N05-JSON": {"passed": True},
            "N06-XML": {"reader": {"status": "unreadable", "reason": "Other"}},
        }
        for code, change in cases.items():
            path = self.folder / (code + ".result.json")
            path.write_bytes(encode(dict(json.loads(path.read_bytes()), **change)))
        manifest, _ = self.prepare()
        report = self.check(self.sign(manifest))
        self.assertEqual(report["status"], "stop")
        self.assertEqual(report["conflicts"], sorted(cases))

    def test_agreement_and_recovery_must_cover_the_actual_bytes(self):
        for suffix, change in (
            ("N05-JSON.terms.json", {"quantities": [{}, {}]}),
            (
                "N06-JSON.restored.json",
                {"input": {"kind": "zip", "sha256": token("different")}},
            ),
            ("N06-XML.restored.json", {"passed": False}),
            ("N03-XML.result.json", {"format": "aasx-json"}),
        ):
            path = self.folder / suffix
            path.write_bytes(encode(dict(json.loads(path.read_bytes()), **change)))
        path = self.folder / "N05-XML.result.json"
        value = json.loads(path.read_bytes())
        value["quantity"]["failures"][0]["reason"] = "missing"
        path.write_bytes(encode(value))
        manifest, _ = self.prepare()
        report = self.check(self.sign(manifest))
        # Changing the encoding made the two N03 result files byte-identical.
        # Neither side of a repeated observation gets credit.
        self.assertEqual(
            manifest["cases"]["N03-JSON"]["resultSha256"],
            manifest["cases"]["N03-XML"]["resultSha256"],
        )
        self.assertEqual(
            report["conflicts"],
            ["N03-JSON", "N03-XML", "N05-JSON", "N05-XML", "N06-JSON", "N06-XML"],
        )
        self.assertEqual(report["readerRecoveries"], 0)

    def test_unobserved_cases_or_missing_recovery_hold_the_review(self):
        self.times["N06-XML"]["restoredUTC"] = ""
        (self.folder / "N06-XML.restored.json").unlink()
        self.times["N02-JSON"] = None
        with self.assertRaises(EvidenceProblem):
            self.prepare()
        for suffix in (".input", ".result.json"):
            (self.folder / ("N02-JSON" + suffix)).unlink()
        manifest, _ = self.prepare()
        report = self.check(self.sign(manifest))
        self.assertEqual(report["status"], "hold")
        self.assertEqual(report["matched"], 10)
        self.assertEqual(report["readerRecoveries"], 1)
        self.assertEqual(report["missing"], ["N02-JSON", "N06-XML"])

    def test_invalid_times_slots_and_metadata_are_refused(self):
        valid = deepcopy(self.times)
        for change in (
            {"observedUTC": self.plan["endUTC"]},
            {"observedUTC": "2024-12-31T23:59:59Z"},
            {"restoredUTC": WHEN},
            {"restoredUTC": self.plan["endUTC"]},
            {"unexpected": True},
        ):
            self.times = deepcopy(valid)
            self.times["N06-XML"].update(change)
            with self.assertRaises(EvidenceProblem):
                self.prepare()
        self.times = valid
        del self.times["N05-XML"]
        with self.assertRaises(EvidenceProblem):
            self.prepare()
        with self.assertRaises(EvidenceProblem):
            review.Pilot((self.root, self.pin), False)

    def test_command_is_quiet_about_private_data_and_never_uses_an_unbound_scope(self):
        manifest, _ = self.prepare()
        folder, pin = self.sign(manifest)
        args = [
            "verify",
            "--plan",
            str(self.root),
            self.pin,
            "--originals",
            str(self.originals),
            "--pilot-refusals",
            str(folder),
            pin,
            "--synthetic",
        ]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(review.main(args), 0)
        self.assertEqual(json.loads(output.getvalue())["matched"], 12)
        strict = io.StringIO()
        with redirect_stdout(strict):
            self.assertEqual(review.main([*args, "--require-review-inputs"]), 1)
        checked = json.loads(strict.getvalue())
        self.assertEqual(checked["status"], "hold")
        self.assertEqual(len(checked["unboundReviewInputs"]), 6)
        ns = argparse.Namespace(
            pilot_refusals=(folder, pin),
            output=folder / "report.json",
            originals=self.originals,
            cases=self.originals,
            ledger=self.originals,
            window=["pilot", self.originals, self.pin],
        )
        with self.assertRaises(EvidenceProblem):
            file_review.compare_refusals(ns, self.window, None, self.originals)
        with self.assertRaises(EvidenceProblem):
            file_review.separate_output(ns)
        (folder / "N01-XML.result.json").write_bytes(b"PRIVATE")
        error = io.StringIO()
        with redirect_stdout(error), redirect_stderr(error):
            self.assertEqual(review.main(args), 2)
        self.assertNotIn("PRIVATE", error.getvalue())
        self.assertNotIn(str(self.root), error.getvalue())
