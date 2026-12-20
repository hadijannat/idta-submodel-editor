# SPDX-License-Identifier: MPL-2.0
"""Open a single-product receipt without importing the supplier delivery writer."""

from __future__ import annotations

from dataclasses import dataclass

from .buyer import read_buyer
from .buyer_schema import MAX_REQUEST, Buyer, BuyerV2
from .models import ENGINES, FORMATS, compact
from .safety import MAX_TOTAL, MIB, StudioError, digest, read_json, read_zip

SCOPE = (
    "Local checks only. The report is unsigned. Customer import, certification "
    "and regulatory compliance have not been tested."
)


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
