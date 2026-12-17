"""Portable handoffs. Never include a draft, source excerpt, history or peer list."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .buyer import read_buyer
from .buyer_schema import MAX_REQUEST, Buyer, BuyerV2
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


@dataclass(frozen=True)
class Delivery:
    file: str
    product: bytes
    product_sha256: str
    format: str
    target: str
    buyer: Buyer | None

    def check_model(self, fmt: str, target: str) -> None:
        if fmt != self.format or target != self.target:
            raise StudioError(
                "The enclosed file does not use the reported version and format."
            )


def unwrap_delivery(data: bytes) -> Delivery:
    """Check receipt integrity without using its findings as local evidence."""
    parts = read_zip(data, delivery=True)
    raw = parts.get("/checks.json")
    if not raw or len(raw) > MIB:
        raise StudioError(
            "Choose a single-product buyer ZIP with its checks.json report."
        )
    receipt = read_json(raw)
    report = receipt.get("report")
    if (
        type(receipt.get("studioDelivery")) is not int
        or receipt.get("studioDelivery") != 1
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
    product_sha256 = digest(product) if product else ""
    if (
        receipt.get("file") != filename
        or not product
        or type(report.get("size")) is not int
        or len(product) != report.get("size")
        or len(product) > MAX_TOTAL
        or product_sha256 != report.get("sha256")
    ):
        raise StudioError(
            "File size or SHA-256 differs from the included delivery report. Keep the original ZIP and check with the sender."
        )
    expected = {"/checks.json", "/Review.txt", "/" + filename}
    buyer = read_buyer(report.get("buyer"))
    if isinstance(buyer, BuyerV2):
        if digest(compact(buyer.model_dump())) != report.get("buyerSha256"):
            raise StudioError("The buyer request does not match the reviewed digest.")
    elif "buyerSha256" in report or "requirements" in report:
        raise StudioError("This delivery report is missing its original v2 request.")
    if buyer:
        expected.add("/buyer.request.json")
        request = parts.get("/buyer.request.json", b"{}")
        enclosed = read_json(request) if len(request) <= MAX_REQUEST else {}
        if (
            type(enclosed.get("schemaVersion")) is not int
            or enclosed != buyer.model_dump()
            or (isinstance(buyer, BuyerV2) and digest(request) != report["buyerSha256"])
            or buyer.target != target
            or buyer.format != fmt
        ):
            raise StudioError("The request does not match the delivery report.")
    if parts.keys() != expected:
        raise StudioError("The buyer ZIP contains missing or unexpected entries.")
    return Delivery(filename, product, product_sha256, fmt, target, buyer)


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
