# SPDX-License-Identifier: MPL-2.0
"""A2 acceptance matrix. No partner data, network services or release approval."""

import json
from copy import deepcopy

import pytest
from app.main import app
from app.services.studio import product_checks
from app.services.studio.models import catalogue, compact, nodes
from app.services.studio.quantities import check_quantities
from app.services.studio.safety import StudioError, digest
from fastapi.testclient import TestClient

from tests.studio_pilot import (
    CASES,
    ENCODINGS,
    FIXTURES,
    agreement,
    build,
    delivery,
    exercise,
    inspect,
    post,
)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as service:
        yield service


QUANTITY_URL = "/api/studio/inspect-quantities"


def incoming(case, archive, terms):
    return {
        "original": ("order.json", case.original()),
        "file": ("delivery.zip", archive),
        "agreement": ("terms.json", terms),
    }


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_complete_order(client, case):
    order, product, _, receipt = exercise(client, case)
    # Pinned after independent reopen and receiver replay. A writer change
    # requires a reviewed comparison, even if a new round trip agrees with itself.
    pins = json.loads((FIXTURES / "phase-a/expected.json").read_bytes())
    assert pins[case.name] == {
        "order": digest(order),
        "product": digest(product),
        "files": receipt["reader"]["attachments"],
    }


@pytest.fixture(params=ENCODINGS)
def sample(request):
    return {
        case.code: case for case in CASES if case.fmt == request.param and not case.full
    }


def test_n01_different_but_independently_valid_enclosed_order(client, sample):
    case = sample["02006"]
    payload = build(case)
    # The same serial passes either rule. Only the original requires equality.
    payload["buyer"]["guides"][0]["rules"][0]["operator"] = "oneOf"
    payload["buyer"]["guides"][0]["rules"][0]["values"].append("P402-0008")
    _, archive = delivery(client, payload)
    result = inspect(client, case.original(), archive)
    assert not result["passed"] and result["requestMatch"] == "different"
    assert result["original"]["sha256"] == digest(case.original())


def refused_review(client, data):
    # Keep the posted bytes. Even equivalent JSON is a different observation.
    raw = json.dumps(data, ensure_ascii=False, indent=1).encode() + b"\n"
    result = post(
        client, "review", content=raw, headers={"content-type": "application/json"}
    )
    assert result["reviewInputSha256"] == digest(raw)
    assert not result["ready"] and not result.get("data")
    return result


def test_n02_reserved_identifier(client, sample):
    data = build(sample["02006"])
    shell = data["environment"]["assetAdministrationShells"][0]
    shell["assetInformation"]["globalAssetId"] = catalogue()["02006"]["environment"][
        "submodels"
    ][0]["id"]
    result = refused_review(client, data)
    assert any(
        i["path"] == "asset" and i["group"] == "identity" for i in result["issues"]
    )


def test_n03_referenced_file_is_missing(client, sample):
    data = build(sample["02004@2.0.4"])
    data["files"].clear()
    result = refused_review(client, data)
    assert any(
        i["group"] == "files" and "p402-quality.pdf" in i["message"]
        for i in result["issues"]
    )


def test_n04_installed_older_patch_cannot_satisfy_the_newer_order(client, sample):
    case = sample["02004@2.0.4"]
    data = build(case)
    old = deepcopy(catalogue()["02004"]["environment"]["submodels"][0])
    old.update(kind="Instance", id=data["environment"]["submodels"][0]["id"])
    for _, item in nodes(old):
        item.pop("qualifiers", None)
    data["environment"]["submodels"] = [old]
    result = refused_review(client, data)
    assert result["templates"] == ["02004"]
    assert result["requirements"][0]["guide"] == case.code
    assert result["requirements"][0]["matches"] == 0
    assert any(
        i["group"] == "buyer" and case.code in i["message"] for i in result["issues"]
    )


def test_review_input_digest_is_limited_to_refused_products(client, sample):
    payload = build(sample["02006"])
    result = post(client, "review", json=payload)
    assert result["ready"] and "reviewInputSha256" not in result
    response = client.post(
        "/api/studio/review", content=b"{", headers={"content-type": "application/json"}
    )
    assert response.status_code == 422 and "reviewInputSha256" not in response.json()


def test_n05_valid_delivery_with_different_unit_fails_buyer_comparison(client, sample):
    case = sample["02003"]
    terms = agreement(case)
    data = build(case)
    pressure = next(
        e
        for _, e in nodes(data["environment"])
        if e.get("idShort") == "NominalPressure"
    )
    pressure["supplementalSemanticIds"][0]["keys"][0]["value"] = (
        "http://qudt.org/vocab/unit/PA"
    )
    _, archive = delivery(client, data)
    assert inspect(client, case.original(), archive)["passed"]
    result = check_quantities(case.original(), archive, terms)
    assert not result["passed"]
    assert result["failures"] == [{"index": 0, "reason": "unit-mismatch"}]
    combined = client.post(QUANTITY_URL, files=incoming(case, archive, terms)).json()
    assert combined["inspection"]["passed"] is True
    assert combined["passed"] is combined["quantity"]["passed"] is False
    assert combined["quantity"]["failures"] == result["failures"]


