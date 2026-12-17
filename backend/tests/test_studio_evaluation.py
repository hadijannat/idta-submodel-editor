"""Buyer checks on typed fields, full guide identity and repeated instances."""

from copy import deepcopy

import pytest

from app.services.studio import models
from app.services.studio.delivery import review
from app.services.studio.models import field

from .studio_buyer import guide, request_v2, rule
from .test_studio import unit
from .test_studio_catalogue import product as quick_product
from .test_studio_published import _item, _plant_example, product
from .studio_checks import _member


def assess(data, *guides, ready=True, **changes):
    buyer = request_v2(*guides, **changes)
    before = deepcopy(data)
    report, output = review({**data, "buyer": buyer}, set())
    assert data == before
    assert report["buyer"] == buyer
    assert report["ready"] is ready, report["issues"][:4]
    assert bool(output) is ready
    assert ("data" in report) is ready
    return report


def result(report, index=0):
    return report["requirements"][0]["rules"][index]


def test_unknown_version_or_wrong_template_id_cannot_be_substituted():
    data = unit()
    report = assess(data, guide("02006@3.0.3"), ready=False)
    assert report["requirements"] == [
        {"guide": "02006@3.0.3", "matches": 0, "rules": []}
    ]
    assert any(i["path"] == "02006@3.0.3" for i in report["issues"])
    sm = data["environment"]["submodels"][0]
    sm.setdefault("administration", {})["templateId"] = "urn:example:another-template"
    report = assess(data, guide("02006"), ready=False)
    assert report["requirements"][0]["matches"] == 0


def test_all_matching_submodels_must_independently_satisfy_each_rule():
    data = unit()
    first = data["environment"]
    second = unit("02")["environment"]
    first["submodels"].extend(second["submodels"])
    first["assetAdministrationShells"][0]["submodels"].extend(
        second["assetAdministrationShells"][0]["submodels"]
    )
    field(first["submodels"][0], "SerialNumber")["value"] = "00001"
    requirement = guide("02006", rule("SerialNumber", "equals", "00001", scope="any"))
    report = assess(data, requirement, ready=False)
    assert report["requirements"][0]["matches"] == 2
    hit = result(report)
    assert hit["checked"] == 2 and hit["satisfied"] == 1 and not hit["passed"]
    assert hit["path"].startswith("submodels[1].submodelElements[")
    field(first["submodels"][1], "SerialNumber")["value"] = "00001"
    assert result(assess(data, requirement))["passed"]


def test_only_the_selected_field_can_satisfy_an_exact_condition():
    data = unit()
    sm = data["environment"]["submodels"][0]
    field(sm, "SerialNumber")["value"] = "001"
    field(sm, "OrderCodeOfProduct")["value"] = "01"
    exact = guide("02006", rule("SerialNumber", "equals", "01"))
    assert not result(assess(data, exact, ready=False))["passed"]
    field(sm, "SerialNumber")["value"] = "01"
    assert result(assess(data, exact))["passed"]
    node = field(sm, "SerialNumber")
    node["semanticId"] = field(sm, "OrderCodeOfProduct")["semanticId"]
    report = assess(data, exact, ready=False)
    assert not result(report)["passed"]
    assert {"template", "buyer"} <= {i["group"] for i in report["issues"]}


def test_missing_group_unnamed_rows_and_missing_child_are_not_vacuous():
    data = unit()
    sm = data["environment"]["submodels"][0]
    group = deepcopy(
        field(models.catalogue()["02006"]["environment"]["submodels"][0], "Markings")
    )
    probe = rule("Markings[].MarkingFile", "mediaTypes", "image/png")
    requirement = guide("02006", probe)
    missing = result(assess(data, requirement, ready=False))
    assert missing["missing"] == 1 and missing["path"] == "submodels[0].Markings"
    sm["submodelElements"].append(group)
    row = group["value"][0]
    row.pop("idShort", None)
    for _, node in models.nodes(group):
        node.pop("qualifiers", None)
    _member(row, "TypeOfConformityRegulation")["value"] = "CE"
    file = _member(row, "MarkingFile")
    file.update(value="https://example.org/a.png", contentType="image/png")
    copy = deepcopy(row)
    group["value"].append(copy)
    second = _member(copy, "MarkingFile")
    second.update(value="https://example.org/b.pdf", contentType="application/pdf")
    report = assess(data, requirement, ready=False)
    assert result(report)["checked"] == 2 and result(report)["satisfied"] == 1
    assert ".value[1].value[" in result(report)["path"]
    probe["scope"] = "any"
    assert result(assess(data, requirement))["passed"]
    probe["scope"] = "every"
    copy["value"].remove(second)
    missing = result(assess(data, requirement, ready=False))
    assert missing["missing"] == 1 and missing["path"].endswith(".value[1].MarkingFile")
    group.pop("value")
    assert result(assess(data, requirement, ready=False))["missing"] == 1


