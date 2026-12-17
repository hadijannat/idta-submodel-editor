"""Cross-language examples for overlapping local product checks."""

import json
from pathlib import Path

import pytest

from app.services.studio import attachments, delivery
from app.services.studio.models import field
from app.services.studio.package import Part
from app.services.studio.product_checks import _identity_checks
from .test_studio import unit

CASES = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "frontend/tests/contracts/product-model.json"
    ).read_text(encoding="utf-8")
)


@pytest.mark.parametrize("case", CASES["identities"], ids=lambda c: c["name"])
def test_identity_and_reference_feedback(case):
    links = []
    for value in case["links"]:
        keys = [{"type": case.get("keyType", "Submodel"), "value": value}]
        if case.get("nested"):
            keys.append({"type": "Property", "value": "label"})
        links.append({"type": "ModelReference", "keys": keys})
    obj = {
        "assetAdministrationShells": [
            {
                "id": "urn:shell:1",
                "assetInformation": {
                    "globalAssetId": "urn:asset:1",
                    "assetKind": "Instance",
                },
                "submodels": links,
            }
        ],
        "submodels": [
            {"id": value, "kind": case.get("kind", "Instance")} for value in case["ids"]
        ],
    }
    assert (not _identity_checks(obj, set())) is case["valid"]


@pytest.mark.parametrize("case", CASES["files"], ids=lambda c: c["value"])
def test_package_part_resolution(case):
    element = {"modelType": "File", "value": case["value"]}
    if "contentType" in case:
        element["contentType"] = case["contentType"]
    # Only the reference and the inventory are checked. No AASX or PDF is decoded here.
    part = Part(case["path"], "application/pdf", b"", case.get("role", "file"))
    issues = attachments.file_checks(
        {"submodels": [element]}, [part], (), embedded=False
    )
    assert (not any(item["severity"] == "error" for item in issues)) is case["valid"]


@pytest.mark.parametrize("case", CASES["countries"], ids=lambda c: c["value"])
def test_country_feedback_in_delivery(case):
    payload = unit()
    country = field(payload["environment"]["submodels"][0], "CountryCode")
    country["value"] = case["value"]
    report, data = delivery.review(payload, set())
    assert report["ready"] is case["valid"], report["issues"]
    assert (data is not None) is case["valid"]
    if not case["valid"]:
        assert any(
            x["group"] == "template" and "CountryCode" in x["path"]
            for x in report["issues"]
        ), report["issues"]