def test_n06_required_reader_unavailable_and_recovery(client, sample, monkeypatch):
    case = sample["02003"]
    _, archive = delivery(client, build(case))
    with monkeypatch.context() as missing:
        missing.setattr(product_checks, "reader", None)
        result = inspect(client, case.original(), archive)
        assert (
            not result["passed"] and result["reader"]["reason"] == "ReaderUnavailable"
        )
        assert not check_quantities(case.original(), archive, agreement(case))["passed"]
        combined = client.post(
            QUANTITY_URL, files=incoming(case, archive, agreement(case))
        ).json()
        assert combined["passed"] is False
        assert combined["quantity"]["failures"] == [
            {"reason": "inspection-or-reader-failed"}
        ]
    assert inspect(client, case.original(), archive)["passed"]


def test_quantity_agreement_must_be_unambiguous_and_bound_to_original(client):
    case = CASES[4]
    _, archive = delivery(client, build(case))
    terms = json.loads(agreement(case))
    for value in (True, 1.0, "1", 2):
        with pytest.raises(StudioError, match="quantity agreement"):
            check_quantities(
                case.original(), archive, compact(terms | {"quantityAgreement": value})
            )
    with pytest.raises(StudioError, match="different request"):
        check_quantities(case.original() + b"\n", archive, compact(terms))
    for rows in (
        [],
        terms["quantities"] * 2,
        [terms["quantities"][0] | {"value": "NaN"}],
    ):
        with pytest.raises(StudioError, match="quantity agreement"):
            check_quantities(
                case.original(), archive, compact(terms | {"quantities": rows})
            )
    for key, expected, reason in [
        ("globalAssetId", "urn:example:other", "asset-mismatch"),
        ("submodelId", "urn:example:other", "missing"),
        ("semanticId", "urn:example:other", "missing"),
        ("value", "6.0", "value-mismatch"),
        ("unitId", "urn:example:other", "unit-mismatch"),
    ]:
        changed = deepcopy(terms)
        row = changed if key == "globalAssetId" else changed["quantities"][0]
        row[key] = expected
        result = check_quantities(case.original(), archive, compact(changed))
        assert not result["passed"] and result["failures"][0]["reason"] == reason


def test_a_second_occurrence_cannot_mask_an_ambiguous_measurement(client):
    case = CASES[4]
    data = build(case)
    areas = next(
        e
        for _, e in nodes(data["environment"])
        if e.get("idShort") == "TechnicalPropertyAreas"
    )
    areas["value"].append(deepcopy(areas["value"][0]))
    _, archive = delivery(client, data)
    result = check_quantities(case.original(), archive, agreement(case))
    assert not result["passed"] and result["failures"][0]["reason"] == "ambiguous"


@pytest.mark.parametrize(
    "case", [case for case in CASES if case.code == "02003"], ids=lambda c: c.name
)
def test_managed_quantity_inspection_matches_offline_buyer(client, case):
    original, product, archive, _ = exercise(client, case)
    terms = agreement(case)
    files = incoming(case, archive, terms)
    response = client.post(QUANTITY_URL, files=files)
    assert (
        response.status_code == 200 and response.headers["cache-control"] == "no-store"
    )
    wrapper = response.json()
    assert set(wrapper) == {
        "studioQuantityInspection",
        "passed",
        "inspection",
        "quantity",
    }
    assert wrapper["studioQuantityInspection"] == 1 and wrapper["passed"] is True
    report, quantity = wrapper["inspection"], wrapper["quantity"]
    assert report["passed"] is quantity["passed"] is True
    assert quantity["checkedAt"] == report["checkedAt"]
    assert quantity["requestSha256"] == digest(original) == report["original"]["sha256"]
    assert quantity["inputSha256"] == digest(archive) == report["input"]["sha256"]
    assert quantity["productSha256"] == digest(product) == report["sha256"]
    assert quantity["agreementSha256"] == digest(terms)
    assert quantity["expected"] == 1 and not quantity["failures"]
    assert "unitId" not in quantity and "quantities" not in quantity
    offline = check_quantities(original, archive, terms)
    assert {**quantity, "checkedAt": offline["checkedAt"]} == offline

    changed = json.loads(terms)
    changed["quantities"][0]["value"] = "6.0"
    failure = client.post(
        QUANTITY_URL, files=incoming(case, archive, compact(changed))
    ).json()
    assert failure["passed"] is False
    assert failure["inspection"]["passed"] is True
    assert failure["quantity"]["failures"] == [{"index": 0, "reason": "value-mismatch"}]


def test_quantity_transport_requires_three_separate_bounded_files(client):
    case = next(c for c in CASES if c.code == "02003")
    _, archive = delivery(client, build(case))
    rows = incoming(case, archive, agreement(case))
    assert client.post(QUANTITY_URL, json={}).status_code == 415
    for name in rows:
        without = {k: v for k, v in rows.items() if k != name}
        assert client.post(QUANTITY_URL, files=without).status_code == 422
        wrong = dict(rows)
        wrong[name] = ("wrong.aasx", rows[name][1])
        assert client.post(QUANTITY_URL, files=wrong).status_code == 422
    same = [
        ("original", rows["original"]),
        ("file", rows["file"]),
        ("file", rows["file"]),
    ]
    assert client.post(QUANTITY_URL, files=same).status_code == 422
    assert client.post("/api/studio/inspect", files=rows).status_code in (400, 422)
    for data, code in ((b"{}", 422), (b"x" * (64 * 1024 + 1), 413)):
        assert (
            client.post(QUANTITY_URL, files=incoming(case, archive, data)).status_code
            == code
        )
    swapped = incoming(case, archive, agreement(case))
    swapped["original"] = ("order.json", case.original() + b" ")
    refusal = client.post(QUANTITY_URL, files=swapped)
    assert refusal.status_code == 422 and "different request" in refusal.text
    assert "quantities" not in refusal.text
