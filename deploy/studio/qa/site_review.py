#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Reconcile proposed pilot or routine operating windows. No automatic TRL or approval."""

from __future__ import annotations

import argparse
import calendar
import json
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from itertools import islice
from pathlib import Path

from site_records import (
    EvidenceProblem,
    counter,
    digest,
    fields,
    load,
    plan_bounds,
    public_signer,
    read_plan,
    require,
    utc,
)

INCIDENTS = (
    "unauthorisedRetrievals",
    "falseApprovals",
    "unapprovedLosses",
    "duplicateAssets",
)
EXERCISES = (
    "deniedIdentity",
    "afterWithdrawal",
    "upgradeRollback",
    "onCall",
    "auditReconciliation",
)


@dataclass
class Findings:
    stop: set[str] = field(default_factory=set)
    hold: set[str] = field(default_factory=set)

    def needs(self, condition, reason):
        if not condition:
            self.hold.add(reason)

    def result(self):
        return {
            "status": "stop" if self.stop else "hold" if self.hold else "review",
            "stop": sorted(self.stop),
            "hold": sorted(self.hold),
        }


RATE_DENOMINATOR = 200


def meets_rate(good, total):
    """Integer comparison, including the exact 199/200 boundary."""
    return total > 0 and good * RATE_DENOMINATOR >= (RATE_DENOMINATOR - 1) * total


def _index(rows, names):
    require(isinstance(rows, list), "Expected a list of orders.")
    result = {}
    for row in rows:
        fields(row, "orderKey originalSha256 " + names)
        key = digest(row["orderKey"])
        digest(row["originalSha256"])
        require(key not in result, "One order appeared twice in an export.")
        result[key] = row
    return result


def order_tables(records):
    """Index the three order streams, requiring unique keys within each export."""
    register = _index(records["register"], "startedUTC")
    supplier = _index(
        records["supplier"], "attempts state deliveredUTC productSha256 auditSha256"
    )
    buyer = _index(records["buyer"], "decision verifiedUTC productSha256 receiptSha256")
    return register, supplier, buyer


def months(start, end):
    """Include every UTC month touched by the half-open observation interval."""
    periods = {}
    cursor = start
    while cursor < end:
        days = calendar.monthrange(cursor.year, cursor.month)[1]
        until = end
        if (cursor.year, cursor.month) != (end.year, end.month):
            until = cursor.replace(day=1, hour=0, minute=0) + timedelta(days=days)
        key = cursor.isoformat()[:7]
        periods[key] = {
            "month": key,
            "minutes": (until - cursor) // timedelta(minutes=1),
            "eligible": 0,
            "onTime": 0,
            "daysWithOrders": set(),
        }
        cursor = until
    return periods


