"""Portable handoffs. Never include a draft, source excerpt, history or peer list."""

from __future__ import annotations

from datetime import datetime, timezone

from .buyer import read_buyer
from .delivery import inspect, review
from .models import ENGINES, FORMATS, compact
from .package import archive
from .safety import MAX_TOTAL, MIB, StudioError, b64, digest, read_json, read_zip

SCOPE = (
    "Local checks only. The report is unsigned. Customer import, certification "
    "and regulatory compliance have not been tested."
)


def deliver(payload: dict, peers: set[str]) -> dict:
    report, data = review(payload, peers, include_data=False)
    if not data or not report["ready"] or digest(data) != payload.get("expectedSha256"):
        raise StudioError("The reviewed file has changed. Close and reopen the review.")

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
    parts = read_zip(data, delivery=True)
    raw = parts.get("/checks.json")
    if not raw or len(raw) > MIB:
        raise StudioError(
            "Choose a single-product buyer ZIP with its checks.json report."
        )
    receipt = read_json(raw)
    report = receipt.get("report")
    if (
        receipt.get("studioDelivery") != 1
        or not isinstance(report, dict)
        or report.get("ready") is not True
        or report.get("roundtrip") is not True
    ):
        raise StudioError("This ZIP does not contain a completed delivery report.")
    fmt = report.get("format")
    target = report.get("target")
    if (
        not isinstance(fmt, str)
        or fmt not in FORMATS
        or not isinstance(target, str)
        or target not in ENGINES
    ):
        raise StudioError("The delivery report has an unknown model version or format.")
    extension = fmt.split("-")[0]
    filename = "product." + extension
    product = parts.get("/" + filename)
    if (
        receipt.get("file") != filename
        or not product
        or len(product) != report.get("size")
        or len(product) > MAX_TOTAL
        or digest(product) != report.get("sha256")
    ):
        raise StudioError(
            "File size or SHA-256 differs from the included delivery report. Keep the original ZIP and check with the sender."
        )
    expected = {"/checks.json", "/Review.txt", "/" + filename}
    buyer = read_buyer(report.get("buyer"))
    if buyer:
        expected.add("/buyer.request.json")
        if (
            read_json(parts.get("/buyer.request.json", b"{}")) != buyer.model_dump()
            or buyer.target != target
            or buyer.format != fmt
        ):
            raise StudioError("The request does not match the delivery report.")
    if parts.keys() != expected:
        raise StudioError("The buyer ZIP contains missing or unexpected entries.")
    # Re-evaluate the enclosed model. Never import a sender's verdict as local evidence.
    result = inspect(product, extension, target)
    if result["source"]["format"] != fmt or result["source"]["target"] != target:
        raise StudioError(
            "The enclosed file does not use the reported version and format."
        )
    result["delivery"] = {
        "file": filename,
        "archiveSha256": digest(data),
        "buyer": buyer.model_dump() if buyer else None,
    }
    return result
