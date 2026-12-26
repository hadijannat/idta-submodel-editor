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


def test_n02_reserved_identifier(client, sample):
    data = build(sample["02006"])
    shell = data["environment"]["assetAdministrationShells"][0]
    shell["assetInformation"]["globalAssetId"] = catalogue()["02006"]["environment"][
        "submodels"
    ][0]["id"]
    result = post(client, "review", json=data)
    assert not result["ready"] and not result.get("data")
    assert any(
        i["path"] == "asset" and i["group"] == "identity" for i in result["issues"]
    )


def test_n03_referenced_file_is_missing(client, sample):
    data = build(sample["02004@2.0.4"])
    data["files"].clear()
    result = post(client, "review", json=data)
    assert not result["ready"] and not result.get("data")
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
    result = post(client, "review", json=data)
    assert not result["ready"] and not result.get("data")
    assert result["templates"] == ["02004"]
    assert result["requirements"][0]["guide"] == case.code
    assert result["requirements"][0]["matches"] == 0
    assert any(
        i["group"] == "buyer" and case.code in i["message"] for i in result["issues"]
    )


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