def test_languages_https_advice_and_legacy_terms_remain_independent():
    data = unit()
    sm = data["environment"]["submodels"][0]
    text = field(sm, "ManufacturerName")["value"]
    link = field(sm, "UniqueProductIdentifier")
    link["value"] = "http://example.org/product/42"
    terms = guide(
        "02006",
        rule("ManufacturerName", "languages", "en", "de-DE"),
        rule("UniqueProductIdentifier", "https", severity="recommended"),
    )
    text.append({"language": "de-de", "text": " \ufeff "})
    assert not result(assess(data, terms, ready=False))["passed"]
    text[-1]["text"] = "Werk"
    report = assess(data, terms)
    assert result(report)["passed"] and not result(report, 1)["passed"]
    assert any(
        item["group"] == "buyer" and item["severity"] == "warning"
        for item in report["issues"]
    )
    assert not assess(data, terms, ready=False, require=["serial"])["ready"]
    link["value"] = "https://example.org/product/42"
    assert result(assess(data, terms), 1)["passed"]


@pytest.mark.parametrize(
    ("code", "path", "expected"),
    [
        ("02075@1.0.2", "AutomationMLAttributeAndInterfaceList[onOff].onOff", "false"),
        ("02031-2@1.0", "Run__00__.RunResult", "Synthetic test"),
        ("02010@1.0.3", "ServiceRequestNotification.Priority", "Low"),
    ],
)
def test_named_variants_and_numbered_rows(code, path, expected):
    data = product(code)
    requirement = guide(code, rule(path, "oneOf", expected))
    assert result(assess(data, requirement))["passed"]
    if code.startswith("02075"):
        _item(data["environment"], "AutomationMLAttributeAndInterfaceList")[
            "value"
        ].reverse()
        # A match by key still succeeds, but stale index references block delivery.
        report = assess(data, requirement, ready=False)
        assert result(report)["passed"]
        assert any(
            "actual property at list index" in i["message"] for i in report["issues"]
        )
        _plant_example(data["environment"]["submodels"][0])
        assert result(assess(data, requirement))["passed"]


def test_repeated_values_never_pass_from_a_different_row_or_instance():
    data = product("02067@1.0.2")
    names = rule(
        "specificationExtensionVariables[].variableName",
        "equals",
        "X_BREAK",
        scope="any",
    )
    calendar = rule("calendar", "mediaTypes", "text/calendar")
    terms = guide("02067@1.0.2", names, calendar)
    report = assess(data, terms)
    assert result(report)["checked"] == 3 and result(report)["satisfied"] == 1
    assert result(report, 1)["passed"]
    names["values"] = ["missing"]
    assert not result(assess(data, terms, ready=False))["passed"]


@pytest.mark.parametrize(
    ("value", "low", "high", "passes"),
    [
        ("0", "0", "0", True),
        ("9007199254740992", "9007199254740993", "9007199254740994", False),
        ("9007199254740993", "9007199254740993", "9007199254740994", True),
        ("18446744073709551615", "0", "18446744073709551615", True),
    ],
)
def test_unsigned_limits_use_exact_inclusive_values(value, low, high, passes):
    code = "02011@1.1.4"
    data = product(code)
    _item(data["environment"], "BulkCount")["value"] = value
    terms = guide(code, rule("EntryNode.Node.BulkCount", "between", low, high))
    report = assess(data, terms, ready=passes)
    assert result(report)["passed"] is passes


@pytest.mark.parametrize(
    ("code", "name"),
    [("02066", "ActualPersonnelWorkTime"), ("02034", "MaterialSystemProperties")],
)
def test_presence_on_a_group_needs_a_matching_value(code, name):
    data = quick_product(code)
    requirement = guide(code, rule(name))
    assert result(assess(data, requirement))["passed"]
    group = field(data["environment"]["submodels"][0], name)
    for el in group["value"]:
        if code == "02034" or el["idShort"] == "currentValue":
            el.pop("value", None)
    group["value"].append(
        {
            "modelType": "Property",
            "idShort": "Vendor",
            "valueType": "xs:string",
            "value": "0",
        }
    )
    report = assess(data, requirement, ready=False)
    assert not result(report)["passed"]
    assert any(i["group"] == "buyer" for i in report["issues"])
