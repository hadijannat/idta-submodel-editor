"""AASd-115 applies when the submitted direct list member omits semanticId."""

from copy import deepcopy

import pytest

from app.services.studio import published
from app.services.studio.models import nodes

from .studio_buyer import guide, rule
from .test_studio_evaluation import assess, result
from .test_studio_published import product

CODE = "02032@1.0.1"
NAME = "YieldOrProofStrengthIndividualValues"
PATH = f"MechanicalTests.TensileTest__00__.{NAME}"


def steel():
    payload = product(CODE)
    row = next(r for _, r in nodes(payload["environment"]) if r.get("idShort") == NAME)
    (item,) = row["value"]
    assert item.pop("semanticId") == row["semanticIdListElement"]
    return payload, row


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_steel_member_inherits_id_for_guide_presence_and_numeric_checks(fmt):
    payload, row = steel()
    first = row["value"][0]
    first["value"] = "0.0"
    row["value"].append(
        {**first, "value": "4.0", "semanticId": deepcopy(row["semanticIdListElement"])}
    )
    terms = guide(CODE, rule(PATH), rule(PATH + "[]", "between", "0", "4"))
    report = assess(payload, terms, format=fmt)
    assert result(report)["passed"]
    assert result(report, 1)["checked"] == result(report, 1)["satisfied"] == 2
    assert "semanticId" not in first


def test_only_inherited_member_counts_as_present_without_changing_the_input():
    payload, row = steel()
    report = assess(payload, guide(CODE, rule(PATH)))
    assert result(report)["satisfied"] == 1
    assert "semanticId" not in row["value"][0]


def test_buyer_limit_still_applies_to_the_member_without_an_explicit_id():
    payload, row = steel()
    row["value"][0]["value"] = "12.0"
    report = assess(
        payload, guide(CODE, rule(PATH + "[]", "between", "0", "4")), ready=False
    )
    assert not result(report)["passed"]
    assert result(report)["checked"] == 1 and result(report)["satisfied"] == 0
    assert not any(i["group"] == "template" for i in report["issues"])


def test_float_spelling_must_still_survive_the_buyer_readback():
    payload, row = steel()
    member = row["value"][0]
    member["semanticId"] = deepcopy(row["semanticIdListElement"])
    member["value"] = "0"
    report = assess(payload, guide(CODE, rule(PATH)), ready=False)
    assert any(
        item["group"] == "buyer" and "floating-point" in item["message"]
        for item in report["issues"]
    )
    assert member["value"] == "0"


def test_wrong_explicit_target_is_not_replaced_by_the_list_target():
    payload, row = steel()
    row["value"][0]["semanticId"] = deepcopy(row["semanticIdListElement"])
    row["value"][0]["semanticId"]["keys"][0]["value"] = "urn:example:different"
    assess(payload, guide(CODE, rule(PATH)), ready=False)


def test_absent_list_target_is_not_supplied_from_the_guide():
    payload, row = steel()
    del row["semanticIdListElement"]
    assess(payload, guide(CODE, rule(PATH)), ready=False)


@pytest.mark.parametrize(
    "problem",
    [
        "collection",
        "ancestor",
        "no-id",
        "type",
        "target",
        "value-type",
        "list-value-type",
        "null",
    ],
)
def test_invalid_or_nonlocal_sources_never_satisfy_the_field_binding(problem):
    _, row = steel()
    entry = row["value"][0]
    expected = {
        "modelType": "Property",
        "valueType": "xs:float",
        "semanticId": deepcopy(row["semanticIdListElement"]),
    }
    if problem == "collection":
        row["modelType"] = "SubmodelElementCollection"
    elif problem == "ancestor":
        row["semanticId"] = row.pop("semanticIdListElement")
    elif problem == "no-id":
        del row["semanticIdListElement"]
    elif problem == "type":
        row["typeValueListElement"] = "Range"
    elif problem == "target":
        row["semanticIdListElement"]["keys"][0]["value"] = "urn:example:other"
    elif problem == "list-value-type":
        row["valueTypeListElement"] = "xs:string"
    elif problem == "value-type":
        entry["valueType"] = "xs:string"
    else:
        entry["semanticId"] = None
    original = deepcopy(row)
    assert not published.matches_spec(expected, entry, parent=row)
    assert row == original
