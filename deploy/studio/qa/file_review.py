# SPDX-License-Identifier: MPL-2.0
"""Recheck every accepted file order against a single signed operating window."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import file_receipt as receipt
import pilot_matrix
import pilot_refusals
import site_records as records
import site_review
from site_records import MIB, EvidenceProblem, counter, digest, fields, require


def directory(path):
    require(
        path.is_dir() and not path.is_symlink(), "Use a private ordinary directory."
    )
    return path.resolve()


def load_index(raw, expected, window):
    """The reviewer holds the order-policy digests separately from the submissions."""
    require(records.hash_bytes(raw) == digest(expected), "Wrong receipt index digest.")
    index = records._load(raw)
    fields(
        index,
        "fileReview evidenceClass sitePlanSha256 receiverSha256 verifierWheelSha256 "
        "recoveryLimits orders",
    )
    require(
        counter(index["fileReview"]) == 1
        and index["evidenceClass"] == window.plan["evidenceClass"]
        and index["sitePlanSha256"] == window.pin,
        "Receipt index does not belong to this window.",
    )
    for key in ("receiverSha256", "verifierWheelSha256"):
        digest(index[key])
    fields(index["recoveryLimits"], receipt.LIMITS)
    for value in index["recoveryLimits"].values():
        counter(value)
    items = index["orders"]
    require(isinstance(items, list), "Expected an order index.")
    keys, names, pins = set(), set(), set()
    for entry in items:
        fields(entry, "orderKey folder planSha256")
        key, name, pin = (
            digest(entry["orderKey"]),
            entry["folder"],
            digest(entry["planSha256"]),
        )
        require(
            isinstance(name, str) and re.fullmatch(r"[A-Z][A-Z0-9_-]{0,62}", name),
            "Use a single uppercase case code.",
        )
        require(
            key not in keys and name not in names and pin not in pins,
            "Repeated order, case or plan in the receipt index.",
        )
        keys.add(key)
        names.add(name)
        pins.add(pin)
    accepted = {k for k, item in window.buyer.items() if item["decision"] == "accepted"}
    require(keys == accepted, "Index every signed acceptance exactly once.")
    return index


def check_ledger(ledger, orders):
    required = {item["orderKey"] + ".json" for item in orders}
    require(
        {entry.name for entry in ledger.iterdir()} == required,
        "The dedicated register and accepted orders differ.",
    )


def separate_output(args):
    """Keep the saved review out of every evidence directory."""
    locations = [args.cases, args.originals, args.ledger, args.window[1]]
    if getattr(args, "pilot_refusals", None) is not None:
        locations.append(Path(args.pilot_refusals[0]))
    for folder in locations:
        require(
            not args.output.resolve().is_relative_to(directory(folder)),
            "Store the aggregate report outside the evidence directories.",
        )


def order_inputs(args, index, entry, folder):
    pin = entry["planSha256"]
    plan = receipt.policy(
        records._read(folder / "plan.json", 16384), pin, args.synthetic
    )
    require(
        plan["orderKey"] == entry["orderKey"]
        and plan["sitePlanSha256"] == index["sitePlanSha256"]
        and plan["receiverSha256"] == index["receiverSha256"]
        and plan["verifierWheelSha256"] == index["verifierWheelSha256"],
        "Order, receiver or buyer installation outside the approved review.",
    )
    require(
        all(
            value <= index["recoveryLimits"][k]
            for k, value in plan["recoveryLimits"].items()
        ),
        "An order policy permits more receiver changes than the agreed review.",
    )
    code = entry["folder"]
    terms = args.originals / (code + ".quantities.json")
    require(
        not terms.is_symlink()
        and terms.exists() == (plan["agreementSha256"] is not None),
        "The retained quantity agreement is missing or unexpected.",
    )
    return plan, argparse.Namespace(
        action="audit",
        window=args.window,
        folder=folder,
        plan_sha256=pin,
        original=args.originals / (code + ".request.json"),
        agreement=terms if plan["agreementSha256"] is not None else None,
        synthetic=args.synthetic,
        ledger=args.ledger,
        wheel=args.wheel,
        python=args.python,
    )


def combine(site, matrix):
    """Retain the more restrictive result from the two independent reviews."""
    return max((site, matrix), key=("review", "hold", "stop").index)


def compare_refusals(args, window, matrix, originals):
    selection = getattr(args, "pilot_refusals", None)
    strict = getattr(args, "require_review_inputs", False)
    if selection is None:
        require(not strict, "Review input checks need signed refusal evidence.")
        return None
    require(
        matrix is not None,
        "Refusal evidence needs the pilot workbook and approved scope.",
    )
    folder = directory(Path(selection[0]))
    for path in (args.cases, args.ledger, args.window[1]):
        other = directory(path)
        require(
            not folder.is_relative_to(other) and not other.is_relative_to(folder),
            "Separate refusal controls from site records and orders.",
        )
    return pilot_refusals.verify(
        selection, window, originals, matrix, require_review_inputs=strict
    )


def review(args):
    """Check all four signatures once. The full operating denominators stay intact."""
    window = receipt.SignedWindow(args.window, args.synthetic)
    site = site_review.analyse(*window.loaded).summary
    source, pin = args.index
    index = load_index(records._read(Path(source), 32 * MIB), pin, window)
    matrix = pilot_matrix.from_args(args, window, pin)
    cases, originals, ledger = map(directory, (args.cases, args.originals, args.ledger))
    require(
        len({cases, originals, ledger}) == 3
        and not originals.is_relative_to(ledger)
        and not ledger.is_relative_to(originals),
        "Separate the case, original and register directories.",
    )
    refusals = compare_refusals(args, window, matrix, originals)
    check_ledger(ledger, index["orders"])
    transfers = set()
    on_time = 0
    for entry in index["orders"]:
        folder = directory(cases / entry["folder"])
        require(
            not originals.is_relative_to(folder)
            and not folder.is_relative_to(originals),
            "Keep retained originals outside the transaction.",
        )
        plan, item = order_inputs(args, index, entry, folder)
        require(
            plan["transferKey"] not in transfers, "An accepted transfer was reused."
        )
        result = receipt.process(item, signed_window=window)
        require(
            result["state"] == "audited"
            and result["record"]["orderKey"] == entry["orderKey"]
            and result["window"]["matched"],
            "A signed acceptance could not be verified.",
        )
        if matrix is not None:
            matrix.observe(entry["folder"], folder, result["record"])
        transfers.add(plan["transferKey"])
        on_time += int(result["window"]["timely"])
    check_ledger(ledger, index["orders"])
    counts = site["orders"]
    require(
        on_time == counts["onTime"] and len(transfers) - on_time == counts["late"],
        "Individual checks and operating totals differ.",
    )
    report = {
        "evidenceClass": index["evidenceClass"],
        "status": site["status"],
        "indexSha256": pin,
        "receiverSha256": index["receiverSha256"],
        "verifierWheelSha256": index["verifierWheelSha256"],
        "acceptancesChecked": len(transfers),
        "siteReview": site,
    }
    if matrix is not None:
        report["pilotMatrix"] = matrix.summary()
        report["status"] = combine(site["status"], report["pilotMatrix"]["status"])
    if refusals is not None:
        report["pilotRefusals"] = refusals
        report["status"] = combine(report["status"], refusals["status"])
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--window", nargs=3, required=True, metavar=("PHASE", "DIRECTORY", "SHA256")
    )
    parser.add_argument("--index", nargs=2, required=True, metavar=("FILE", "SHA256"))
    for name in ("pilot-workbook", "pilot-scope"):
        parser.add_argument("--" + name, nargs=2, metavar=("FILE", "SHA256"))
    parser.add_argument("--pilot-refusals", nargs=2, metavar=("DIRECTORY", "SHA256"))
    parser.add_argument(
        "--require-review-inputs",
        action="store_true",
        help="Require signed refusal records and service digests for N02 through N04.",
    )
    parser.add_argument("--synthetic", action="store_true")
    for option in ("cases", "originals", "ledger", "wheel", "python", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        args.window[1] = Path(args.window[1])
        separate_output(args)
        if args.output.exists() or args.output.is_symlink():
            raise FileExistsError
        result = review(args)
        receipt.write_once(args.output, (json.dumps(result, indent=2) + "\n").encode())
        print(result["evidenceClass"], result["status"], "— no automatic approval")
        return 0 if result["status"] == "review" else 1
    except EvidenceProblem as error:
        print("Evidence refused.", error, file=sys.stderr)
    except FileExistsError:
        print("Keep the existing report and use a new output path.", file=sys.stderr)
    except (
        OSError,
        KeyError,
        AttributeError,
        IndexError,
        TypeError,
        ValueError,
        RecursionError,
        OverflowError,
        subprocess.SubprocessError,
    ):
        print(
            "Check the signed window, approved index, private inputs and buyer environment.",
            file=sys.stderr,
        )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
