"""One strict buyer contract for direct review, batch, backup and receipt."""

import base64
import hashlib
import io
import json
from copy import deepcopy
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio.models import compact, field
from app.services.studio.package import archive

from .studio_buyer import guide, request_v2, rule
from .test_studio import OPEN, REVIEW, submit, unit, upload


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def supplier(suffix="01"):
    data = unit(suffix)
    field(data["environment"]["submodels"][0], "SerialNumber")["value"] = "AX-008"
    data["buyer"] = request_v2(guide("02006", rule("SerialNumber", "equals", "AX-008")))
    return data


def open_v2(client, purpose, content):
    name = "handoff.zip" if purpose == "delivery" else "request.json"
    return client.post(
        OPEN,
        params={"purpose": purpose, "buyerSchema": 2},
        files={"file": (name, content)},
    )


def transfer(client, data):
    report = submit(client, data)
    verified = {
        **data,
        "expectedSha256": report["sha256"],
        "expectedBuyerSha256": report["buyerSha256"],
    }
    issued = client.post(REVIEW + "?kind=delivery", json=verified)
    assert issued.status_code == 200, issued.text[:200]
    return verified, base64.b64decode(issued.json()["data"])


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml", "json", "xml"])
def test_verify_the_same_profile_on_each_transfer_surface(client, fmt):
    data = supplier()
    data["buyer"].update(
        format=fmt, require=["reader"] if fmt.startswith("aasx") else []
    )
    backup = dict(
        data, studioDraft=1, citations=[], history=[], target="3.1", format=fmt
    )
    profile = data["buyer"]
    args, zip_bytes = transfer(client, data)
    with ZipFile(io.BytesIO(zip_bytes)) as z:
        request = z.read("buyer.request.json")
        digest = hashlib.sha256(request).hexdigest()
        assert digest == args["expectedBuyerSha256"]
        assert json.loads(request) == profile
        report = json.loads(z.read("checks.json"))["report"]
        assert report["buyerSha256"] == digest
        assert report["requirements"][0]["rules"][0]["passed"]
        assert b"1 of 1 field rules met" in z.read("Review.txt")
    for purpose, value in [
        ("request", request),
        ("draft", compact(backup)),
        ("delivery", zip_bytes),
    ]:
        path = "product.zip" if purpose == "delivery" else "profile.json"
        legacy = upload(client, path, value, purpose)
        assert legacy.status_code == 422 and "v2-compatible" in legacy.text
        modern = open_v2(client, purpose, value)
        assert (
            modern.status_code == 200 and modern.headers["cache-control"] == "no-store"
        )
        body = modern.json()
        received = body if purpose == "request" else body.get("delivery", body)["buyer"]
        assert received == profile


def test_a_second_valid_request_for_the_same_bytes_requires_a_fresh_review(client):
    args, _ = transfer(client, supplier())
    changed = deepcopy(args)
    changed["buyer"]["version"] = "2.0"
    fresh = submit(client, changed)
    assert fresh["ready"] and fresh["sha256"] == args["expectedSha256"]
    assert fresh["buyerSha256"] != args["expectedBuyerSha256"]
    for payload in (
        changed,
        {**changed, "expectedBuyerSha256": None},
        {**changed, "buyer": None},
    ):
        assert client.post(REVIEW + "?kind=delivery", json=payload).status_code == 422
    changed.update(expectedBuyerSha256=fresh["buyerSha256"])
    assert client.post(REVIEW + "?kind=delivery", json=changed).status_code == 200


def test_no_stale_approval_or_weakened_rule_on_reimport(client):
    _, bundle = transfer(client, supplier())
    with ZipFile(io.BytesIO(bundle)) as z:
        files = {key: z.read(key) for key in z.namelist()}
    receipt = json.loads(files["checks.json"])
    stripped = deepcopy(receipt)
    stripped["report"]["buyer"] = None
    omitted = {k: v for k, v in files.items() if k != "buyer.request.json"}
    broken = [
        {**omitted, "checks.json": compact(stripped)},
        {**files, "buyer.request.json": files["buyer.request.json"] + b"\n"},
        {**files, "buyer.request.json": b'{"schemaVersion":1}'},
        {
            **files,
            "buyer.request.json": files["buyer.request.json"].replace(
                b'"schemaVersion":2', b'"schemaVersion":2.0'
            ),
        },
    ]
    changed = deepcopy(receipt)
    profile = changed["report"]["buyer"]
    profile["guides"][0]["rules"][0]["severity"] = "recommended"
    broken.append(
        {
            **files,
            "checks.json": compact(changed),
            "buyer.request.json": compact(profile),
        }
    )
    for parts in broken:
        assert open_v2(client, "delivery", archive(parts)).status_code == 422
    receipt["report"]["requirements"] = [{"passed": True, "senderOnly": "claimed"}]
    reopened = open_v2(
        client, "delivery", archive({**files, "checks.json": compact(receipt)})
    )
    assert reopened.status_code == 200
    assert "senderOnly" not in reopened.text
    result = reopened.json()
    local = submit(
        client,
        dict(
            environment=result["environment"],
            files=result["files"],
            buyer=result["delivery"]["buyer"],
        ),
    )
    assert local["requirements"][0]["rules"][0]["passed"]