def exchange(plan, start, end, cutoff, records, findings, periods=None):
    register, supplier, buyer = order_tables(records)
    unexpected = (supplier.keys() | buyer.keys()) - register.keys()
    if unexpected:
        findings.stop.add("unregistered-activity")
    received = set()
    receipt_uses = Counter(digest(r["receiptSha256"]) for r in buyer.values())
    unmatched = 0
    audits = set()
    transfers = timely = late = failed = pending = missing = rejected = retries = 0
    due = timedelta(seconds=plan["receiptSeconds"])
    for key, order in register.items():
        began = utc(order["startedUTC"])
        require(start <= began < end, "Order outside its frozen window.")
        bucket = periods[order["startedUTC"][:7]] if periods is not None else None
        if bucket is not None:
            bucket["eligible"] += 1
            bucket["daysWithOrders"].add(began.day)
        service = supplier.get(key)
        evidence = buyer.get(key)
        if not service:
            findings.hold.add("missing-supplier-audit")
            if evidence:
                findings.stop.add("receipt-without-supplier-record")
            continue
        if service["originalSha256"] != order["originalSha256"]:
            findings.stop.add("changed-original")
        event = digest(service["auditSha256"])
        if event in audits:
            findings.hold.add("reused-order-audit")
        audits.add(event)
        attempts = counter(service["attempts"])
        retries += max(0, attempts - 1)
        if service["state"] != "transferred":
            require(
                service["state"] in ("failed", "pending")
                and service["deliveredUTC"] is None
                and service["productSha256"] is None,
                "Invalid incomplete transfer.",
            )
            if evidence:
                findings.stop.add("receipt-without-transfer")
            if service["state"] == "pending":
                pending += 1
                findings.hold.add("unresolved-order")
            else:
                failed += 1
            continue
        delivered = utc(service["deliveredUTC"])
        product = digest(service["productSha256"])
        require(
            attempts and began <= delivered <= cutoff,
            "Transfer evidence is out of sequence.",
        )
        transfers += 1
        if not evidence:
            missing += 1
            findings.hold.add("missing-receipt")
            continue
        receipt = digest(evidence["receiptSha256"])
        verified = utc(evidence["verifiedUTC"])
        require(delivered <= verified <= cutoff, "Receipt outside its transfer window.")
        require(
            evidence["decision"] in ("accepted", "rejected"), "Unknown buyer decision."
        )
        received.add(receipt)
        if (
            evidence["originalSha256"] != order["originalSha256"]
            or service["originalSha256"] != order["originalSha256"]
            or digest(evidence["productSha256"]) != product
        ):
            findings.stop.add("receipt-binding-differs")
            unmatched += 1
        elif receipt_uses[receipt] != 1:
            findings.stop.add("reused-receipt")
            unmatched += 1
        elif evidence["decision"] == "rejected":
            rejected += 1
        elif verified > began + due:
            late += 1
        else:
            timely += 1
            if bucket is not None:
                bucket["onTime"] += 1
    total = len(register)
    findings.needs(total >= plan["minimumOrders"], "order-volume")
    findings.needs(meets_rate(timely, total), "timely-receipt-rate")
    return (
        {
            "eligible": total,
            "minimum": plan["minimumOrders"],
            "retries": retries,
            "transferred": transfers,
            "pending": pending,
            "failed": failed,
            "missingSupplier": len(register.keys() - supplier.keys()),
            "unregistered": len(unexpected),
            "missingReceipts": missing,
            "unmatchedReceipts": unmatched,
            "rejected": rejected,
            "late": late,
            "onTime": timely,
            "onTimeRateMet": meets_rate(timely, total),
        },
        set(register),
        received,
        audits,
    )


