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


def test_the_whole_shared_corpus_runs():
    # A renamed key or a dropped row would otherwise shrink the comparison unnoticed.
    assert {name: len(rows) for name, rows in CASES.items()} == {
        "identities": 23,
        "files": 30,
        "countries": 8,
    }
    for name in ("identities", "files"):
        assert len({case["name"] for case in CASES[name]}) == len(CASES[name])


@pytest.mark.parametrize("case", CASES["identities"], ids=lambda c: c["name"])
def test_identity_and_reference_feedback(case):
    links = []
    for link in [
        *(
            {"keyType": case.get("keyType", "Submodel"), "value": value}
            for value in case["links"]
        ),
        *case.get("extraLinks", []),
    ]:
        keys = [{"type": link["keyType"], "value": link["value"]}]
        if case.get("nested"):
            keys.append({"type": "Property", "value": "label"})
        links.append({"type": "ModelReference", "keys": keys})
    shells = [
        {
            "id": f"urn:shell:{number}",
            "assetInformation": {
                "globalAssetId": f"urn:asset:{number}",
                "assetKind": "Instance",
            },
            "submodels": links,
        }
        for number in (1, 2)
    ]
    obj = {
        "assetAdministrationShells": shells[: case.get("shells", 1)],
        "submodels": [
            {"id": value, "kind": case.get("kind", "Instance")} for value in case["ids"]
        ],
    }
    assert (not _identity_checks(obj, set())) is case["valid"]


@pytest.mark.parametrize("case", CASES["files"], ids=lambda c: c["name"])
def test_package_part_resolution(case):
    # A long name is spelled out here so that its length is evident in the corpus.
    pad = case.get("pad")
    long = pad and "/" + pad["char"] * pad["count"] + ".pdf"
    element = {"modelType": "File", "value": long or case["value"]}
    if "contentType" in case:
        element["contentType"] = case["contentType"]
    # Only the reference and the inventory are checked. No AASX or PDF is decoded here.
    part = Part(long or case["path"], "application/pdf", b"", case.get("role", "file"))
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
