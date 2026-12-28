# SPDX-License-Identifier: MPL-2.0
"""Reconcile a pinned 24-case workbook with a separately approved scope and receipts."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import file_receipt as receipt
import site_records as records
from site_records import counter, digest, fields, require

REVISION = "e60c559d511b2007"
BINDING = "site candidate receiver config"
SCOPE = BINDING + " pins rights support owner"
POSITIVES = tuple(f"P{n:02}" for n in range(1, 13))
NEGATIVES = tuple(f"N{n:02}-{enc}" for n in range(1, 7) for enc in ("JSON", "XML"))
REFS = "reviewer evidence"
GUIDES = (("02006", "4.0"), ("02003", "2.0.4"), ("02004@2.0.4", "2.0.4"))


def _fields():
    # Validate the entire document even though only A1 and A2 are reconciled.
    rules = dict.fromkeys(SCOPE.split())
    rules["candidate"] = r"sha256:[0-9a-f]{64}"
    for code in POSITIVES + NEGATIVES:
        prefix = code + "."
        rules.update({prefix + key: None for key in REFS.split()})
        rules[prefix + "original"] = r"[0-9a-f]{64}"
        rules[prefix + "decision"] = r"pass|fail"
        if code in POSITIVES:
            rules[prefix + "decision"] = r"pass|recovered|fail"
            rules[prefix + "product"] = rules[prefix + "rebuilt"] = r"[0-9a-f]{64}"
            rules[prefix + "recovery"] = None
    for participant in range(1, 11):
        rules[f"u{participant}"] = r"unaided|help|failed"
    for key in ["users", "count", "errors", "refusals", "loss", "issues"]:
        rules[key] = r"0|[1-9][0-9]{0,8}"
    for key in ["hours", "p95", "rto", "rpo"]:
        rules[key] = r"[0-9]{1,9}(?:\.[0-9]{1,6})?"
    rules["accessReview"] = r"pass|fail"
    rules.update(
        dict.fromkeys(
            [
                "sessions",
                "keyboard",
                "zoom",
                "locales",
                "traffic",
                "installs",
                "rotation",
                "monitor",
                "release",
                "rollback",
                "security",
                "oncall",
            ]
        )
    )
    return rules


RULES = _fields()


def blank_workbook():
    """Empty, importable data; no prefilled decisions or approvals."""
    return {"schema": 1, "revision": REVISION, "values": dict.fromkeys(RULES, "")}


def blank_scope():
    """A separate template for the reviewer. Empty strings require a decision."""
    return {
        "pilotScope": 1,
        "evidenceClass": "",
        "sitePlanSha256": "",
        "indexSha256": "",
        "scope": dict.fromkeys(SCOPE.split(), ""),
        "deliveries": {
            code: {"evidence": "", "reviewer": "", "recovery": ""} for code in POSITIVES
        },
        "refusals": {
            code: {"original": "", "evidence": "", "reviewer": ""} for code in NEGATIVES
        },
    }


def _text(value):
    require(
        isinstance(value, str)
        and value == value.strip()
        and len(value.encode("utf-16-le")) <= 320
        and not re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ufeff]", value),
        "Use short, single-line workbook labels.",
    )


def _workbook(data):
    fields(data, "schema revision values")
    require(
        counter(data["schema"]) == 1 and data["revision"] == REVISION,
        "Unsupported pilot workbook.",
    )
    values = data["values"]
    fields(values, " ".join(RULES))
    for key, rule in RULES.items():
        value = values[key]
        _text(value)
        require(
            not value or not rule or re.fullmatch(rule, value),
            "Invalid workbook value.",
        )
    require(
        not any(value for k, value in values.items() if k not in SCOPE.split())
        or all(values[k] for k in BINDING.split()),
        "Bind observations to the site, image, receiver and configuration.",
    )
    return values


def _scope(data, window, index_pin):
    fields(
        data,
        "pilotScope evidenceClass sitePlanSha256 indexSha256 scope deliveries refusals",
    )
    plan = window.plan
    require(
        counter(data["pilotScope"]) == 1
        and plan["phase"] == "pilot"
        and data["evidenceClass"] == plan["evidenceClass"]
        and data["sitePlanSha256"] == window.pin
        and data["indexSha256"] == index_pin,
        "The approved scope must cover this pilot, site plan and order index.",
    )
    scope = data["scope"]
    fields(scope, SCOPE)
    require(
        scope["site"] == plan["site"]
        and scope["candidate"] == "sha256:" + plan["releaseSha256"],
        "The site or candidate does not match the signed pilot.",
    )
    fields(data["deliveries"], " ".join(POSITIVES))
    fields(data["refusals"], " ".join(NEGATIVES))
    for ref in data["deliveries"].values():
        fields(ref, REFS + " recovery")
    for ref in data["refusals"].values():
        fields(ref, REFS + " original")
        digest(ref["original"])
    for row in (scope, *data["deliveries"].values(), *data["refusals"].values()):
        for key, value in row.items():
            _text(value)
            require(
                value or key == "recovery", "Incomplete independently approved scope."
            )
    return data


def from_args(args, window, index_pin):
    book = getattr(args, "pilot_workbook", None)
    policy = getattr(args, "pilot_scope", None)
    if book is None and policy is None:
        return None
    require(book and policy, "Supply the workbook and its separate scope together.")

    def load(pair):
        path, pin = pair
        return records._load(receipt.bound(Path(path), 300000, digest(pin)))

    approved = _scope(load(policy), window, index_pin)
    return Matrix(_workbook(load(book)), approved, book[1], policy[1])


class Matrix:
    def __init__(self, values, approved, book_pin, scope_pin):
        self.values = values
        self.approved = approved
        self.book_pin = book_pin
        self.scope_pin = scope_pin
        self.missing = set()
        self.conflicts = set()
        self.observed = set()
        self.recovered = set()
        self.products = {}
        self.originals = {}
        self._compare("scope", approved["scope"])
        for code, ref in approved["refusals"].items():
            self._compare(code, dict(ref, decision="pass"))

        # A recorded failure remains a stop even if no accepted order exists.
        for code in POSITIVES:
            product = values[code + ".product"]
            rebuilt = values[code + ".rebuilt"]
            self._identify(code, values[code + ".original"], product)
            if values[code + ".decision"] == "fail" or (
                product and rebuilt and product != rebuilt
            ):
                self.conflicts.add(code)

    def _identify(self, code, original, product):
        # Required and full cases may share an original within one guide and encoding.
        if product:
            prior = self.products.setdefault(product, code)
            if prior != code or product == original:
                self.conflicts.update((code, prior))
        if original:
            family = POSITIVES.index(code) // 2
            previous = self.originals.setdefault(original, (family, code))
            if previous[0] != family:
                self.conflicts.update((code, previous[1]))

    def _compare(self, code, expected):
        for key, value in expected.items():
            actual = self.values[key if code == "scope" else code + "." + key]
            if actual != value:
                (self.conflicts if actual else self.missing).add(code)

    def observe(self, code, folder, record):
        """Use only the payload whose signature and register were already verified."""
        if code not in POSITIVES:
            return
        require(code not in self.observed, "Repeated signed pilot slot.")
        self.observed.add(code)
        raw = receipt.bound(folder / "buyer.json", 65536, record["receiptSha256"])
        facts = records._load(raw)["facts"]
        inspection = facts["inspection"]
        n = POSITIVES.index(code)
        guide, version = GUIDES[n // 4]
        encoding = "aasx-json" if n % 4 < 2 else "aasx-xml"
        if (inspection["guide"], inspection["version"], inspection["encoding"]) != (
            guide,
            version,
            encoding,
        ) or (inspection["agreementSha256"] is not None) != (guide == "02003"):
            self.conflicts.add(code)
        original = digest(facts["originalSha256"])
        product = digest(facts["productSha256"])
        self._identify(code, original, product)
        changes = facts["receiver"]["changes"]
        fields(changes, receipt.LIMITS)
        changed = any(counter(v) for v in changes.values())
        ref = self.approved["deliveries"][code]
        if changed != bool(ref["recovery"]):
            self.conflicts.add(code)
        if changed:
            self.recovered.add(code)
        self._compare(
            code,
            dict(
                ref,
                original=original,
                product=product,
                rebuilt=product,
                decision="recovered" if changed else "pass",
            ),
        )

    def summary(self):
        missing = (set(POSITIVES) - self.observed) | self.missing
        blocked = missing | self.conflicts
        return {
            "status": "stop" if self.conflicts else "hold" if missing else "review",
            "workbookSha256": self.book_pin,
            "scopeSha256": self.scope_pin,
            "signedMatches": len(self.observed - blocked),
            "recoveries": len(self.recovered),
            "manualRefusalReferences": len(set(NEGATIVES) - blocked),
            "missing": sorted(missing),
            "conflicts": sorted(self.conflicts),
            "releaseApproved": False,
            "limits": (
                "This matrix checks signed delivery receipts and manual refusal references. "
                "Only a separate pilotRefusals result checks signed refusal records. Verify "
                "execution, profiles and approvals independently. Other sections are unscored."
            ),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Print one blank pilot record.")
    parser.add_argument("template", choices=("workbook", "scope"))
    selected = parser.parse_args().template
    print(
        json.dumps(
            blank_workbook() if selected == "workbook" else blank_scope(), indent=2
        )
    )
