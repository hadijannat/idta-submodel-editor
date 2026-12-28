# SPDX-License-Identifier: MPL-2.0
"""The partner workbook is a separate assertion, never a proof of receipt."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import file_review
import pilot_matrix as matrix
from file_receipt import encode
from site_records import EvidenceProblem, hash_bytes


def pin(text):
    return hash_bytes(text.encode())


class PilotMatrixTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.window = SimpleNamespace(
            pin=pin("plan"),
            plan={
                "site": "S09",
                "phase": "pilot",
                "releaseSha256": pin("image"),
                "evidenceClass": "synthetic",
            },
        )
        self.scope = {
            "pilotScope": 1,
            "evidenceClass": "synthetic",
            "sitePlanSha256": self.window.pin,
            "indexSha256": pin("index"),
            "scope": {
                "site": "S09",
                "candidate": "sha256:" + pin("image"),
                "receiver": "Lab client",
                "config": "settings",
                "pins": "matrix",
                "rights": "rights",
                "support": "support",
                "owner": "private owner",
            },
            "deliveries": {},
            "refusals": {},
        }
        self.sheet = matrix.blank_workbook()
        self.values = self.sheet["values"]
        self.values.update(self.scope["scope"])
        self.buyer = {}
        for n in range(12):
            code = f"P{n + 1:02}"
            guide, version = (
                ("02006", "4.0"),
                ("02003", "2.0.4"),
                ("02004@2.0.4", "2.0.4"),
            )[n // 4]
            encoding = "aasx-json" if n % 4 < 2 else "aasx-xml"
            original = pin(guide + encoding)
            product = pin(code)
            approval = f"recovery {code}" if n % 2 else ""
            ref = {
                "evidence": "note " + code,
                "reviewer": "private clerk",
                "recovery": approval,
            }
            self.scope["deliveries"][code] = ref
            for field, value in dict(
                ref,
                original=original,
                product=product,
                rebuilt=product,
                decision="recovered" if approval else "pass",
            ).items():
                self.values[f"{code}.{field}"] = value
            self.buyer[code] = {
                "originalSha256": original,
                "productSha256": product,
                "inspection": {
                    "guide": guide,
                    "version": version,
                    "encoding": encoding,
                    "agreementSha256": pin(code + "q") if guide == "02003" else None,
                },
                "receiver": {
                    "changes": {
                        "movedFiles": n % 2,
                        "changedRecords": 0,
                        "alignedNamedArrays": 0,
                        "restoredQualifierDefaults": 0,
                    }
                },
            }
        for n in range(1, 7):
            for enc in ("JSON", "XML"):
                code = f"N{n:02}-{enc}"
                ref = {
                    "reviewer": "private clerk",
                    "evidence": "check " + code,
                    "original": pin(code),
                }
                self.scope["refusals"][code] = ref
                for field, value in dict(ref, decision="pass").items():
                    self.values[f"{code}.{field}"] = value

    def load(self, **changes):
        def pair(name, data):
            path = self.root / name
            raw = encode(data)
            path.write_bytes(raw)
            return [str(path), hash_bytes(raw)]

        args = {
            "pilot_workbook": pair("workbook.json", self.sheet),
            "pilot_scope": pair("scope.json", self.scope),
        }
        args.update(changes)
        return matrix.from_args(SimpleNamespace(**args), self.window, pin("index"))

    def report(self, omit=()):
        check = self.load()
        for code, facts in self.buyer.items():
            if code in omit:
                continue
            folder = self.root / code
            folder.mkdir(exist_ok=True)
            data = encode({"facts": facts})
            (folder / "buyer.json").write_bytes(data)
            check.observe(code, folder, {"receiptSha256": hash_bytes(data)})
        # A site can have additional business orders outside the 12 slots.
        check.observe("OTHER", self.root / "OTHER", {})
        return check.summary()

    def test_templates_match_the_schema_and_have_no_prefilled_decisions(self):
        scope = matrix.blank_scope()
        self.assertEqual(self.scope.keys(), scope.keys())
        for key in ("scope", "deliveries", "refusals"):
            self.assertEqual(self.scope[key].keys(), scope[key].keys())
        self.assertFalse(any(matrix.blank_workbook()["values"].values()))
        self.assertFalse(any(scope["scope"].values()))
        for key in ("deliveries", "refusals"):
            for name, row in scope[key].items():
                self.assertEqual(self.scope[key][name].keys(), row.keys())
                self.assertFalse(any(row.values()))
        with patch.object(self, "scope", scope), self.assertRaises(EvidenceProblem):
            self.load()

    def test_complete_references_do_not_claim_approvals_or_refusal_execution(self):
        self.assertEqual(len(self.values), 173)
        self.assertEqual(self.sheet["revision"], "e60c559d511b2007")
        result = self.report()
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["signedMatches"], 12)
        self.assertEqual(result["recoveries"], 6)
        self.assertEqual(result["manualRefusalReferences"], 12)
        self.assertFalse(result["releaseApproved"])
        self.assertNotIn("private", json.dumps(result))
        self.assertNotIn(pin("P01"), json.dumps(result))

    def test_missing_signed_case_or_reference_never_passes(self):
        self.assertEqual(self.report(["P08"])["status"], "hold")
        for field in (
            "owner",
            "P03.reviewer",
            "P02.recovery",
            "N05-XML.evidence",
            "P09.decision",
        ):
            with self.subTest(field=field), patch.dict(self.values, {field: ""}):
                self.assertEqual(self.report()["status"], "hold")

    def test_missing_receipt_cannot_hide_a_reported_failure(self):
        for changes in (
            {"P08.decision": "fail"},
            {"P08.rebuilt": pin("different output")},
            {"P08.product": pin("P06"), "P08.rebuilt": pin("P06")},
            {"P08.original": self.values["P01.original"]},
        ):
            with self.subTest(changes=changes), patch.dict(self.values, changes):
                self.assertEqual(self.report(["P08"])["status"], "stop")

    def test_substitutions_and_unreported_recovery_stop_the_review(self):
        for field, value in {
            "P01.original": pin("other"),
            "P01.product": pin("P02"),
            "P01.rebuilt": pin("other"),
            "P02.decision": "pass",
            "P02.recovery": "someone else approved",
            "P03.decision": "recovered",
            "P04.evidence": "wrong note",
            "P11.reviewer": "wrong clerk",
            "P12.decision": "fail",
            "N06-JSON.decision": "fail",
            "N01-XML.original": pin("different negative"),
            "N04-JSON.evidence": "wrong refusal",
            "N05-XML.reviewer": "wrong reviewer",
            "config": "different settings",
        }.items():
            with self.subTest(field=field), patch.dict(self.values, {field: value}):
                self.assertEqual(self.report(["P08"])["status"], "stop")

    def test_slot_guide_version_encoding_and_quantity_terms_must_match(self):
        for field, value in (
            ("guide", "02006"),
            ("version", "2.0.3"),
            ("encoding", "aasx-xml"),
            ("agreementSha256", None),
        ):
            with (
                self.subTest(field=field),
                patch.dict(self.buyer["P05"]["inspection"], {field: value}),
            ):
                self.assertEqual(self.report()["status"], "stop")

    def test_repeated_signed_product_or_wrong_original_family_is_detected(self):
        for k, item, changes in (
            ("productSha256", "P03", ("P03.product", "P03.rebuilt")),
            ("originalSha256", "P05", ("P05.original",)),
        ):
            duplicate = self.buyer["P01"][k]
            with (
                self.subTest(k=k),
                patch.dict(self.buyer[item], {k: duplicate}),
                patch.dict(self.values, {field: duplicate for field in changes}),
            ):
                self.assertEqual(self.report()["status"], "stop")

    def test_every_receiver_change_needs_recovery(self):
        record = self.buyer["P01"]["receiver"]["changes"]
        for key in record:
            with self.subTest(key=key), patch.dict(record, {key: 1}):
                self.assertEqual(self.report()["status"], "stop")

    def test_signed_receipt_is_read_again_by_its_signed_hash(self):
        check = self.load()
        (self.root / "buyer.json").write_bytes(b"{}")
        with self.assertRaises(EvidenceProblem):
            check.observe("P01", self.root, {"receiptSha256": pin("changed")})

    def test_inputs_are_an_optional_pair_tied_to_the_exact_pilot(self):
        self.assertIsNone(
            matrix.from_args(SimpleNamespace(), self.window, pin("index"))
        )
        for key in ("pilot_scope", "pilot_workbook"):
            for value in (None, ["missing", "0" * 64]):
                with self.subTest(key=key), self.assertRaises(EvidenceProblem):
                    self.load(**{key: value})
        for dest, key, wrong in (
            (self.window.plan, "phase", "routine"),
            (self.scope, "pilotScope", True),
            (self.scope, "evidenceClass", "field"),
            (self.scope, "sitePlanSha256", pin("another plan")),
            (self.scope, "indexSha256", pin("another index")),
            (self.scope["scope"], "site", "S10"),
            (self.scope["scope"], "candidate", "sha256:" + pin("other")),
        ):
            with (
                self.subTest(key=key),
                patch.dict(dest, {key: wrong}),
                self.assertRaises(EvidenceProblem),
            ):
                self.load()

    def test_unrecognized_fields_and_illegal_values_are_refused(self):
        for dest, key, wrong in (
            (self.sheet, "schema", True),
            (self.sheet, "revision", "other"),
            (self.values, "extra", ""),
            (self.values, "P01.evidence", "x\nnext"),
            (self.values, "P02.recovery", " " * 20),
            (self.values, "P10.product", "A" * 64),
            (self.values, "P03.decision", "whatever"),
            (self.values, "N06-XML.decision", "recovered"),
            (self.values, "P07.reviewer", "🌐" * 81),
            (self.values, "u1", "passed"),
            (self.values, "p95", "NaN"),
            (self.values, "errors", "-1"),
            (self.values, "candidate", ""),
            (self.scope["deliveries"]["P09"], "evidence", ""),
        ):
            with (
                self.subTest(key=key),
                patch.dict(dest, {key: wrong}),
                self.assertRaises(EvidenceProblem),
            ):
                self.load()

    def test_ambiguous_documents_and_changed_pins_are_refused(self):
        path = self.root / "conflict.json"
        for raw in (
            b'{"schema":1,"sch\\u0065ma":2}',
            b"\xff",
            b"x" * 300001,
            encode(self.sheet),
        ):
            path.write_bytes(raw)
            digest = pin("wrong") if raw == encode(self.sheet) else hash_bytes(raw)
            with (
                self.subTest(size=len(raw)),
                self.assertRaises((ValueError, UnicodeError)),
            ):
                self.load(pilot_workbook=[str(path), digest])

    def test_review_combines_decisions_without_downgrading_site_outcomes(self):
        for site in ("review", "hold", "stop"):
            for form in ("review", "hold", "stop"):
                with self.subTest(site=site, form=form):
                    expected = (
                        "stop"
                        if "stop" in {site, form}
                        else "hold"
                        if "hold" in {site, form}
                        else "review"
                    )
                    self.assertEqual(file_review.combine(site, form), expected)
