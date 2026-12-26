# SPDX-License-Identifier: MPL-2.0
"""Additional buyer-held quantity checks for one already inspected delivery."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, ValidationError, field_validator, model_validator

from .buyer_schema import StrictRecord
from .inspection import inspect_receipt
from .model_data import nodes
from .product_checks import read_product
from .received import unwrap_delivery
from .safety import StudioError, digest, read_json

Identifier = Annotated[str, Field(min_length=1, max_length=2048, pattern=r"^\S+$")]


class ExpectedQuantity(StrictRecord):
    submodelId: Identifier
    semanticId: Identifier
    value: Annotated[
        str, Field(max_length=128, pattern=r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$")
    ]
    unitId: Identifier


class QuantityAgreement(StrictRecord):
    """The buyer keeps these expected values separately from the supplier."""

    quantityAgreement: Literal[1]
    requestSha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    globalAssetId: Identifier
    quantities: list[ExpectedQuantity] = Field(min_length=1, max_length=128)

    @field_validator("quantityAgreement", mode="before")
    @classmethod
    def whole_version(cls, value: object) -> int:
        if type(value) is not int:
            raise ValueError("Use an integer agreement version.")
        return value

    @model_validator(mode="after")
    def unique_keys(self) -> QuantityAgreement:
        keys = {(q.submodelId, q.semanticId) for q in self.quantities}
        if len(keys) != len(self.quantities):
            raise ValueError("Use one expectation per quantity in a submodel.")
        return self


def _reference(identifier: str) -> dict:
    return {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": identifier}],
    }


def _compare(environment: dict, agreement: QuantityAgreement) -> list[dict]:
    shells = environment.get("assetAdministrationShells", [])
    if (
        len(shells) != 1
        or shells[0]["assetInformation"].get("globalAssetId") != agreement.globalAssetId
    ):
        return [{"reason": "asset-mismatch"}]

    # Count matches first. A second occurrence with the same semantic identifier
    # cannot be hidden behind one correct answer or an alternative reference type.
    expected = {(q.submodelId, q.semanticId): [] for q in agreement.quantities}
    for model in environment.get("submodels", []):
        for _, item in nodes(model):
            keys = item.get("semanticId", {}).get("keys", [])
            if keys:
                matches = expected.get((model["id"], keys[0]["value"]))
                if matches is not None:
                    matches.append(item)

    failures = []
    for index, q in enumerate(agreement.quantities):
        rows = expected[q.submodelId, q.semanticId]
        if len(rows) != 1:
            reason = "ambiguous" if rows else "missing"
        elif (
            rows[0]["modelType"] != "Property"
            or rows[0].get("semanticId") != _reference(q.semanticId)
            or rows[0].get("valueType") != "xs:decimal"
            or "valueId" in rows[0]
        ):
            reason = "property-type"
        elif rows[0].get("value") != q.value:
            reason = "value-mismatch"
        elif rows[0].get("supplementalSemanticIds") != [_reference(q.unitId)]:
            reason = "unit-mismatch"
        else:
            continue
        failures.append({"index": index, "reason": reason})
    return failures


def check_quantities(original: bytes, archive: bytes, agreement: bytes) -> dict:
    """Compare exact decimal strings and unit references. Never perform conversions."""
    return inspect_quantities(original, archive, agreement)["quantity"]


def inspect_quantities(original: bytes, archive: bytes, agreement: bytes) -> dict:
    """Inspect once. Keep both outcomes and make the combined verdict explicit."""
    try:
        terms = QuantityAgreement.model_validate(read_json(agreement))
    except ValidationError as exc:
        raise StudioError("Choose a valid, unambiguous quantity agreement.") from exc

    request_hash = digest(original)
    if terms.requestSha256 != request_hash:
        raise StudioError("The quantity agreement belongs to a different request.")

    report = inspect_receipt(archive, "zip", original)
    result = {
        "quantityCheck": 1,
        "passed": False,
        "requestSha256": request_hash,
        "inputSha256": digest(archive),
        "agreementSha256": digest(agreement),
        "productSha256": report["sha256"],
        "checkedAt": report["checkedAt"],
        "expected": len(terms.quantities),
        "failures": [],
    }
    if (
        not report["passed"]
        or report["requestMatch"] != "matched"
        or (report.get("reader") or {}).get("status") != "passed"
    ):
        result["failures"] = [{"reason": "inspection-or-reader-failed"}]
    else:
        # Use the same bounded bytes even if a file changes after inspection.
        delivery = unwrap_delivery(archive)
        if not delivery.format.startswith("aasx-"):
            raise StudioError("Quantity checks require an AASX buyer delivery.")
        product = read_product(delivery.product, "aasx", delivery.target)
        result["failures"] = _compare(product.environment, terms)
        result["passed"] = not result["failures"]
    return {
        "studioQuantityInspection": 1,
        "passed": report["passed"] and result["passed"],
        "inspection": report,
        "quantity": result,
    }
