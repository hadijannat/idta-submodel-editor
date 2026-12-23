"""Cross-language boundaries for buyer authoring and the HTTP transfer contract."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.services.studio.buyer_schema import MAX_REQUEST, BuyerV1, BuyerV2
from app.services.studio.models import compact
from app.services.studio.requirement_fields import field_catalogue, installed
from app.services.studio.requirements import validate_requirements

from .studio_buyer import guide, request_v2, rule

CASES = json.loads(
    (
        Path(__file__).resolve().parents[2] / "frontend/tests/contracts/buyer.json"
    ).read_text(encoding="utf-8")
)
COUNTS = CASES["counts"]


@pytest.mark.parametrize("case", CASES["languageTags"])
def test_language_tags_in_both_requests_and_language_operands(case):
    tag, valid = case["tag"], case["valid"]
    base = request_v2(guide(), languages=[tag])
    fields = request_v2(guide("02006", rule("ManufacturerName", "languages", tag)))
    legacy = {key: value for key, value in base.items() if key != "guides"}
    legacy["schemaVersion"] = 1
    if valid or "legacy" in case:
        assert BuyerV1.model_validate(legacy).languages == [case.get("legacy", tag)]
    else:
        with pytest.raises(ValidationError):
            BuyerV1.model_validate(legacy)
    for payload in (base, fields):
        if valid:
            BuyerV2.model_validate(payload)
        else:
            with pytest.raises(ValidationError):
                BuyerV2.model_validate(payload)


def test_package_language_count():
    limit, beyond = COUNTS["languages"]
    tags = [f"a{chr(97 + i)}" for i in range(beyond)]
    BuyerV2.model_validate(request_v2(guide(), languages=tags[:limit]))
    with pytest.raises(ValidationError):
        BuyerV2.model_validate(request_v2(guide(), languages=tags))


def test_all_pinned_guides_fit_the_file_contract():
    groups = [guide(code) for code in installed()]
    assert len(groups) == COUNTS["guides"][0]
    assert validate_requirements(request_v2(*groups)).model_dump()["guides"] == groups
    assert len(groups) + 1 == COUNTS["guides"][1]
    with pytest.raises(ValidationError, match="at most 77"):
        BuyerV2.model_validate(request_v2(*groups, guide(guide="future")))


def test_combined_rule_limit_and_exact_utf8_size_on_real_fields():
    client = TestClient(app)
    url = "/api/studio/requirements/validate"
    code = "02012@1.0.2"
    fields = field_catalogue(code, installed()[code]).fields
    names = [f.field for f in fields if "present" in f.operators]
    limit, beyond = COUNTS["rules"]
    rules = [rule(key, severity="recommended") for key in names[:limit]]
    # Keep both individual groups within the limit. Only the total overflows.
    buyer = request_v2(guide(code, *rules[:-1]), guide("02006", rule()))
    assert len(rules) == limit
    assert client.post(url, json=buyer).json() == buyer
    buyer["guides"][0]["rules"].append(rules[-1])
    assert sum(len(g["rules"]) for g in buyer["guides"]) == beyond
    failed = client.post(url, json=buyer)
    assert failed.status_code == 422 and "at most 256" in failed.text
    buyer["guides"][0]["rules"].pop()

    # Each note remains valid. One extra ASCII byte crosses the raw limit.
    maximum, oversized = COUNTS["bytes"]
    remaining = maximum - len(compact(buyer))
    for item in rules[:-1]:
        count = min(remaining, 275)
        item["note"] = "水" * (count // 3) + "a" * (count % 3)
        remaining -= count
        if not remaining:
            break
    body = compact(buyer)
    assert len(body) == maximum
    headers = {"Content-Type": "application/json"}
    accepted = client.post(url, content=body, headers=headers)
    assert accepted.status_code == 200 and accepted.json() == buyer
    item["note"] += "a"
    assert len(compact(buyer)) == oversized
    assert client.post(url, content=compact(buyer), headers=headers).status_code == 413


@pytest.mark.parametrize("case", CASES["operators"])
def test_operand_counts(case):
    operator, minimum, maximum = case["operator"], case["min"], case["max"]
    tags = [f"a{chr(97 + i)}" for i in range(13)]
    values = tags if operator == "languages" else [str(i) for i in range(maximum + 1)]
    for count in {minimum, maximum, maximum + 1, max(minimum - 1, 0)}:
        payload = request_v2(guide("02006", rule("Field", operator, *values[:count])))
        if minimum <= count <= maximum:
            BuyerV2.model_validate(payload)
        else:
            with pytest.raises(ValidationError):
                BuyerV2.model_validate(payload)


def test_upload_counts_whitespace_and_requires_explicit_version_negotiation():
    client = TestClient(app)
    limit, beyond = COUNTS["bytes"]
    buyer = request_v2(guide(), name="Pump 水")
    body = compact(buyer).ljust(limit)
    url = "/api/studio/open?purpose=request"
    files = {"file": ("request.json", body, "application/json")}
    assert client.post(url, files=files).status_code == 422
    accepted = client.post(url + "&buyerSchema=2", files=files)
    assert accepted.status_code == 200 and accepted.json() == buyer
    files["file"] = ("request.json", body.ljust(beyond), "application/json")
    assert client.post(url + "&buyerSchema=2", files=files).status_code == 413


VALIDATE = "/api/studio/requirements/validate"
ISSUE = "/api/studio/requirements/issue"


@pytest.mark.parametrize("reader", [False, True])
@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml", "json", "xml"])
@pytest.mark.parametrize("target", ["3.1", "3.0"])
def test_issue_rejects_only_30_aasx_xml_with_reader(target, fmt, reader):
    client = TestClient(app)
    buyer = request_v2(
        guide(), target=target, format=fmt, require=["reader"] if reader else []
    )
    checked = client.post(VALIDATE, json=buyer)
    issued = client.post(ISSUE, json=buyer)
    unpackaged = reader and fmt in ("json", "xml")  # existing schema rule
    blocked = reader and (target, fmt) == ("3.0", "aasx-xml")
    assert checked.status_code == (422 if unpackaged else 200)
    assert issued.status_code == (422 if unpackaged or blocked else 200)
    if blocked:
        assert checked.json() == buyer
        assert "cannot be issued" in issued.text
    elif unpackaged:
        assert "require AASX" in issued.text
    else:
        assert issued.json() == checked.json() == buyer
        assert issued.headers["cache-control"] == "no-store"


def test_issue_shares_mime_and_size_checks():
    client = TestClient(app)
    buyer = request_v2(guide())
    plain = client.post(ISSUE, content=json.dumps(buyer), headers={"Content-Type": "text/plain"})
    assert plain.status_code == 415
    big = client.post(
        ISSUE, content="x" * (MAX_REQUEST + 1), headers={"Content-Type": "application/json"}
    )
    assert big.status_code == 413