def test_batch_blocks_only_unmet_products_and_incorrect_guide_pins(client):
    rows = [supplier(str(i)) for i in range(3)]
    rows[1]["buyer"]["guides"][0]["rules"][0]["values"] = ["AX-007"]
    rows[2]["buyer"]["guides"][0]["releaseHash"] = "f" * 64
    report = client.post(REVIEW + "?kind=batch", json={"rows": rows}).json()
    assert report["count"] == 1
    assert [r["report"]["ready"] for r in report["products"]] == [True, False, False]
    with ZipFile(io.BytesIO(base64.b64decode(report["data"]))) as z:
        assert set(z.namelist()) == {"manifest.json", report["products"][0]["file"]}
    assert "buyerSha256" in report["products"][1]["report"]
    assert report["products"][1]["report"]["issues"][0]["group"] == "buyer"
    assert report["products"][2]["report"]["issues"][0]["group"] == "input"
    bad = dict(
        rows[2],
        studioDraft=1,
        citations=[],
        history=[],
        target="3.1",
        format="aasx-json",
    )
    assert open_v2(client, "draft", compact(bad)).status_code == 422
    assert open_v2(client, "request", compact(rows[2]["buyer"])).status_code == 422
    assert client.post(REVIEW, json=rows[2]).status_code == 422


def test_batch_only_reuses_identical_rules_within_one_submission(client, monkeypatch):
    from app.services.studio import buyer

    calls = []
    validate = buyer.validate_requirements

    def counted(profile):
        calls.append(profile["version"])
        return validate(profile)

    monkeypatch.setattr(buyer, "validate_requirements", counted)
    rows = [supplier(str(i)) for i in range(5)]
    field(rows[1]["environment"]["submodels"][0], "SerialNumber")["value"] = "other"
    rows[2]["buyer"]["guides"][0]["rules"][0]["severity"] = "recommended"
    rows[3]["buyer"]["guides"][0]["releaseHash"] = "0" * 64
    rows[4]["buyer"]["schemaVersion"] = 2.0

    for run in (1, 2):
        payload = client.post(REVIEW + "?kind=batch", json={"rows": rows}).json()
        reports = [r["report"] for r in payload["products"]]
        assert [r["ready"] for r in reports] == [True, False, True, False, False]
        assert len(calls) == 3 * run
        assert reports[0]["buyerSha256"] == reports[1]["buyerSha256"]
        assert reports[2]["buyerSha256"] != reports[0]["buyerSha256"]


def test_unavailable_buyer_guide_is_retried_only_in_a_new_batch(client, monkeypatch):
    from app.services.studio import published, releases

    calls = []

    def damaged(code):
        calls.append(code)
        raise releases.PlanUnavailable(code, "Guide is unavailable.")

    rows = [supplier(str(i)) for i in range(3)]
    for row in rows[:2]:
        row["buyer"]["guides"].append(guide("02010@1.0.3"))
    with monkeypatch.context() as changes:
        changes.setattr(published, "plan_bytes", damaged)
        result = client.post(REVIEW + "?kind=batch", json={"rows": rows}).json()
        assert calls == ["02010@1.0.3"]
        assert result["count"] == 1
        for outcome in result["products"][:2]:
            assert outcome["report"]["issues"][0]["message"] == "Guide is unavailable."
    fresh = client.post(REVIEW + "?kind=batch", json={"rows": rows}).json()
    assert fresh["products"][0]["report"]["requirements"][1]["matches"] == 0


def test_old_request_stays_readable_but_its_required_reader_still_blocks_delivery(client):
    payload = supplier()
    payload["buyer"].update(target="3.0", format="aasx-xml")
    profile = payload["buyer"]
    opened = open_v2(client, "request", compact(profile))
    assert opened.status_code == 200 and opened.json() == profile
    assert client.post("/api/studio/requirements/issue", json=profile).status_code == 422
    sub = payload["environment"]["submodels"][0]
    sub["submodelElements"].remove(field(sub, "CompanyLogo"))
    report = submit(client, payload)
    assert not report["ready"] and "data" not in report
    assert any(
        issue["group"] == "buyer"
        and issue["severity"] == "error"
        and "BaSyx" in issue["message"]
        for issue in report["issues"]
    )
    assert report["reader"]["status"] == "unreadable"
    payload["buyer"]["format"] = "aasx-json"
    assert submit(client, payload)["ready"]