def minutes(start, end, periods):
    count = int((end - start).total_seconds() // 60)
    bitmap = bytearray(count)
    require(isinstance(periods, list), "Expected UTC intervals.")
    previous = start
    for interval in periods:
        require(
            isinstance(interval, list) and len(interval) == 2, "Invalid UTC interval."
        )
        left, right = map(utc, interval)
        require(
            previous <= left < right <= end and left.second == right.second == 0,
            "Unsorted, overlapping or out-of-range interval.",
        )
        i, j = (int((point - start).total_seconds() // 60) for point in (left, right))
        bitmap[i:j] = b"\x01" * (j - i)
        previous = right
    return bitmap


def _count_minutes(rows):
    planned = good = missing = down = omitted = 0
    for active, off, up, fault in rows:
        if not active:
            continue
        if off:
            omitted += 1
            continue
        planned += 1
        if fault:
            down += 1
        elif up:
            good += 1
        else:
            missing += 1
    return {
        "scheduled": planned,
        "excluded": omitted,
        "available": good,
        "outage": down,
        "missing": missing,
    }


def availability(plan, operator, start, end, findings, periods=None):
    scheduled = minutes(start, end, plan["scheduled"])
    excluded = minutes(start, end, plan["maintenance"])
    available = minutes(start, end, operator["healthy"])
    outage = minutes(start, end, operator["outages"])
    rows = zip(scheduled, excluded, available, outage, strict=True)
    if periods is None:
        totals = _count_minutes(rows)
    else:
        totals = Counter()
        for bucket in periods.values():
            counts = _count_minutes(islice(rows, bucket["minutes"]))
            totals.update(counts)
            bucket.update(counts)
            bucket["daysWithOrders"] = len(bucket["daysWithOrders"])
        require(next(rows, None) is None, "Monthly intervals leave uncounted minutes.")
    planned = totals["scheduled"]
    ok = meets_rate(totals["available"], planned)
    findings.needs(ok, "service-availability" if planned else "no-scheduled-minutes")
    return {**totals, "rateMet": ok}


def operations(plan, operator, findings):
    fields(operator, "healthy outages incidents tests restores materialChange")
    require(
        type(operator["materialChange"]) is bool, "Record material changes explicitly."
    )
    findings.needs(not operator["materialChange"], "restart-after-material-change")
    fields(operator["incidents"], " ".join(INCIDENTS))
    for k in INCIDENTS:
        if counter(operator["incidents"][k]):
            findings.stop.add(k)
    fields(operator["tests"], " ".join(EXERCISES))
    for k in EXERCISES:
        result = operator["tests"][k]
        if result is None:
            findings.hold.add("missing-" + k)
            continue
        fields(result, "passed evidenceSha256")
        digest(result["evidenceSha256"])
        require(type(result["passed"]) is bool, "Invalid exercise outcome.")
        if not result["passed"] and k in ("deniedIdentity", "afterWithdrawal"):
            findings.stop.add(k)
        else:
            findings.needs(result["passed"], k)
    restorations = operator["restores"]
    require(
        isinstance(restorations, dict)
        and set(restorations) <= set(plan["restoreDrills"]),
        "Unexpected restore drill.",
    )
    findings.needs(set(restorations) == set(plan["restoreDrills"]), "missing-restore")
    rpo = []
    rto = []
    for proof in restorations.values():
        fields(proof, "clean lossSeconds recoverySeconds evidenceSha256")
        digest(proof["evidenceSha256"])
        require(type(proof["clean"]) is bool, "Invalid restore outcome.")
        rpo.append(counter(proof["lossSeconds"]))
        rto.append(counter(proof["recoverySeconds"]))
        findings.needs(
            proof["clean"] and rpo[-1] <= 900 and rto[-1] <= 14400, "recovery-target"
        )
    return {
        "scheduledDrills": len(plan["restoreDrills"]),
        "recordedDrills": len(rpo),
        "maxLossSeconds": max(rpo, default=None),
        "maxRecoverySeconds": max(rto, default=None),
        "incidents": operator["incidents"],
    }


def earliest_end(start, phase):
    if phase == "pilot":
        return start + timedelta(days=90)
    month = (start.month - 1 + 6) % 12 + 1
    year = start.year + int(month <= start.month)
    return start.replace(
        year=year, month=month, day=min(start.day, calendar.monthrange(year, month)[1])
    )


@dataclass
class PlannedWindow:
    summary: dict
    plan: dict


@dataclass
class Review(PlannedWindow):
    orders: set
    receipts: set
    audits: set


def analyse(plan, pin, start, end, cutoff, records, hashes, *, monthly=False):
    periods = months(start, end) if monthly else None
    observed = Findings()
    expected = earliest_end(start, plan["phase"])
    observed.needs(end >= expected, "observation-duration")
    stats, orders, receipts, audits = exchange(
        plan, start, end, cutoff, records, observed, periods
    )
    ops = operations(plan, records["operator"], observed)
    uptime = availability(plan, records["operator"], start, end, observed, periods)
    summary = {
        "phase": plan["phase"],
        "site": plan["site"],
        "planSha256": pin,
        "exportSha256": hashes,
        "startUTC": plan["startUTC"],
        "endUTC": plan["endUTC"],
        "cutoffUTC": cutoff.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "earliestEndUTC": expected.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "orders": stats,
        "minutes": uptime,
        "operations": ops,
        **observed.result(),
    }
    if periods is not None:
        summary["monthly"] = list(periods.values())
    return Review(summary, plan, orders, receipts, audits)


def _joint_scope(pilots, routine):
    """Validate the scope, signers and qualification before using any observations."""
    require(
        1 <= len(pilots) <= 2 and len(routine) in (0, 2),
        "Use one or two pilot records, then both routine records.",
    )
    result = Findings()
    result.needs(len(pilots) == 2, "second-pilot")
    windows = pilots + routine
    first = pilots[0].plan
    for name in ("evidenceClass", "releaseSha256", "profileSha256"):
        require(
            all(item.plan[name] == first[name] for item in windows),
            "The observations use different scopes.",
        )
    participants = {}
    for item in windows:
        result.stop.update(item.summary["stop"])
        result.hold.update(item.summary["hold"])
        for role, key in item.plan["publicKeys"].items():
            identity = (role, None if role == "supplier" else item.plan["site"])
            if participants.setdefault(key, identity) != identity:
                result.hold.add("independent-signers")
    by_site = {record.plan["site"]: record for record in pilots}
    require(len(by_site) == len(pilots), "One site cannot fill both positions.")
    if routine:
        require(
            len(pilots) == 2 and {r.plan["site"] for r in routine} == set(by_site),
            "The same two pilots must precede routine use.",
        )
        latest = max(utc(r.summary["cutoffUTC"]) for r in pilots)
        decisions = set()
        for item in routine:
            prior = by_site[item.plan["site"]]
            approval = item.plan["qualification"]
            decisions.add((approval["decisionSha256"], approval["qualifiedUTC"]))
            require(
                approval["pilotPlanSha256"] == prior.summary["planSha256"]
                and utc(approval["qualifiedUTC"]) >= latest,
                "Missing or premature joint qualification reference.",
            )
        require(len(decisions) == 1, "Confirm one decision covering both pilots.")
    return result


def joint(pilots: list[Review], routine: list[Review]):
    result = _joint_scope(pilots, routine)
    windows = pilots + routine
    first = pilots[0].plan
    seen_orders = set()
    seen_receipts = set()
    seen_audits = set()
    for item in windows:
        if seen_orders & item.orders:
            result.hold.add("orders-counted-twice")
        if seen_receipts & item.receipts:
            result.stop.add("receipt-reused-across-windows")
        if seen_audits & item.audits:
            result.hold.add("order-audit-reused-across-windows")
        seen_audits.update(item.audits)
        seen_orders.update(item.orders)
        seen_receipts.update(item.receipts)
    return {
        "siteReview": 1,
        "evidenceClass": first["evidenceClass"],
        "releaseSha256": first["releaseSha256"],
        "profileSha256": first["profileSha256"],
        "sites": len(pilots),
        "routineWindows": len(routine),
        "approvalGranted": False,
        "trlAwarded": None,
        "scope": "Arithmetic and signed export consistency only. Check source ledgers, administrator independence, authority, actual receipt signatures, release qualification, operating sites and sustained use separately.",
        "windows": [r.summary for r in windows],
        **result.result(),
    }


def check_plan(folder: Path, pin: str, phase: str, synthetic: bool):
    """Read only the pinned plan. No exports, signatures or operator observations."""
    plan = read_plan(folder, pin)
    start, end, cutoff = plan_bounds(plan, phase, synthetic)
    for key in plan["publicKeys"].values():
        public_signer(key)
        # Ask the same OpenSSH installation used during the eventual export review.
        # Neither the key nor its fingerprint belongs in the aggregate report.
        parsed = subprocess.run(
            ["ssh-keygen", "-l", "-f", "-"],
            input=(key + "\n").encode("ascii"),
            capture_output=True,
            timeout=10,
            check=False,
        )
        require(
            parsed.returncode == 0, "OpenSSH could not read an enrolled public key."
        )

    scheduled = minutes(start, end, plan["scheduled"])
    excluded = minutes(start, end, plan["maintenance"])
    omitted = sum(active & off for active, off in zip(scheduled, excluded, strict=True))
    eligible = scheduled.count(1) - omitted
    earliest = earliest_end(start, phase)
    findings = Findings()
    findings.needs(end >= earliest, "observation-duration")
    findings.needs(eligible > 0, "no-scheduled-minutes")
    summary = {
        "site": plan["site"],
        "phase": phase,
        "planSha256": pin,
        "startUTC": plan["startUTC"],
        "endUTC": plan["endUTC"],
        "earliestEndUTC": earliest.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cutoffUTC": cutoff.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "receiptSeconds": plan["receiptSeconds"],
        "minimumOrders": plan["minimumOrders"],
        "scheduledMinutes": eligible,
        "excludedMinutes": omitted,
        "maximumUnavailableMinutes": eligible // RATE_DENOMINATOR,
        "maximumLateAtMinimumVolume": plan["minimumOrders"] // RATE_DENOMINATOR,
        "plannedDrills": len(plan["restoreDrills"]),
        **findings.result(),
    }
    return PlannedWindow(summary, plan)


def plan_report(pilots: list[PlannedWindow], routine: list[PlannedWindow]):
    findings = _joint_scope(pilots, routine)
    return {
        "sitePlanCheck": 1,
        "evidenceClass": pilots[0].plan["evidenceClass"],
        "sites": len(pilots),
        "routineWindows": len(routine),
        "approvalGranted": False,
        "trlAwarded": None,
        "observationsChecked": False,
        "scope": "Plan consistency and timing only. Verify authorisation, signing authority, actual deployment and signed observations separately.",
        "plans": [r.summary for r in pilots + routine],
        **findings.result(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for phase in ("pilot", "routine"):
        parser.add_argument(
            "--" + phase,
            action="append",
            nargs=2,
            metavar=("DIRECTORY", "PLAN_SHA256"),
            default=[],
            required=phase == "pilot",
            help="Repeat for the other site. Use an independently agreed plan hash.",
        )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--plans-only",
        action="store_true",
        help="Inspect pinned plans before collecting data. Do not read or credit observations.",
    )
    mode.add_argument(
        "--monthly",
        action="store_true",
        help="Include monthly order and service totals for the continuity review.",
    )
    parser.add_argument(
        "--synthetic",
        action="store_true",
        help="Allow synthetic examples only. Keep these out of operational evidence.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Fresh path for the aggregate report.",
    )
    args = parser.parse_args()

    def read(items, phase):
        if args.plans_only:
            return [
                check_plan(Path(folder), pin, phase, args.synthetic)
                for folder, pin in items
            ]
        return [
            analyse(
                *load(Path(folder), pin, phase, args.synthetic), monthly=args.monthly
            )
            for folder, pin in items
        ]

    try:
        require(
            len(args.pilot) <= 2 and len(args.routine) in (0, 2), "Invalid site count."
        )
        report = plan_report if args.plans_only else joint
        result = report(read(args.pilot, "pilot"), read(args.routine, "routine"))
        with args.output.open("x", encoding="utf-8") as file:
            file.write(json.dumps(result, indent=2) + "\n")
        if args.plans_only:
            print("plans only — no observations checked")
        print(result["evidenceClass"], result["status"], "— no automatic approval")
        return 0 if result["status"] == "review" else 1
    except EvidenceProblem as error:
        print("Evidence rejected.", error, file=sys.stderr)
        return 2
    except FileExistsError:
        print(
            "Choose a fresh output path. The earlier report was kept.", file=sys.stderr
        )
        return 2
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        RecursionError,
        subprocess.SubprocessError,
    ):
        print(
            "Evidence rejected. Review the external plan pin, keys, signed file set, UTC sequence, site scope and unused output path.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
