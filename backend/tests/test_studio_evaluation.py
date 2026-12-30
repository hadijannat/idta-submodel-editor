"""Buyer checks on typed fields, full guide identity and repeated instances."""

from copy import deepcopy

import pytest

from app.services.studio import models
from app.services.studio.delivery import review
from app.services.studio.models import field

from .studio_buyer import guide, request_v2, rule
from .studio_checks import _member
from .test_studio import unit
from .test_studio_catalogue import product as quick_product
from .test_studio_published import _item, _plant_example, product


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


@pytest.mark.parametrize("suffix", ["01", "09", "10", "99", "100"])
def test_classic_repeat_checks_every_result_and_keeps_source_order(suffix):
    code = "02031-2@1.0"
    data = product(code)
    rows = data["environment"]["submodels"][0]["submodelElements"]
    first = next(row for row in rows if row["idShort"] == "Run01")
    first["idShort"] = "Run__00__"
    second = deepcopy(first)
    second["idShort"] = f"Run__{suffix}__"
    next(v for v in second["value"] if v["idShort"] == "RunResult")["value"] = (
        "Different"
    )
    rows.insert(0, second)
    path = "Run__00__.RunResult"
    terms = guide(code, rule(path, "equals", "Synthetic test"))
    checked = result(assess(data, terms, ready=False))
    assert checked["checked"] == 2 and checked["satisfied"] == 1
    assert not checked["passed"] and ".submodelElements[0]." in checked["path"]
    terms["rules"][0]["scope"] = "any"
    checked = result(assess(data, terms))
    assert checked["passed"] and checked["checked"] == 2 and checked["satisfied"] == 1


@pytest.mark.parametrize("nested", [False, True])
def test_classic_repeat_checks_each_container(nested):
    data = product("02020@1.0.3")
    rows = data["environment"]["submodels"][0]["submodelElements"]
    group = rows[0]
    if nested:
        rows = group["value"]
    second = deepcopy(rows[0])
    second["idShort"] += "__01__"
    rows.append(second)
    assert not models.template_checks(data["environment"])
    reference = second.pop("semanticId")
    bad = models.template_checks(data["environment"])
    assert any(
        "type and semantic reference" in issue["message"] and "[1]" in issue["path"]
        for issue in bad
    )
    second["semanticId"] = reference
    second.pop("value")
    found = models.template_checks(data["environment"])
    target = "Capability" if nested else "CapabilityContainer"
    assert any(
        "Add " + target + " " in issue["message"] and "[1]" in issue["path"]
        for issue in found
    )


def test_classic_repeat_reserves_exact_slots_and_leaves_extensions_alone():
    from app.services.studio.guide_bindings import bound_members

    fields = [
        {"element": {"idShort": "Part"}, "stem": "Part_"},
        {"element": {"idShort": "Part__02__"}},
        {"element": {"idShort": "Run__00__"}, "stem": "Run"},
        {"element": {"idShort": "Only__00__"}, "stem": "Only", "maximum": 1},
        {
            "stem": "Policy",
            "numbered": True,
            "element": {
                "idShort": "Policy",
                "semanticId": {"type": "ExternalReference", "keys": []},
            },
        },
        {
            "element": {"idShort": "Images", "modelType": "SubmodelElementList"},
            "stem": "Images_",
        },
    ]
    names = [
        "Part",
        "Part__01__",
        "Part__02__",
        "Part_03",
        "Part__00__",
        "Part__1__",
        "Part__001__",
        "Part__04__Note",
        "Only__01__",
        "Policy__01__",
        "Part__０１__",
        "Part__100__",
        "Part__01___",
        "Part__00__01__",
        "Run__00____01__",
        "Run__01__",
        "Images",
        "Images__01__",
        "Images_02",
    ]
    rows = [{"idShort": name} for name in names]
    spec = {"element": {"modelType": "Submodel"}, "children": fields}
    assert [indices for _, indices in bound_members(spec, rows)] == [
        [0, 1, 3, 11],
        [2],
        [15],
        [],
        [],
        [16, 18],
    ]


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
