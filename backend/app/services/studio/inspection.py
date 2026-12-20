"""Buyer-side evidence for a received file. No product writer or draft storage."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone

from . import releases
from .buyer import read_buyer
from .buyer_schema import MAX_REQUEST, Buyer, BuyerV1, BuyerV2
from .received import Delivery, SCOPE, unwrap_delivery
from .models import compact, issue, source_for, verify_model
from .product_checks import (
    Reader,
    base_report,
    evaluate_product,
    independent_read,
    read_back,
    read_product,
)
from .safety import MAX_TOTAL, MIB, StudioError, digest, read_json


def _terms(buyer: Buyer) -> dict:
    terms = buyer.model_dump()
    if isinstance(buyer, BuyerV1):
        # The legacy profile stored checkbox selections in click order.
        for key in ("require", "languages"):
            terms[key] = sorted(terms[key])
    return terms


def _comparison(buyer: Buyer, delivery: Delivery | None) -> str:
    if delivery is None:
        return "bare"
    if delivery.buyer is None:
        return "missing"
    return "matched" if _terms(buyer) == _terms(delivery.buyer) else "different"


def _identity(data: bytes) -> dict:
    return {"size": len(data), "sha256": digest(data)}


def inspect_receipt(data: bytes, fmt: str, original: bytes) -> dict:
    """Preserve the HTTP and Python receipt contract around the measured verdict."""
    result = assess_receipt(
        data,
        fmt,
        original,
        registry=releases.pins(releases.CURRENT),
        probe=independent_read,
    )
    return {
        **result,
        "checkedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": SCOPE,
    }


def assess_receipt(
    data: bytes,
    fmt: str,
    original: bytes,
    *,
    registry: Mapping[str, str],
    probe: Reader | None,
) -> dict:
    """Check bytes without a clock. Supplied pins can only narrow the installed guides."""
    installed = releases.pins(releases.CURRENT)
    pins = {code: pin for code, pin in registry.items() if installed.get(code) == pin}

    def check_guide(code: str | None) -> None:
        if code is not None and releases.release_pin(source_for(code)) != pins.get(
            code
        ):
            raise releases.ReleaseMismatch(
                "The guide differs from the trusted inspection registry."
            )

    if not original or len(original) > MAX_REQUEST:
        raise StudioError("Choose one original buyer request of at most 64 KiB.")
    terms = read_json(original)
    buyer = read_buyer(terms)
    if not buyer:
        raise StudioError("Choose an original buyer request.")
    if buyer.model_dump() != terms:
        raise StudioError(
            "Supply the original request without extra whitespace in its fields."
        )
    if fmt not in ("json", "xml", "aasx", "zip"):
        raise StudioError("Choose one AASX, JSON, XML or single-product buyer ZIP.")
    if len(data) > MAX_TOTAL + (2 * MIB if fmt == "zip" else 0):
        raise StudioError("This delivery exceeds the supported size.")
    delivery = unwrap_delivery(data) if fmt == "zip" else None
    for order in (buyer, delivery.buyer if delivery else None):
        if isinstance(order, BuyerV2):
            for guide in order.guides:
                if pins.get(guide.guide) != guide.releaseHash:
                    raise releases.ReleaseMismatch(
                        "The request differs from the trusted inspection registry."
                    )
    raw = delivery.product if delivery else data
    # Bare JSON has no namespace. Check the metamodel requested by the buyer.
    # A ZIP declares a version, which must also match the buyer's version.
    product = read_product(
        raw,
        delivery.format.split("-")[0] if delivery else fmt,
        delivery.target if delivery else buyer.target,
    )
    if delivery:
        delivery.check_model(product.format, product.target)
    comparison = _comparison(buyer, delivery)
    obj, parts = product.environment, product.parts
    report = base_report(product.format, product.target, parts, buyer)
    submitted = _identity(data)
    report.update(
        studioInspection=1,
        original=_identity(original),
        input={"kind": "zip" if delivery else "product", **submitted},
        size=len(raw),
        sha256=delivery.product_sha256 if delivery else submitted["sha256"],
        targetBasis="xml-namespace"
        if product.format.endswith("xml")
        else "delivery-report"
        if delivery
        else "buyer-request",
        requestMatch=comparison,
        enclosed=delivery.buyer.model_dump() if delivery and delivery.buyer else None,
        passed=False,
    )
    if "buyerSha256" not in report:
        report["buyerSha256"] = digest(compact(report["buyer"]))
    issues = []
    if comparison in ("missing", "different"):
        message = (
            "The buyer ZIP has no request to compare."
            if comparison == "missing"
            else "The enclosed request differs from the original you selected."
        )
        issues.append(issue("buyer", message, "request"))
    if buyer.format != product.format:
        issues.append(
            issue(
                "buyer",
                "The received format differs from the requested format.",
                "format",
            )
        )
    if buyer.target != product.target:
        issues.append(
            issue(
                "buyer",
                "The received AAS version differs from the requested version.",
                "target",
            )
        )
    issues.extend(product.issues)
    issues.extend(verify_model(obj, product.target))
    issues.extend(evaluate_product(report, obj, parts, buyer, set(), check_guide))
    # Decide from all findings. Reserve space for the read-back result even
    # when model advice alone would fill the entire visible list.
    if not any(i["severity"] == "error" for i in issues):
        report["passed"] = read_back(report, raw, obj, parts, buyer, probe=probe)
    reader_issues = report["issues"]
    ordered = sorted(
        issues, key=lambda i: (i["severity"] != "error", i["group"] != "buyer")
    )
    report["issues"] = reader_issues + ordered[: 150 - len(reader_issues)]
    report["omittedIssues"] = max(0, len(issues) + len(reader_issues) - 150)
    return report
