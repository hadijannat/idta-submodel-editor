# SPDX-License-Identifier: MPL-2.0
"""A check before sharing orders must neither accept evidence nor reveal site details."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pilot_matrix as matrix
import pilot_setup as setup
from site_records import EvidenceProblem, hash_bytes


def baseline():
    book = matrix.blank_workbook()
    for key in matrix.SCOPE.split():
        book["values"][key] = "private-example-" + key
    book["values"]["candidate"] = "sha256:" + "a" * 64
    return book


def raw(doc):
    return json.dumps(doc).encode()


class SetupReview(unittest.TestCase):
    def test_exact_setup_checks_no_other_decisions(self):
        for result in ("", "fail", "recovered"):
            observed = baseline()
            observed["values"]["P01.decision"] = result
            out = setup.compare(baseline(), observed)
            self.assertEqual(out["status"], "aligned")
            self.assertEqual(out["matchingFields"], 8)
            self.assertEqual(out["observationsPresent"], bool(result))
            for key in ("siteAccepted", "releaseApproved", "ordersAuthorised"):
                self.assertIs(out[key], False)
            self.assertNotIn("private-example", json.dumps(out))

    def test_distinguishes_empty_fields_and_conflicts(self):
        untouched = setup.compare(baseline(), matrix.blank_workbook())
        self.assertEqual(untouched["status"], "incomplete")
        self.assertEqual(set(untouched["missing"]), set(matrix.SCOPE.split()))
        for key in matrix.SCOPE.split():
            with self.subTest(field=key):
                observed = baseline()
                observed["values"][key] = ""
                out = setup.compare(baseline(), observed)
                self.assertEqual(out["missing"], [key])
                self.assertEqual(out["matchingFields"], 7)
                observed["values"][key] = (
                    "sha256:" + "b" * 64 if key == "candidate" else "changed"
                )
                out = setup.compare(baseline(), observed)
                self.assertEqual(out["status"], "conflict")
                self.assertEqual(out["conflicts"], [key])
                self.assertEqual(out["matchingFields"], 7)

    def test_conflict_takes_precedence_over_a_missing_field(self):
        entered = baseline()
        entered["values"].update(receiver="other build", rights="")
        out = setup.compare(baseline(), entered)
        self.assertEqual(out["status"], "conflict")
        self.assertEqual(out["conflicts"], ["receiver"])
        self.assertEqual(out["missing"], ["rights"])

    def test_no_observations_or_blanks_in_reference(self):
        for key, value in (
            ("rights", ""),
            ("P01.reviewer", "private"),
            ("users", "25"),
            ("u1", "unaided"),
            ("accessReview", "pass"),
        ):
            with self.subTest(field=key), self.assertRaises(EvidenceProblem):
                approved = baseline()
                approved["values"][key] = value
                setup.compare(approved, baseline())

    def test_both_documents_must_match_the_existing_workbook_schema(self):
        for key, value in (
            ("candidate", "1.1.0"),
            ("config", "text\nlabel"),
            ("site", "x" * 161),
            ("owner", True),
            ("approval", "invented"),
            ("P01.decision", "accepted"),
        ):
            for swap in (True, False):
                with (
                    self.subTest(field=key, swap=swap),
                    self.assertRaises(EvidenceProblem),
                ):
                    wrong = baseline()
                    wrong["values"][key] = value
                    setup.compare(*(wrong, baseline()) if swap else (baseline(), wrong))
        for key, value in (("schema", True), ("revision", "other")):
            with self.subTest(field=key), self.assertRaises(EvidenceProblem):
                setup.compare(baseline(), {**baseline(), key: value})

    def test_isolated_cli_pins_both_files_and_rejects_bad_json(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            a, b = folder / "reference.json", folder / "observed.json"
            a.write_bytes(raw(baseline()))
            b.write_bytes(raw(baseline()))

            def invoke(code, status, *, ref=a, current=b, pin0=None, pin1=None):
                command = [
                    sys.executable,
                    "-B",
                    "-I",
                    "-S",
                    str(Path(setup.__file__)),
                    "--agreed",
                    str(ref),
                    pin0 or hash_bytes(ref.read_bytes()),
                    "--workbook",
                    str(current),
                    pin1 or hash_bytes(current.read_bytes()),
                ]
                ran = subprocess.run(
                    command, capture_output=True, timeout=15, check=False
                )
                self.assertEqual(ran.returncode, code)
                self.assertEqual(ran.stderr, b"")
                self.assertNotIn(b"private-example", ran.stdout)
                self.assertNotIn(str(folder).encode(), ran.stdout)
                self.assertEqual(json.loads(ran.stdout)["status"], status)

            invoke(0, "aligned")
            invoke(2, "invalid", pin0="f" * 64)
            invoke(2, "invalid", pin1="e" * 64)
            invoke(2, "invalid", current=a)
            b.write_bytes(raw(matrix.blank_workbook()))
            invoke(1, "incomplete")
            other = baseline()
            other["values"]["receiver"] = "unexpected-build"
            b.write_bytes(raw(other))
            invoke(1, "conflict")
            for malformed in (
                b"{}",
                b"private-example",
                b" " * 300001,
                b"\xff",
                b'{"revision":"extra",' + a.read_bytes()[1:],
            ):
                b.write_bytes(malformed)
                invoke(2, "invalid")
            b.unlink()
            b.symlink_to(a)
            invoke(2, "invalid")

    def test_reject_relabelled_incomplete_observations(self):
        bad = matrix.blank_workbook()
        bad["values"]["P01.decision"] = "pass"
        with self.assertRaises(EvidenceProblem):
            setup.compare(baseline(), bad)
