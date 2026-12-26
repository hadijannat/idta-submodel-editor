# SPDX-License-Identifier: MPL-2.0
"""Reopen the managed browser deliveries using only the isolated installed wheel."""

from __future__ import annotations

import base64
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def compare_inspection(saved, verdict):
    """Check all common fields, allowing only the expected source and fresh timestamp."""
    browser, installed = dict(saved), dict(verdict)
    if browser.pop("originalSource", None) != "file":
        raise ValueError("The buyer must supply their separate original.")
    for report in (browser, installed):
        timestamp = datetime.fromisoformat(report.pop("checkedAt"))
        if timestamp.utcoffset() is None or timestamp.utcoffset().total_seconds() != 0:
            raise ValueError("Expected UTC inspection timestamp.")
    if json.dumps(browser, sort_keys=True) != json.dumps(installed, sort_keys=True):
        raise ValueError("Browser and buyer inspection reports disagree.")


def combined_verdict(record, inspection, check):
    if (
        set(record)
        != {
            "studioQuantityInspection",
            "originalSource",
            "passed",
            "inspection",
            "quantity",
        }
        or type(record["studioQuantityInspection"]) is not int
        or record["studioQuantityInspection"] != 1
        or record["originalSource"] != "file"
        or type(inspection["passed"]) is not bool
        or type(check["passed"]) is not bool
        or record["passed"] is not (inspection["passed"] and check["passed"])
        or "originalSource" in record["inspection"]
        or "originalSource" in record["quantity"]
        or record["quantity"]["checkedAt"] != record["inspection"]["checkedAt"]
    ):
        raise ValueError("Invalid combined inspection record.")
    for key, source in [("quantity", check), ("inspection", inspection)]:
        compare_inspection({**record[key], "originalSource": "file"}, source)


def verify(item):
    from idta_smt.product_checks import read_product
    from idta_smt.quantities import check_quantities
    from idta_smt.received import unwrap_delivery
    from idta_smt.verifier import inspect_receipt

    order = base64.b64decode(item["original"], validate=True)
    archive = base64.b64decode(item["archive"], validate=True)
    product = unwrap_delivery(archive).product
    if (
        digest(order) != item["expected"]["order"]
        or digest(product) != item["expected"]["product"]
        or digest(archive) != item["deliverySha256"]
    ):
        raise ValueError("The buyer received different bytes.")
    for raw, kind, expected in ((archive, "zip", "matched"), (product, "aasx", "bare")):
        result = inspect_receipt(raw, kind, order)
        if kind == "zip":
            compare_inspection(item["inspection"], result)
        if (
            result["passed"] is not True
            or result["requestMatch"] != expected
            or result["reader"]["status"] != "passed"
            or result["sha256"] != digest(product)
            or result["input"]["sha256"] != digest(raw)
            or result["original"]["sha256"] != digest(order)
        ):
            raise ValueError("The installed verifier rejected a delivery.")
    other = json.loads(order)
    other["version"] = "2026.2"
    rejected = inspect_receipt(archive, "zip", json.dumps(other).encode())
    if rejected["passed"] is not False or rejected["requestMatch"] != "different":
        raise ValueError("The buyer must refuse a delivery against a different order.")
    parts = read_product(product, "aasx", "3.1").parts
    actual = {
        part.path: [part.media, len(part.content), digest(part.content)]
        for part in parts
    }
    if (
        actual != item["parts"]
        or len(parts) != item["expected"]["files"]
        or len(actual) != len(parts)
    ):
        raise ValueError("A delivered attachment changed.")
    proof = {
        "name": item["name"],
        "productSha256": digest(product),
        "zipSha256": digest(archive),
        "attachments": len(parts),
        "buyerZip": "matched",
        "sharedInspectionFields": "matched",
        "barePackage": "passed",
        "differentOrder": "refused",
    }
    if item.get("agreement"):
        terms = base64.b64decode(item["agreement"], validate=True)
        result = check_quantities(order, archive, terms)
        if (
            result["passed"] is not True
            or result["productSha256"] != digest(product)
            or result["agreementSha256"] != digest(terms)
        ):
            raise ValueError("The agreed measurement was not preserved.")
        combined_verdict(
            item["combined"], inspect_receipt(archive, "zip", order), result
        )
        altered = item["changedUnit"]
        other_zip = base64.b64decode(altered["archive"], validate=True)
        other_report = inspect_receipt(other_zip, "zip", order)
        different = check_quantities(order, other_zip, terms)
        if (
            other_report["passed"] is not True
            or other_report["sha256"] == digest(product)
            or different["passed"] is not False
            or different["failures"] != [{"index": 0, "reason": "unit-mismatch"}]
        ):
            raise ValueError(
                "The changed technical product must fail the separate check."
            )
        combined_verdict(altered["combined"], other_report, different)
        other_unit = json.loads(terms)
        other_unit["quantities"][0]["unitId"] = "http://qudt.org/vocab/unit/PA"
        if (
            check_quantities(order, archive, json.dumps(other_unit).encode())["passed"]
            is not False
        ):
            raise ValueError("Expected a refusal for the changed unit.")
        proof.update(
            agreementSha256=digest(terms),
            measurement="matched",
            combinedReports="matched",
            changedDeliveryUnit="refused",
            changedProductSha256=other_report["sha256"],
            differentUnit="refused",
        )
    return proof


if __name__ == "__main__":
    import idta_smt

    if not Path(idta_smt.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("The buyer must use its own installation.")
    print(json.dumps([verify(item) for item in json.load(sys.stdin)]))
