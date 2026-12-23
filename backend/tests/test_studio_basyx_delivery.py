# SPDX-License-Identifier: MPL-2.0
import io
import json
import zipfile
from copy import deepcopy

import pytest
from app.services.studio import delivery
from app.services.studio.delivery import inspect
from app.services.studio.model_data import nodes

from tests.studio_battery import (
    CASES,
    TestClient,
    app,
    build,
    exercise,
    order_bytes,
    post,
)
from tests.test_studio_published import DPP, product

PROFILE = "basyx-java-explicit-order"


def omitted(environment):
    return [
        node
        for _, node in nodes(environment)
        if node.get("modelType") == "SubmodelElementList"
        and "orderRelevant" not in node
    ]


def payload_for(target, fmt, profile):
    payload = build(target, fmt)
    return payload | {"writerProfile": profile} if profile else payload


@pytest.mark.parametrize(("target", "fmt"), CASES)
def test_basyx_profile_writes_explicit_order_defaults(target, fmt):
    base = build(target, fmt)
    expected = deepcopy(base["environment"])
    missing = omitted(expected)
    assert len(missing) == 15
    for node in missing:
        node["orderRelevant"] = True

    with TestClient(app) as client:
        _, plain, _, plain_report, _ = exercise(client, target, fmt)
        original, package, archive, report, _ = exercise(
            client,
            target,
            fmt,
            payload=payload_for(target, fmt, PROFILE),
            expected_environment=expected,
        )

    baseline = inspect(plain, "aasx", target)["environment"]
    assert len(omitted(baseline)) == 15
    assert baseline == base["environment"]
    assert (
        "explicitOrderDefaults" not in plain_report
        and "writerProfile" not in plain_report
    )

    output = inspect(package, "aasx", target)["environment"]
    assert not omitted(output)
    assert output == expected

    assert report["writerProfile"] == PROFILE
    count = report["explicitOrderDefaults"]
    assert type(count) is int
    assert count == 15

    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        names = set(zf.namelist())
        assert {"Review.txt", "buyer.request.json", "checks.json"} <= names
        review = zf.read("Review.txt").decode("utf-8")
        buyer_request = json.loads(zf.read("buyer.request.json"))
        checks = json.loads(zf.read("checks.json"))["report"]

    assert "BaSyx Java" in review
    assert "15" in review
    assert buyer_request == json.loads(original)
    assert checks["writerProfile"] == PROFILE
    assert type(checks["explicitOrderDefaults"]) is int
    assert checks["explicitOrderDefaults"] == 15


@pytest.mark.parametrize(("approved", "delivered"), [(PROFILE, None), (None, PROFILE)])
def test_delivery_rejects_profile_switched_after_approval(approved, delivered):
    target, fmt = CASES[0]
    with TestClient(app) as client:
        issue(client, target, fmt)
        report = post(client, "review", payload_for(target, fmt, approved))
        assert report["ready"] and report["roundtrip"], report["issues"][:4]
        assert (report.get("explicitOrderDefaults") or 0) == (15 if approved else 0)
        response = client.post(
            "/api/studio/review?kind=delivery",
            json=payload_for(target, fmt, delivered)
            | {
                "expectedSha256": report["sha256"],
                "expectedBuyerSha256": report["buyerSha256"],
            },
        )
    rejected(response, "The reviewed file has changed. Close and reopen the review.")


def issue(client, target, fmt):
    buyer = json.loads(order_bytes(target, fmt))
    assert post(client, "requirements/issue", buyer) == buyer


def rejected(response, text=""):
    assert response.status_code == 422, response.text[:240]
    assert response.json()["code"] == "VALIDATION_FAILED"
    detail = response.json()["message"]
    assert isinstance(detail, str) and detail and text in detail, detail


def test_review_rejects_unknown_writer_profile():
    target, fmt = CASES[0]
    with TestClient(app) as client:
        issue(client, target, fmt)
        response = client.post(
            "/api/studio/review", json=payload_for(target, fmt, "basyx-unknown")
        )
    rejected(response, "Unknown writer profile")


def test_batch_forbids_top_level_profile_but_allows_row_opt_in():
    target, fmt = CASES[0]
    with TestClient(app) as client:
        issue(client, target, fmt)
        top = {"rows": [payload_for(target, fmt, None)], "writerProfile": PROFILE}
        rejected(
            client.post("/api/studio/review?kind=batch", json=top),
            "Set writerProfile on each row",
        )

        rows = {"rows": [payload_for(target, fmt, PROFILE)]}
        result = post(client, "review?kind=batch", rows)
    row = result["products"][0]["report"]
    assert row["writerProfile"] == PROFILE
    assert type(row["explicitOrderDefaults"]) is int
    assert row["explicitOrderDefaults"] == 15


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("conflict", ["omitted", True])
def test_profile_never_masks_explicit_false_order_relevant_on_source(fmt, conflict):
    def row_of(payload):
        return next(
            r
            for _, r in nodes(payload["environment"])
            if r.get("idShort") == "contentSpecificationIds"
        )

    payload = product(DPP, fmt)
    payload["writerProfile"] = PROFILE
    assert row_of(payload)["orderRelevant"] is False
    report, raw_bytes = delivery.review(payload, set())
    assert report["ready"]
    assert raw_bytes
    opened = delivery.inspect(raw_bytes, "aasx", "3.1")
    assert row_of(opened)["orderRelevant"] is False

    payload = product(DPP, fmt)
    payload["writerProfile"] = PROFILE
    row = row_of(payload)
    if conflict == "omitted":
        row.pop("orderRelevant")
    else:
        row["orderRelevant"] = conflict
    result, data = delivery.review(payload, set())
    assert not result["ready"]
    assert data is None
    assert any("orderRelevant" in i["message"] for i in result["issues"])
    if conflict == "omitted":
        assert "orderRelevant" not in row
    else:
        assert row["orderRelevant"] is True
