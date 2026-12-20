# SPDX-License-Identifier: MPL-2.0
import json
from copy import deepcopy

import pytest

from app.services.studio import published
from app.services.studio.delivery import review
from app.services.studio.model_data import nodes
from qualify import receiver, image as image
from scripts import studio_readback as rb
from tests.studio_battery import CASES, build, order_bytes
from tests.test_studio_published import GUIDES, product

PROFILE = "basyx-java-explicit-order"
FORMATS = ("aasx-json", "aasx-xml")


VARIANTS = ("default", "explicit")

assert len(set(GUIDES)) == len(GUIDES) == 72
assert len(set(FORMATS)) == len(FORMATS) == 2
assert len(set(VARIANTS)) == len(VARIANTS) == 2
assert len(GUIDES) * len(FORMATS) * len(VARIANTS) == 288
assert len(CASES) == 3


def omitted(env):
    """Count SubmodelElementList nodes with no orderRelevant flag."""
    return sum(
        isinstance(n, dict)
        and n.get("modelType") == "SubmodelElementList"
        and "orderRelevant" not in n
        for _, n in nodes(deepcopy(env))
    )


def check(image, data, order):
    assert data is not None, "review produced no package"
    buyer = json.loads(order)
    receipt = rb.inspect_receipt(data, "aasx", order)
    assert isinstance(receipt, dict) and receipt.get("passed") is True
    reader = receipt.get("reader") if isinstance(receipt.get("reader"), dict) else {}
    assert reader.get("status") == "passed"
    target = buyer.get("target") or receipt.get("target") or reader.get("target")
    assert target in ("3.0", "3.1")
    product = rb.read_product(data, "aasx", target)
    files = len(product.parts)

    with receiver(image, data) as url:
        report, rebuilt = rb.read_back(
            rb.Repository(url, authorization=None, timeout=90), data, order
        )

    assert rebuilt is not None and rebuilt == data, "returned bytes differ"
    assert "reason" not in report
    assert report["passed"] is True
    assert report["rawExact"] is True
    assert report["restoredExact"] is True
    records = report["records"]
    assert records > 0
    assert report["rawExactRecords"] == records
    assert report["restoredExactRecords"] == records
    assert report["verifiedFiles"] == files
    assert report["restoredQualifierDefaults"] == 0
    assert report["alignedNamedArrays"] == 0
    assert report["movedFiles"] == 0
    assert report["referenceSha256"] == rb.digest(data)
    assert report["orderSha256"] == rb.digest(order)
    assert report["rebuiltSha256"] == report["referenceSha256"]


@pytest.mark.parametrize(("target", "fmt"), CASES)
def test_corpus_read_back_exact(image, target, fmt):
    report, data = review(build(target, fmt), set())
    assert report["ready"] and data, report["issues"][:4]
    check(image, data, order_bytes(target, fmt))


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("code", GUIDES)
def test_guide(image, code, fmt, variant):
    body = product(code, fmt)
    if variant == "explicit":
        body["writerProfile"] = PROFILE
    if published.summaries()[code].get("omittedDefinitions"):
        blocked, none = review(deepcopy(body), set())
        assert not blocked["ready"] and none is None, code
        assert any(
            i["path"] == "definitions" and i["severity"] == "error"
            for i in blocked["issues"]
        ), code
        body["buyer"]["require"] = ["reader"]
    report, data = review(body, set())
    assert report["ready"] and data, report["issues"][:4]
    want = omitted(body["environment"])
    if variant == "explicit":
        assert report.get("writerProfile") == PROFILE, code
        assert report.get("explicitOrderDefaults") == want, code
    else:
        assert "writerProfile" not in report, code
        assert "explicitOrderDefaults" not in report, code
    tgt = body["buyer"].get("target") or report.get("target")
    env = rb.read_product(data, "aasx", tgt).environment
    assert omitted(env) == (0 if variant == "explicit" else want), code
    check(image, data, json.dumps(body["buyer"]).encode())
