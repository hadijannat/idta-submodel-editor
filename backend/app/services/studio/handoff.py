"""Portable handoffs. Never include a draft, source excerpt, history or peer list."""

from __future__ import annotations

from datetime import datetime, timezone

from .delivery import inspect, review
from .models import compact
from .package import archive
from .received import SCOPE, unwrap_delivery
from .received import Delivery as Delivery
from .safety import MAX_TOTAL, MIB, StudioError, b64, digest, read_zip
from .writer_profiles import EXPLICIT_INSTANCE


def deliver(payload: dict, peers: set[str]) -> dict:
    report, data = review(payload, peers, include_data=False)
    if not data or not report["ready"] or digest(data) != payload.get("expectedSha256"):
        raise StudioError("The reviewed file has changed. Close and reopen the review.")

    if report.get("buyerSha256") != payload.get("expectedBuyerSha256"):
        raise StudioError("The buyer request has changed. Close and reopen the review.")

    filename = "product." + report["format"].split("-")[0]
    checked = datetime.now(timezone.utc).isoformat(timespec="seconds")
    receipt = {
        "studioDelivery": 1,
        "checkedAt": checked,
        "file": filename,
        "report": report,
        "scope": SCOPE,
    }
    summary = [
        "Supplier Studio   /   Delivery review",
        "",
        f"{filename}   ·   AAS {report['target']}   ·   {report['format']}",
        f"{report['size']} bytes   ·   {checked}",
        f"SHA-256   {report['sha256']}",
        "",
        "Checks",
        f"  {report['engine']}   ·   passed",
        "  Same model and file parts after reopening",
        f"  {report['definitions']} concept descriptions   ·   {len(report['parts'])} file parts",
        f"  Independent read-back   ·   {report['reader']['status']}",
        "",
        "Open product.* in the recipient's AAS tool. Keep checks.json with it.",
        "Supplier Studio can also open this complete ZIP and compare the file with the report.",
        "",
        SCOPE,
    ]
    if report.get("writerProfile") == EXPLICIT_INSTANCE:
        summary.extend(
            [
                "",
                f"AAS 3.1   ·   {report['writerProfile']}",
                f"  Instance kinds made explicit   ·   {report['explicitInstanceDefaults']}",
            ]
        )
    elif "writerProfile" in report:
        summary.extend(
            [
                "",
                f"BaSyx Java   ·   {report['writerProfile']}",
                f"  Order flags made explicit   ·   {report['explicitOrderDefaults']}",
            ]
        )
    if "requirements" in report:
        checks = [r for g in report["requirements"] for r in g["rules"]]
        summary.extend(
            [
                "",
                f"Buyer requirements   ·   {report['buyer']['name']} v{report['buyer']['version']}",
                f"  {len(report['requirements'])} guides, {sum(r['passed'] for r in checks)} of {len(checks)} field rules met.",
                "  Compare buyer.request.json with your own request and run a fresh review.",
            ]
        )
    if report.get("legacyIec61360"):
        summary.extend(
            [
                "",
                f"Older IEC 61360 references retained in concept descriptions · {report['legacyIec61360']}",
                "See IDTA 01003-a v3.1.1 and confirm the receiving tool accepts these aliases.",
            ]
        )
    if report["materialIdDifferences"]:
        summary.extend(
            [
                "",
                "IDTA 02034 · Confirm the semantic ID mapping with the recipient.",
                "The file preserves the template IDs. The PDF uses different IDs in Tables 1 and 2.",
            ]
        )
        for row in report["materialIdDifferences"]:
            summary.extend(
                [
                    f"  {row['element']}",
                    f"    Template 1.0.1   {row['template']}",
                    f"    PDF   {row['pdf']}",
                ]
            )
    if report["issues"]:
        summary.extend(["", "Review these warnings before use"])
        if report.get("omittedIssues"):
            summary.append(
                f"  Additional warnings omitted from this report · {report['omittedIssues']}"
            )
        summary.extend(
            "  " + item["message"].replace("\n", " ") for item in report["issues"]
        )

    receipt_bytes = compact(receipt)
    if len(receipt_bytes) > MIB:
        raise StudioError(
            "The report is too large to bundle. Download the file and report separately."
        )
    files = {
        filename: data,
        "checks.json": receipt_bytes,
        "Review.txt": ("\n".join(summary) + "\n").encode(),
    }
    if report["buyer"]:
        files["buyer.request.json"] = compact(report["buyer"])
    package = archive(files)
    # Verify the finished ZIP, independently of the AASX read-back above.
    if len(package) > MAX_TOTAL + 2 * MIB or read_zip(package, delivery=True) != {
        "/" + k: v for k, v in files.items()
    }:
        raise StudioError("Could not verify the complete buyer ZIP.")
    return {"data": b64(package), "sha256": digest(package), "fileSha256": digest(data)}


def open_delivery(data: bytes) -> dict:
    delivery = unwrap_delivery(data)
    result = inspect(delivery.product, delivery.format.split("-")[0], delivery.target)
    delivery.check_model(result["source"]["format"], result["source"]["target"])
    result["delivery"] = {
        "file": delivery.file,
        "archiveSha256": digest(data),
        "buyer": delivery.buyer.model_dump() if delivery.buyer else None,
    }
    return result
