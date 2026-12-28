# SPDX-License-Identifier: MPL-2.0
"""Check a managed file handoff before recording the buyer's signed decision."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import site_records as records
from site_records import (
    MIB,
    EvidenceProblem,
    counter,
    digest,
    fields,
    hash_bytes,
    require,
    utc,
)
from site_review import minutes, order_tables

PINS = (
    "sitePlanSha256 orderKey transferKey releaseSha256 profileSha256 revisionSha256 receiverSha256 "
    "originalSha256 productSha256 deliverySha256 verifierWheelSha256"
)
LIMITS = "changedRecords movedFiles alignedNamedArrays restoredQualifierDefaults"
FRESH = timedelta(minutes=10)


def encode(value):
    return (
        json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n"
    ).encode()


def stamp(now):
    return now.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def policy(raw, expected, synthetic):
    require(
        hash_bytes(raw) == digest(expected), "Wrong independently held policy digest."
    )
    plan = records._load(raw)
    fields(
        plan,
        PINS + " fileReceipt evidenceClass site validFromUTC validUntilUTC "
        "agreementSha256 recoveryLimits publicKeys",
    )
    require(counter(plan["fileReceipt"]) == 1, "Unknown receipt plan version.")
    require(
        plan["evidenceClass"] == ("synthetic" if synthetic else "field"),
        "Unexpected evidence class.",
    )
    require(
        isinstance(plan["site"], str) and re.fullmatch(r"S[0-9]{2,6}", plan["site"]),
        "Use a site code.",
    )
    for key in PINS.split():
        digest(plan[key])
    if plan["agreementSha256"] is not None:
        digest(plan["agreementSha256"])
    duration = utc(plan["validUntilUTC"]) - utc(plan["validFromUTC"])
    require(
        timedelta(0) < duration <= timedelta(days=1),
        "Use a receipt window of at most one day.",
    )
    fields(plan["recoveryLimits"], LIMITS)
    for count in plan["recoveryLimits"].values():
        counter(count)
    signers = plan["publicKeys"]
    fields(signers, "supplier operator buyer")
    for value in signers.values():
        records.public_signer(value)
    require(
        len(set(signers.values())) == 3,
        "The buyer, operator and supplier need separate keys.",
    )
    return plan


def observation(raw, plan):
    """Check the exact output from the local read-back tool against the agreed limits."""
    envelope = records._load(raw)
    fields(envelope, "status reason report")
    require(
        envelope["status"] == "passed"
        and envelope["reason"] == "The read-back matched.",
        "Receiver read-back failed.",
    )
    report = envelope["report"]
    fields(
        report,
        "referenceSha256 orderSha256 rebuiltSha256 records rawExact rawExactRecords "
        "restoredExact restoredExactRecords restoredQualifierDefaults movedFiles "
        "bareUuidFiles mongodbFiles alignedNamedArrays verifiedFiles passed",
    )
    require(
        report["passed"] is True
        and report["restoredExact"] is True
        and report["orderSha256"] == plan["originalSha256"]
        and report["referenceSha256"]
        == report["rebuiltSha256"]
        == plan["productSha256"],
        "Receiver read-back does not match the approved order and product.",
    )
    total = counter(report["records"], 1)
    changed = total - counter(report["rawExactRecords"])
    require(
        changed >= 0
        and report["rawExact"] is (changed == 0)
        and counter(report["restoredExactRecords"]) == total
        and counter(report["bareUuidFiles"]) == 0
        and report["mongodbFiles"] is False,
        "Unexpected receiver records or storage profile.",
    )
    changes = {key: counter(report[key]) for key in LIMITS.split()[1:]}
    changes["changedRecords"] = changed
    require(
        all(v <= plan["recoveryLimits"][k] for k, v in changes.items()),
        "Receiver changes exceed the approved limits.",
    )
    return {
        "readbackSha256": hash_bytes(raw),
        "receiverSha256": plan["receiverSha256"],
        "records": total,
        "attachments": counter(report["verifiedFiles"]),
        "changes": changes,
    }


def bound(path, limit, required):
    raw = records._read(path, limit)
    require(hash_bytes(raw) == required, "Input differs from the approved digest.")
    return raw


def installed_check(python, files):
    """Call the approved probe with a fixed set of input names."""
    required = {"verifier.whl", "order.json", "delivery.zip"}
    require(
        required <= set(files) <= required | {"agreement.json"}, "Invalid file inputs."
    )
    with tempfile.TemporaryDirectory() as work:
        for name, raw in files.items():
            (Path(work) / name).write_bytes(raw)
        run = subprocess.run(
            [
                python,
                "-I",
                "-B",
                "-X",
                f"pycache_prefix={work}/cache",
                Path(__file__).resolve().with_name("receipt_probe.py"),
            ],
            cwd=work,
            input=b"",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=120,
        )
    require(
        run.returncode == 0 and 0 < len(run.stdout) <= 8192,
        "Independent buyer inspection failed.",
    )
    check = records._load(run.stdout)
    fields(
        check,
        "verifierVersion originalSha256 deliverySha256 productSha256 agreementSha256 inspectionSha256 attachmentManifestSha256 attachments records guide version releaseHash encoding",
    )
    return check


def inspect_order(args, plan, receiver, delivery):
    """One local snapshot. Never run an executable supplied inside the handoff."""
    require(
        args.python
        and args.python.is_absolute()
        and args.wheel
        and not args.python.parent.resolve().is_relative_to(args.folder.resolve())
        and not args.python.resolve().is_relative_to(args.folder.resolve()),
        "Choose an independent buyer installation and approved wheel.",
    )
    files = {
        "verifier.whl": bound(args.wheel, 16 * MIB, plan["verifierWheelSha256"]),
        "order.json": bound(args.original, 65536, plan["originalSha256"]),
        "delivery.zip": delivery,
    }
    require(
        bool(args.agreement) == (plan["agreementSha256"] is not None),
        "The quantity agreement is missing or unexpected.",
    )
    if args.agreement:
        files["agreement.json"] = bound(args.agreement, 65536, plan["agreementSha256"])
    check = installed_check(args.python, files)
    for key in ("originalSha256", "productSha256", "deliverySha256", "agreementSha256"):
        require(check[key] == plan[key], "Inspection and approved files differ.")
    for key in ("inspectionSha256", "attachmentManifestSha256", "releaseHash"):
        digest(check[key])
    for key in ("records", "attachments"):
        require(
            counter(check[key]) == receiver[key],
            "Inspection and receiver counts differ.",
        )
    return check


def write_once(path, raw):
    """Publish a complete file exclusively, including under concurrent delivery."""
    require(
        path.parent.is_dir() and not path.parent.is_symlink(),
        "Choose an existing private directory.",
    )
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        stage = Path(work) / "stage"
        with stage.open("xb") as file:
            os.fchmod(file.fileno(), 0o600)
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        os.link(stage, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def signed(folder, plan, role, facts):
    raw = records._read(folder / f"{role}.json", 65536)
    sig = records._read(folder / f"{role}.json.sig", 8192)
    records.verify(role, plan["publicKeys"][role], raw, sig, file_receipt=True)
    parsed = records._load(raw)
    fields(parsed, "role checkedUTC facts")
    require(
        raw
        == encode({"role": role, "checkedUTC": parsed["checkedUTC"], "facts": facts}),
        "Signed facts do not match the current inspection.",
    )
    return hash_bytes(raw), utc(parsed["checkedUTC"])


def issue(folder, role, facts, now):
    raw = encode({"role": role, "checkedUTC": stamp(now), "facts": facts})
    write_once(folder / f"{role}.json", raw)
    return {"state": "unsigned", "role": role, "sha256": hash_bytes(raw)}


def record(args, plan, receipt, checked, now):
    require(
        args.ledger is not None
        and args.ledger.is_dir()
        and not args.ledger.is_symlink(),
        "Choose a separate private receipt register.",
    )
    base, folder = args.ledger.resolve(), args.folder.resolve()
    require(
        not base.is_relative_to(folder) and not folder.is_relative_to(base),
        "Keep the register separate from the handoff.",
    )
    path = base / (plan["orderKey"] + ".json")
    row = {
        "orderKey": plan["orderKey"],
        "originalSha256": plan["originalSha256"],
        "productSha256": plan["productSha256"],
        "decision": "accepted",
        "receiptSha256": receipt,
    }

    def entry(saved):
        return encode(
            {
                "class": plan["evidenceClass"],
                "planSha256": args.plan_sha256,
                "record": saved,
            }
        )

    if args.action == "record":
        require(
            checked <= now <= checked + FRESH, "This buyer decision is no longer fresh."
        )
        try:
            saved = dict(row, verifiedUTC=stamp(now))
            write_once(path, entry(saved))
        except FileExistsError:
            pass
        else:
            return {"state": "recorded", "record": saved}
    raw = records._read(path, 4096)
    existing = records._load(raw)
    fields(existing, "class planSha256 record")
    saved = existing["record"]
    fields(
        saved,
        "orderKey originalSha256 productSha256 decision receiptSha256 verifiedUTC",
    )
    verified = utc(saved["verifiedUTC"])
    require(
        raw == entry(dict(row, verifiedUTC=saved["verifiedUTC"]))
        and checked
        <= verified
        <= min(checked + FRESH, utc(plan["validUntilUTC"]), now),
        "The existing receipt or first verification time differs.",
    )
    return {
        "state": "audited" if args.action == "audit" else "already-recorded",
        "record": saved,
    }


def check_scope(site, plan, synthetic):
    """Refuse a different operating plan before issuing either signing input."""
    phase, directory, pin = site
    require(pin == plan["sitePlanSha256"], "Wrong independent operating plan digest.")
    approved = records.read_plan(Path(directory), pin)
    start, end, cutoff = records.plan_bounds(approved, phase, synthetic)
    for public in approved["publicKeys"].values():
        records.public_signer(public)
    minutes(start, end, approved["scheduled"])
    minutes(start, end, approved["maintenance"])
    require(
        start <= utc(plan["validFromUTC"]) < utc(plan["validUntilUTC"]) <= cutoff,
        "Receipt window outside the operating plan.",
    )
    match_scope(approved, plan)


def match_scope(approved, plan):
    for field in ("site", "releaseSha256", "profileSha256"):
        require(
            approved[field] == plan[field], "Wrong site, release or operating profile."
        )
    for role, public in plan["publicKeys"].items():
        require(
            approved["publicKeys"][role] == public,
            "Different receipt and window signers.",
        )


class SignedWindow:
    """One verified snapshot, reusable across every order in an operating review."""

    def __init__(self, selection, synthetic):
        phase, directory, pin = selection
        self.selection = (phase, Path(directory), pin)
        self.loaded = records.load(Path(directory), pin, phase, synthetic)
        (self.plan, self.pin, self.start, self.end, self.cutoff, exports, _) = (
            self.loaded
        )
        self.register, self.supplier, self.buyer = order_tables(exports)
        self.receipt_uses = Counter(
            digest(r["receiptSha256"]) for r in self.buyer.values()
        )

    def match(self, plan, accepted, observed):
        require(
            self.pin == plan["sitePlanSha256"]
            and self.plan["evidenceClass"] == plan["evidenceClass"],
            "The signed operating plan changed.",
        )
        match_scope(self.plan, plan)
        key = plan["orderKey"]
        require(
            key in self.register and key in self.supplier and key in self.buyer,
            "Order missing from a signed export.",
        )
        register, supplier, buyer = (
            self.register[key],
            self.supplier[key],
            self.buyer[key],
        )
        require(
            register["originalSha256"]
            == supplier["originalSha256"]
            == buyer["originalSha256"]
            == plan["originalSha256"],
            "Changed original in a signed export.",
        )
        counter(supplier["attempts"], 1)
        digest(supplier["auditSha256"])
        require(
            supplier["state"] == "transferred"
            and supplier["productSha256"] == plan["productSha256"],
            "Wrong product or incomplete transfer.",
        )
        require(
            buyer == accepted and self.receipt_uses[accepted["receiptSha256"]] == 1,
            "The registered decision is missing, reused or changed.",
        )
        began, delivered, verified = (
            utc(register["startedUTC"]),
            utc(supplier["deliveredUTC"]),
            utc(buyer["verifiedUTC"]),
        )
        require(
            self.start <= began < self.end
            and began <= delivered <= observed <= verified <= self.cutoff,
            "Receipt does not follow the recorded transfer.",
        )
        return {
            "planSha256": self.pin,
            "matched": True,
            "timely": verified
            <= began + timedelta(seconds=self.plan["receiptSeconds"]),
        }


def match_window(window, plan, accepted, observed):
    signed_window = SignedWindow(window, plan["evidenceClass"] == "synthetic")
    return signed_window.match(plan, accepted, observed)


def process(args, *, signed_window=None):
    folder = args.folder
    require(
        folder.is_dir() and not folder.is_symlink(), "Use a private working directory."
    )
    plan = policy(
        records._read(folder / "plan.json", 16384), args.plan_sha256, args.synthetic
    )
    if signed_window is not None:
        require(
            args.action == "audit" and tuple(args.window) == signed_window.selection,
            "Different snapshot requested for a receipt audit.",
        )
    check_scope(args.window or args.site_plan, plan, args.synthetic)
    delivery = bound(folder / "delivery.zip", 22 * MIB, plan["deliverySha256"])
    bound(folder / "rebuilt.aasx", 20 * MIB, plan["productSha256"])
    result = observation(records._read(folder / "readback.json", 65536), plan)
    facts = {
        "planSha256": args.plan_sha256,
        "class": plan["evidenceClass"],
        "orderKey": plan["orderKey"],
        "transferKey": plan["transferKey"],
        "originalSha256": plan["originalSha256"],
        "productSha256": plan["productSha256"],
        "deliverySha256": plan["deliverySha256"],
        "receiver": result,
    }
    start, end = utc(plan["validFromUTC"]), utc(plan["validUntilUTC"])
    if args.action != "observe":
        operator, observed = signed(folder, plan, "operator", facts)
        require(start <= observed <= end, "Operator evidence outside its time window.")
        facts = {
            **facts,
            "operatorSha256": operator,
            "inspection": inspect_order(args, plan, result, delivery),
            "decision": "accepted",
        }
    now = datetime.now(UTC).replace(microsecond=0)
    if args.action != "audit":
        require(start <= now <= end, "The agreed window is closed.")
    if args.action == "observe":
        return issue(folder, "operator", facts, now)
    if args.action == "prepare":
        require(observed <= now, "The operator observation is in the future.")
        return issue(folder, "buyer", facts, now)
    receipt, checked = signed(folder, plan, "buyer", facts)
    require(
        observed <= checked <= end,
        "Buyer checked before receipt of evidence or after the window.",
    )
    verified = datetime.now(UTC).replace(microsecond=0)
    require(
        args.action == "audit" or start <= verified <= end,
        "The agreed window is closed.",
    )
    outcome = record(args, plan, receipt, checked, verified)
    if signed_window is not None:
        outcome["window"] = signed_window.match(plan, outcome["record"], observed)
    elif args.window:
        outcome["window"] = match_window(args.window, plan, outcome["record"], observed)
    return outcome


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("observe", "prepare", "record", "audit"))
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--plan-sha256", required=True)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--original", type=Path)
    parser.add_argument("--agreement", type=Path)
    parser.add_argument("--python", type=Path)
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--ledger", type=Path)
    site = parser.add_mutually_exclusive_group(required=True)
    site.add_argument("--site-plan", nargs=3, metavar=("PHASE", "DIRECTORY", "SHA256"))
    site.add_argument("--window", nargs=3, metavar=("PHASE", "DIRECTORY", "SHA256"))
    args = parser.parse_args(argv)
    try:
        require(
            args.action == "observe" or args.original, "Supply the buyer-held order."
        )
        require(
            args.action == "audit" or not args.window, "Window matching is read-only."
        )
        result = process(args)
    except EvidenceProblem as error:
        print(json.dumps({"state": "refused", "reason": str(error)}))
        return 2
    except (
        ValueError,
        TypeError,
        RecursionError,
        OSError,
        subprocess.SubprocessError,
        OverflowError,
    ):
        print(
            json.dumps(
                {
                    "state": "refused",
                    "reason": "Check the files, keys, timestamps and protected local register.",
                }
            )
        )
        return 2
    print(
        json.dumps(
            {"class": "synthetic" if args.synthetic else "field", **result},
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
