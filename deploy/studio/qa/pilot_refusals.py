# SPDX-License-Identifier: MPL-2.0
"""Prepare or verify a buyer and operator record of twelve pilot refusal controls."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import refusal_results
import site_records as records
from refusal_results import CODES
from site_records import MIB, EvidenceProblem, digest, fields, hash_bytes, require, utc

SIGNATURES = {role + ".sig" for role in records.REFUSAL_NAMESPACES}
MANIFEST = "refusals.json"


def timeline():
    return {
        code: (
            {"observedUTC": "", "restoredUTC": ""}
            if code.startswith("N06-")
            else {"observedUTC": ""}
        )
        for code in CODES
    }


def _location(folder, originals):
    for path in (folder, originals):
        require(
            path.is_dir() and not path.is_symlink(),
            "Use ordinary evidence directories.",
        )
    a, b = folder.resolve(), originals.resolve()
    require(
        not a.is_relative_to(b) and not b.is_relative_to(a), "Keep originals separate."
    )


def _observe(code, times, row, originals, folder, expected_files):
    def read(suffix, limit):
        name = code + suffix
        expected_files.add(name)
        return records._read(folder / name, limit)

    files = {
        "original": records._read(originals / (code + ".request.json"), 65536),
        "input": read(".input", 22 * MIB),
        "result": read(".result.json", 2 * MIB),
    }
    if code.startswith("N05-"):
        files["agreement"] = read(".terms.json", 65536)
    if code.startswith("N06-") and times["restoredUTC"]:
        files["restored"] = read(".restored.json", 2 * MIB)
    row.update({name + "Sha256": hash_bytes(data) for name, data in files.items()})
    return files


def _check(
    plan,
    pin,
    start,
    end,
    folder,
    originals,
    entries,
    signed,
    matrix=None,
    *,
    require_review_inputs=False,
):
    """Build every digest from the very bytes used for each semantic check."""
    fields(entries, " ".join(CODES))
    cases = {}
    manifest = {
        "pilotRefusals": 1,
        "evidenceClass": plan["evidenceClass"],
        "sitePlanSha256": pin,
        "cases": cases,
    }
    expected_files = {MANIFEST, *SIGNATURES} if signed else set()
    missing, conflicts, recovered = set(), set(), set()
    bound, unbound = set(), set()
    seen = {}
    now = datetime.now(UTC)
    for code, shape in timeline().items():
        entry = entries[code]
        if entry is None:
            cases[code] = None
            missing.add(code)
            continue
        times = {key: entry[key] for key in shape}
        if not signed:
            fields(entry, " ".join(shape))
        row = dict(times)
        cases[code] = row
        when = utc(times["observedUTC"])
        require(start <= when < end and when <= now, "Observation outside the pilot.")
        if code.startswith("N06-"):
            if times["restoredUTC"] == "":
                missing.add(code)
            else:
                restored = utc(times["restoredUTC"])
                require(
                    when < restored < end and restored <= now, "Invalid recovery time."
                )
        files = _observe(code, times, row, originals, folder, expected_files)
        if signed:
            require(entry == row, "Evidence differs from the signed record.")
        for key in ("inputSha256", "resultSha256", "restoredSha256"):
            if key not in row:
                continue
            if row[key] in seen or row[key] == row["originalSha256"]:
                conflicts.update((code, seen.get(row[key], code)))
            seen[row[key]] = code
        result = records._load(files["result"])
        if not refusal_results.expected(code, row, files, start, result=result):
            conflicts.add(code)
        if code.partition("-")[0] in refusal_results.REVIEW_CASES:
            if "reviewInputSha256" in result:
                bound.add(code)
            else:
                # Older services did not identify the posted JSON in the response.
                unbound.add(code)
                if require_review_inputs:
                    missing.add(code)
        if matrix is not None:
            reference = matrix.approved["refusals"][code]
            if (
                reference["original"] != row["originalSha256"]
                or reference["evidence"] != "sha256:" + row["resultSha256"]
                or code in matrix.conflicts
            ):
                conflicts.add(code)
            if code in matrix.missing:
                missing.add(code)
        if "restoredSha256" in row:
            recovered.add(code)
    require(
        {path.name for path in folder.iterdir()} == expected_files,
        "The dedicated refusal directory and case list differ.",
    )
    complete = set(CODES) - (missing | conflicts)
    return manifest, {
        "status": "stop" if conflicts else "hold" if missing else "review",
        "evidenceClass": plan["evidenceClass"],
        "matched": len(complete),
        "readerRecoveries": len(complete & recovered),
        "reviewInputsRequired": require_review_inputs,
        "reviewInputsMatched": len(complete & bound),
        "unboundReviewInputs": sorted(unbound),
        "missing": sorted(missing),
        "conflicts": sorted(conflicts),
        "workbookCompared": matrix is not None,
        "ordersCounted": 0,
        "releaseApproved": False,
        "limits": (
            "Check unbound review inputs against witness records. Verify execution, "
            "signer independence, input selection and site conditions separately."
        ),
    }


def verify(selection, window, originals, matrix=None, *, require_review_inputs=False):
    """The independent plan pins both authorities. No new key can be supplied here."""
    path, expected = selection
    folder = Path(path)
    _location(folder, originals)
    require(window.plan["phase"] == "pilot", "Use a pilot plan.")
    raw = records._read(folder / MANIFEST, 65536)
    require(hash_bytes(raw) == digest(expected), "Wrong refusal record digest.")
    for role in records.REFUSAL_NAMESPACES:
        signature = records._read(folder / (role + ".sig"), 8192)
        records.verify(
            role, window.plan["publicKeys"][role], raw, signature, pilot_refusals=True
        )
    data = records._load(raw)
    fields(data, "pilotRefusals evidenceClass sitePlanSha256 cases")
    require(
        records.counter(data["pilotRefusals"]) == 1
        and data["evidenceClass"] == window.plan["evidenceClass"]
        and data["sitePlanSha256"] == window.pin,
        "Wrong refusal plan, class or version.",
    )
    _, report = _check(
        window.plan,
        window.pin,
        window.start,
        window.end,
        folder,
        originals,
        data["cases"],
        True,
        matrix,
        require_review_inputs=require_review_inputs,
    )
    return dict(report, recordSha256=expected, sitePlanSha256=window.pin)


class Pilot:
    """An independently pinned plan can be checked before the entire operating window ends."""

    def __init__(self, selection, synthetic):
        path, self.pin = selection
        self.plan = records.read_plan(Path(path), self.pin)
        self.start, self.end, _ = records.plan_bounds(self.plan, "pilot", synthetic)
        for key in self.plan["publicKeys"].values():
            records.public_signer(key)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("template", allow_abbrev=False)
    for action in ("prepare", "verify"):
        command = actions.add_parser(action, allow_abbrev=False)
        command.add_argument(
            "--plan", nargs=2, required=True, metavar=("DIRECTORY", "SHA256")
        )
        command.add_argument("--originals", type=Path, required=True)
        command.add_argument("--synthetic", action="store_true")
        command.add_argument(
            "--require-review-inputs",
            action="store_true",
            help="Hold N02 through N04 if the service omitted the review body digest.",
        )
        if action == "prepare":
            command.add_argument("--timeline", type=Path, required=True)
            command.add_argument("--observations", type=Path, required=True)
        else:
            command.add_argument(
                "--pilot-refusals",
                nargs=2,
                required=True,
                metavar=("DIRECTORY", "SHA256"),
            )
    args = parser.parse_args(argv)
    if args.action == "template":
        print(json.dumps(timeline(), indent=2))
        return 0
    try:
        pilot = Pilot(args.plan, args.synthetic)
        if args.action == "prepare":
            _location(args.observations, args.originals)
            entries = records._load(records._read(args.timeline, 65536))
            manifest, report = _check(
                pilot.plan,
                pilot.pin,
                pilot.start,
                pilot.end,
                args.observations,
                args.originals,
                entries,
                False,
                require_review_inputs=args.require_review_inputs,
            )
            print(json.dumps(manifest, indent=2))
            print(
                "Unsigned draft.", report["status"], "— no approval.", file=sys.stderr
            )
        else:
            report = verify(
                args.pilot_refusals,
                pilot,
                args.originals,
                require_review_inputs=args.require_review_inputs,
            )
            print(json.dumps(report, indent=2))
        return 0 if report["status"] == "review" else 1
    except EvidenceProblem as error:
        print("Evidence refused.", error, file=sys.stderr)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
        RecursionError,
        subprocess.SubprocessError,
    ):
        print("Invalid or unavailable pilot evidence.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
