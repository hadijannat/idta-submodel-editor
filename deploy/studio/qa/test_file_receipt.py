# SPDX-License-Identifier: MPL-2.0
"""A received file, its receiver record, and a buyer's decision must agree."""

import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import file_receipt as receipt
import site_records
from file_receipt import EvidenceProblem, encode, hash_bytes, stamp
from site_example import example, token

KEYS = ("operator", "supplier", "buyer")


def observation(plan):
    return {
        "status": "passed",
        "reason": "The read-back matched.",
        "report": {
            "referenceSha256": plan["productSha256"],
            "rebuiltSha256": plan["productSha256"],
            "orderSha256": plan["originalSha256"],
            "records": 37,
            "rawExact": False,
            "rawExactRecords": 36,
            "restoredExact": True,
            "restoredExactRecords": 37,
            "restoredQualifierDefaults": 0,
            "movedFiles": 1,
            "alignedNamedArrays": 1,
            "bareUuidFiles": 0,
            "mongodbFiles": False,
            "verifiedFiles": 1,
            "passed": True,
        },
    }


class ReceiptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.keys = Path(temp.name)
        cls.public = {}
        for role in site_records.ROLES:
            key = cls.keys / role
            subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key],
                capture_output=True,
                check=True,
                timeout=15,
            )
            cls.public[role] = " ".join(key.with_suffix(".pub").read_text().split()[:2])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.folder = root / "transaction"
        self.ledger = root / "register"
        self.folder.mkdir()
        self.ledger.mkdir()
        self.now = datetime.now(UTC).replace(microsecond=0)
        self.plan = {
            **{name: token(name) for name in receipt.PINS.split()},
            "originalSha256": hash_bytes(b"order"),
            "productSha256": hash_bytes(b"product"),
            "deliverySha256": hash_bytes(b"archive"),
            "verifierWheelSha256": hash_bytes(b"wheel"),
            "agreementSha256": None,
            "fileReceipt": 1,
            "evidenceClass": "synthetic",
            "site": "S03",
            "validFromUTC": stamp(self.now - timedelta(minutes=5)),
            "validUntilUTC": stamp(self.now + timedelta(minutes=15)),
            "publicKeys": {k: self.public[k] for k in KEYS},
            "recoveryLimits": {
                "changedRecords": 1,
                "movedFiles": 1,
                "alignedNamedArrays": 1,
                "restoredQualifierDefaults": 0,
            },
        }
        self.site, _ = example("S03")
        begin = (self.now - timedelta(hours=1)).replace(second=0)
        end = begin + timedelta(hours=2)
        self.site.update(
            publicKeys=dict(self.public),
            releaseSha256=self.plan["releaseSha256"],
            profileSha256=self.plan["profileSha256"],
            startUTC=stamp(begin),
            endUTC=stamp(end),
            scheduled=[[stamp(begin), stamp(end)]],
            maintenance=[],
        )
        self.site_dir = root / "site"
        self.site_dir.mkdir()
        (self.site_dir / "plan.json").write_bytes(encode(self.site))
        self.plan["sitePlanSha256"] = hash_bytes(encode(self.site))
        self.proof = observation(self.plan)
        self.check = {
            **{
                k: self.plan[k]
                for k in (
                    "originalSha256",
                    "productSha256",
                    "deliverySha256",
                    "agreementSha256",
                )
            },
            "inspectionSha256": token("inspection"),
            "attachmentManifestSha256": token("attachments"),
            "records": 37,
            "attachments": 1,
            "guide": "02006",
            "version": "4.0",
            "encoding": "aasx-xml",
            "verifierVersion": "1.0.0",
            "releaseHash": token("guide"),
        }
        (self.folder / "plan.json").write_bytes(encode(self.plan))
        (self.folder / "readback.json").write_bytes(encode(self.proof))
        (self.folder / "rebuilt.aasx").write_bytes(b"product")
        (self.folder / "delivery.zip").write_bytes(b"archive")
        (root / "original.json").write_bytes(b"order")
        (root / "kit.whl").write_bytes(b"wheel")
        self.args = SimpleNamespace(
            folder=self.folder,
            plan_sha256=hash_bytes(encode(self.plan)),
            original=root / "original.json",
            wheel=root / "kit.whl",
            python=Path(sys.executable),
            agreement=None,
            ledger=self.ledger,
            action="observe",
            synthetic=True,
            window=None,
            site_plan=("pilot", self.site_dir, self.plan["sitePlanSha256"]),
        )

    def test_external_pins_and_class_are_required(self):
        raw = encode(self.plan)
        for pin, synthetic in [(token("wrong"), True), (hash_bytes(raw), False)]:
            with self.subTest(synthetic=synthetic), self.assertRaises(EvidenceProblem):
                receipt.policy(raw, pin, synthetic)
        for mutate in [
            lambda p: p.update(fileReceipt=True),
            lambda p: p.update(site="test"),
            lambda p: p.update(extra=1),
            lambda p: p.update(validUntilUTC=stamp(self.now - timedelta(days=1))),
            lambda p: p.update(validUntilUTC=stamp(self.now + timedelta(days=1))),
            lambda p: p["recoveryLimits"].update(movedFiles=True),
            lambda p: p["publicKeys"].update(buyer=self.public["supplier"]),
            lambda p: p["publicKeys"].update(operator=self.public["buyer"]),
            lambda p: p["publicKeys"].update(buyer="key"),
        ]:
            plan = deepcopy(self.plan)
            mutate(plan)
            raw = encode(plan)
            with self.assertRaises(EvidenceProblem):
                receipt.policy(raw, hash_bytes(raw), True)

    def test_operating_plan_is_bound_before_either_role_signs(self):
        for mutate in [
            lambda p: p.update(profileSha256=token("different profile")),
            lambda p: p.update(releaseSha256=token("other release")),
            lambda p: p.update(sitePlanSha256=token("other plan")),
            lambda p: p.update(site="S07"),
            lambda p: p["publicKeys"].update(operator=self.public["register"]),
            lambda p: p.update(validUntilUTC=stamp(self.now + timedelta(hours=2))),
        ]:
            changed = deepcopy(self.plan)
            mutate(changed)
            raw = encode(changed)
            (self.folder / "plan.json").write_bytes(raw)
            self.args.plan_sha256 = hash_bytes(raw)
            with self.assertRaises(EvidenceProblem):
                self.exercise("observe")
            self.assertFalse((self.folder / "operator.json").exists())
        (self.folder / "plan.json").write_bytes(encode(self.plan))
        self.args.plan_sha256 = hash_bytes(encode(self.plan))
        self.exercise("observe")
        self.sign("operator")
        (self.site_dir / "plan.json").write_bytes(
            encode(dict(self.site, receiptSeconds=999))
        )
        with self.assertRaises(EvidenceProblem):
            self.exercise("prepare")
        self.assertFalse((self.folder / "buyer.json").exists())

    def test_unapproved_or_inconsistent_recovery(self):
        for key, value in [
            ("rawExact", True),
            ("rawExactRecords", 35),
            ("restoredExact", False),
            ("restoredExactRecords", 38),
            ("verifiedFiles", True),
            ("records", -1),
            ("movedFiles", 2),
            ("alignedNamedArrays", 2),
            ("restoredQualifierDefaults", 1),
            ("bareUuidFiles", 1),
            ("mongodbFiles", True),
            ("passed", 1),
            ("new", 1),
            ("rebuiltSha256", token("other")),
            ("orderSha256", token("other")),
        ]:
            proof = deepcopy(self.proof)
            proof["report"][key] = value
            with self.subTest(change=key), self.assertRaises(EvidenceProblem):
                receipt.observation(encode(proof), self.plan)
        strict = deepcopy(self.plan)
        strict["recoveryLimits"] = dict.fromkeys(strict["recoveryLimits"], 0)
        with self.assertRaises(EvidenceProblem):
            receipt.observation(encode(self.proof), strict)
        self.proof["report"].update(
            rawExact=True, rawExactRecords=37, movedFiles=0, alignedNamedArrays=0
        )
        self.assertEqual(
            receipt.observation(encode(self.proof), strict)["changes"],
            strict["recoveryLimits"],
        )

    def test_files_are_checked_against_the_frozen_plan(self):
        for name in ("plan.json", "readback.json", "delivery.zip", "rebuilt.aasx"):
            path = self.folder / name
            original = path.read_bytes()
            path.write_bytes(b"{}")
            with self.subTest(file=name), self.assertRaises(EvidenceProblem):
                receipt.process(self.args)
            path.write_bytes(original)
        (self.folder / "delivery.zip").unlink()
        (self.folder / "delivery.zip").symlink_to(self.args.original)
        with self.assertRaises(EvidenceProblem):
            receipt.process(self.args)

    def sign(self, role, signer=None, space=None):
        target = self.folder / (role + ".json")
        subprocess.run(
            [
                "ssh-keygen",
                "-q",
                "-Y",
                "sign",
                "-n",
                space or site_records.FILE_NAMESPACES[role],
                "-f",
                self.keys / (signer or role),
                target,
            ],
            check=True,
            capture_output=True,
            timeout=10,
        )

    def exercise(self, action):
        self.args.action = action
        with patch.object(receipt, "inspect_order", return_value=self.check):
            return receipt.process(self.args)

    def prepare(self):
        self.assertEqual(self.exercise("observe")["state"], "unsigned")
        self.sign("operator")
        self.assertEqual(self.exercise("prepare")["state"], "unsigned")

    def test_signing_the_observation_does_not_authorise_acceptance(self):
        self.prepare()
        with self.assertRaises(EvidenceProblem):
            self.exercise("record")
        self.sign("buyer", signer="supplier")
        with self.assertRaises(EvidenceProblem):
            self.exercise("record")
        self.assertFalse(list(self.ledger.iterdir()))

    def test_site_export_signature_is_not_an_order_signature(self):
        self.exercise("observe")
        self.sign("operator", space=site_records.NAMESPACE)
        with self.assertRaises(EvidenceProblem):
            self.exercise("prepare")

    def test_repeat_and_later_audit_are_read_only(self):
        self.prepare()
        self.sign("buyer")
        initial = self.exercise("record")
        self.assertEqual(initial["state"], "recorded")
        self.assertEqual(
            initial["record"]["receiptSha256"],
            hash_bytes((self.folder / "buyer.json").read_bytes()),
        )
        (path,) = self.ledger.iterdir()
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        before = path.read_bytes()
        for mode, state in (("record", "already-recorded"), ("audit", "audited")):
            result = self.exercise(mode)
            self.assertEqual(result["state"], state)
            self.assertEqual(result["record"], initial["record"])
        with self.assertRaises(FileExistsError):
            self.exercise("observe")
        self.check["attachments"] = 9
        with self.assertRaises(EvidenceProblem):
            self.exercise("audit")
        self.assertEqual(before, path.read_bytes())

    def test_changed_operator_bytes_or_claims_fail(self):
        self.prepare()
        self.sign("buyer")
        for name in (
            "operator.json",
            "operator.json.sig",
            "buyer.json",
            "buyer.json.sig",
        ):
            path = self.folder / name
            original = path.read_bytes()
            path.write_bytes(b"bad")
            with self.subTest(name=name), self.assertRaises(EvidenceProblem):
                self.exercise("record")
            path.write_bytes(original)
        self.assertFalse(list(self.ledger.iterdir()))

    def test_untrusted_or_changed_installation_inputs(self):
        inputs = receipt.observation(encode(self.proof), self.plan)

        def run():
            return receipt.inspect_order(self.args, self.plan, inputs, b"archive")

        with patch("file_receipt.subprocess.run") as check:
            check.return_value = SimpleNamespace(
                returncode=0, stdout=encode(self.check)
            )
            self.assertEqual(run(), self.check)
            for k, value in (
                ("records", 39),
                ("attachments", 0),
                ("productSha256", token("wrong")),
                ("additional", "value"),
            ):
                check.return_value.stdout = encode({**self.check, k: value})
                with self.subTest(change=k), self.assertRaises(EvidenceProblem):
                    run()
            check.reset_mock()
            for field in ("wheel", "original"):
                source = getattr(self.args, field)
                original = source.read_bytes()
                source.write_bytes(b"changed")
                with self.assertRaises(EvidenceProblem):
                    run()
                source.write_bytes(original)
            self.args.agreement = self.args.original
            with self.assertRaises(EvidenceProblem):
                run()
            self.args.agreement = None
            self.plan["agreementSha256"] = token("missing")
            with self.assertRaises(EvidenceProblem):
                run()
            self.args.python = self.folder / "interpreter"
            with self.assertRaises(EvidenceProblem):
                run()
            check.assert_not_called()

    def test_first_receipt_wins_concurrently_and_delayed_delivery_cannot_replace_it(
        self,
    ):
        self.args.action = "record"

        def store(label):
            return receipt.record(
                self.args, self.plan, token(label), self.now, self.now
            )

        with ThreadPoolExecutor(max_workers=5) as pool:
            outcomes = list(pool.map(store, ["same"] * 8))
        self.assertEqual(sum(r["state"] == "recorded" for r in outcomes), 1)
        self.assertEqual(len(list(self.ledger.iterdir())), 1)
        with self.assertRaises(EvidenceProblem):
            store("different")
        later = self.now + timedelta(seconds=601)
        with self.assertRaises(EvidenceProblem):
            receipt.record(self.args, self.plan, token("same"), self.now, later)
        self.args.action = "audit"
        result = receipt.record(self.args, self.plan, token("same"), self.now, later)
        self.assertEqual(result["state"], "audited")
        saved = next(self.ledger.iterdir())
        evidence = json.loads(saved.read_bytes())
        evidence["record"]["verifiedUTC"] = stamp(later)
        saved.write_bytes(encode(evidence))
        with self.assertRaises(EvidenceProblem):
            receipt.record(self.args, self.plan, token("same"), self.now, later)

    def test_same_directory_is_not_an_independent_ledger(self):
        self.args.ledger = self.folder
        self.args.action = "record"
        with self.assertRaises(EvidenceProblem):
            receipt.record(self.args, self.plan, token("same"), self.now, self.now)

    def test_signed_window_match_reports_late_receipts_and_denies_drift(self):
        site, exports = example("S03")
        for name in ("releaseSha256", "profileSha256"):
            self.plan[name] = site[name]
        site["publicKeys"].update(self.public)
        order = exports["register"][0]
        self.plan["orderKey"] = order["orderKey"]
        self.plan["originalSha256"] = order["originalSha256"]
        self.plan["productSha256"] = exports["supplier"][0]["productSha256"]
        bought = deepcopy(exports["buyer"][0])
        proof = ("pilot", self.folder, token("site"))
        self.plan["sitePlanSha256"] = proof[2]
        start = site_records.utc(site["startUTC"])
        end = site_records.utc(site["endUTC"])
        observed = site_records.utc(bought["verifiedUTC"]) - timedelta(seconds=1)

        def compare():
            return receipt.match_window(proof, self.plan, bought, observed)

        with patch(
            "site_records.load",
            return_value=(
                site,
                proof[2],
                start,
                end,
                end + timedelta(seconds=300),
                exports,
                {},
            ),
        ):
            self.assertEqual(
                compare(), {"planSha256": proof[2], "matched": True, "timely": False}
            )
            for name in ("site", "profileSha256", "releaseSha256"):
                before = site[name]
                site[name] = token("other")
                with self.assertRaises(EvidenceProblem):
                    compare()
                site[name] = before
            for role in ("supplier", "buyer", "register"):
                exports[role].append(exports[role][0])
                with self.assertRaises(EvidenceProblem):
                    compare()
                exports[role].pop()
            exports["buyer"][1]["receiptSha256"] = bought["receiptSha256"]
            with self.assertRaises(EvidenceProblem):
                compare()
