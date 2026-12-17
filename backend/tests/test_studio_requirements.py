"""Portable buyer schema v2, field identity and authoring API."""

from __future__ import annotations

import gzip
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import published, releases
from app.services.studio.buyer import read_buyer
from app.services.studio.models import compact
from app.services.studio.requirement_fields import installed
from app.services.studio.requirements import MAX_REQUEST, validate_requirements
from app.services.studio.safety import StudioError

URL = "/api/studio/requirements"
VALIDATE = f"{URL}/validate"
HEADERS = {"content-type": "application/json"}


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def rule(field="SerialNumber", operator="present", *values, **changes):
    return {
        "field": field,
        "operator": operator,
        "values": list(values),
        "severity": "required",
        "scope": "every",
        "note": "",
        **changes,
    }


def guide(code="02006", *rules, **changes):
    return {
        "guide": code,
        "version": installed()[code]["version"],
        "releaseHash": releases.pins(releases.CURRENT)[code],
        "rules": list(rules),
        **changes,
    }


def request_v2(*guides, **changes):
    return {
        "schemaVersion": 2,
        "name": "Inlet valves",
        "version": "2026.1",
        "target": "3.1",
        "format": "aasx-json",
        "template": "any",
        "languages": [],
        "require": ["reader"],
        "guides": list(guides),
        **changes,
    }


def test_all_released_positions_have_stable_keys_and_explicit_operators(client):
    entries = installed()
    assert len(entries) == 77
    selected, unavailable = [], []
    total = 0
    for code, entry in entries.items():
        page = client.get(f"{URL}/fields/{quote(code, safe='')}")
        assert page.status_code == 200
        data = page.json()
        assert data["guide"] == code
        assert data["version"] == entry["version"]
        assert data["sourceSha256"] == entry["sha256"]
        assert data["releaseHash"] == releases.release_pin(entry)
        fields = {f["field"]: f for f in data["fields"]}
        assert fields and len(fields) == len(data["fields"])
        total += len(fields)
        for key, f in fields.items():
            assert 0 < len(key) <= 256
            assert len(f["choices"]) == len(set(f["choices"]))
            if not f["operators"]:
                assert f["unavailableReason"] == "conflictingType"
                unavailable.append((code, key))
            else:
                assert "present" in f["operators"]
        first = next(key for key, f in fields.items() if f["operators"])
        selected.append(guide(code, rule(first)))
        if code == "02006":
            assert fields["Markings[].MarkingFile"]["repeated"]
            assert fields["Markings[]"]["idShort"] == "Marking__00__"
            assert fields["SerialNumber"]["valueType"] == "xs:string"
            assert fields["ManufacturerName"]["operators"] == ["present", "languages"]
        if code == "02075@1.0.2":
            assert "AutomationMLAttributeAndInterfaceList[onOff].onOff" in fields
        if code == "02020@1.0.3":
            variable = next(
                f
                for f in fields.values()
                if f["field"].endswith("PropertySubmodelList[]")
            )
            assert variable["operators"] == ["present"]
            assert variable["modelType"] == "SubmodelElement"
    assert total == 8095
    assert unavailable == [
        ("02021@1.0.3", "TransformationMechanism.RackDrive.MovingPart")
    ]
    payload = request_v2(*selected)
    assert client.post(VALIDATE, json=payload).json() == payload


def test_schema_and_round_trip_keep_exact_typed_operands(client):
    schema = client.get(f"{URL}/schema").json()
    assert schema["properties"]["schemaVersion"]["const"] == 2
    assert schema["additionalProperties"] is False
    assert schema["$defs"]["LanguageRule"]["properties"]["values"]["maxItems"] == 12
    assert schema["$defs"]["GuideTerms"]["additionalProperties"] is False
    assert schema["$defs"]["IntervalRule"]["properties"]["values"]["minItems"] == 2
    payload = request_v2(
        guide(
            "02006",
            rule("SerialNumber", "equals", "00035"),
            rule("CompanyLogo", "mediaTypes", "image/png", "image/jpeg", scope="any"),
            rule(
                "UniqueProductIdentifier",
                "https",
                severity="recommended",
                note="See purchase order.",
            ),
            rule("ManufacturerName", "languages", "de-DE", "en"),
        ),
        guide(
            "02011@1.1.4",
            rule(
                "EntryNode.Node.BulkCount",
                "between",
                "9007199254740993",
                "18446744073709551615",
            ),
        ),
        guide(
            "02010@1.0.3",
            rule(
                "ServiceRequestNotification.ServiceType",
                "oneOf",
                "Service Hotline Support ",
                "Repair",
            ),
        ),
        guide("02001@1.0.3"),
        guide("02001@1.0.3~pea"),
        target="3.0",
    )
    response = client.post(VALIDATE, json=payload)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == payload
    assert payload["guides"][-1]["releaseHash"] != payload["guides"][-2]["releaseHash"]
    # A v1 parser must never discard v2 controls and accept an incomplete contract.
    with pytest.raises(StudioError):
        read_buyer({**payload, "schemaVersion": 1})


@pytest.mark.parametrize(
    "changes",
    [
        {"schemaVersion": True},
        {"schemaVersion": 2.0},
        {"schemaVersion": "2"},
        {"schemaVersion": 3},
        {"name": "\ufeff"},
        {"version": "v1\n2"},
        {"unknown": "secret"},
        {"languages": ["en", "en"]},
        {"require": ["logo", "logo"]},
        {"format": "json"},
        {"format": "xml", "require": ["embedded"]},
        {"guides": []},
        {"guides": [guide(), guide()]},
        {"guides": [guide(guide="..")]},
        {"guides": [guide(version="4.1")]},
        {"guides": [guide(releaseHash="f" * 64)]},
        {"guides": [guide("02006", rule(), rule())]},
        {"guides": [guide("02006", rule(scope="none"))]},
        {"guides": [guide("02006", rule(severity="skip"))]},
        {"guides": [guide("02006", rule(unknown="secret"))]},
        {"guides": [guide("02006", rule(note="x" * 281))]},
    ],
)
def test_an_invalid_contract_cannot_be_downgraded_or_ignored(client, changes):
    response = client.post(VALIDATE, json=request_v2(guide(), **changes))
    assert response.status_code == 422
    assert "secret" not in response.text


@pytest.mark.parametrize(
    ("code", "bad"),
    [
        ("02006", rule("MarkingFile")),
        ("02006", rule("Markings[0].MarkingFile")),
        ("02006", rule("SerialNumber", "between", "1", "2")),
        ("02006", rule("SerialNumber", "equals", "a", "b")),
        ("02006", rule("SerialNumber", "equals", False)),
        ("02006", rule("SerialNumber", "oneOf", "a", "a")),
        ("02006", rule("SerialNumber", "equals", " \ufeff ")),
        ("02006", rule("SerialNumber", "present", "unused")),
        ("02006", rule("ManufacturerName", "languages", "En-us")),
        ("02006", rule("CompanyLogo", "mediaTypes", "image/*")),
        ("02006", rule("CompanyLogo", "mediaTypes", "image/png; q=1")),
        ("02006", rule("CompanyLogo", "script", "alert(1)")),
        ("02006", rule("DateOfManufacture", "equals", "March")),
        ("02066", rule("ActualPersonnelWorkTime.key", "equals", "AUPT")),
        (
            "02010@1.0.3",
            rule("ServiceRequestNotification.Priority", "oneOf", "High", "Urgent"),
        ),
        (
            "02011@1.1.4",
            rule("EntryNode.Node.BulkCount", "between", "0", "18446744073709551616"),
        ),
        ("02011@1.1.4", rule("EntryNode.Node.BulkCount", "between", "10", "1")),
        ("02011@1.1.4", rule("EntryNode.Node.BulkCount", "between", "0", "Infinity")),
        ("02011@1.1.4", rule("EntryNode.Node.BulkCount", "between", "0", "1.5")),
        ("02021@1.0.3", rule("TransformationMechanism.RackDrive.MovingPart")),
        (
            "02076@1.0.3",
            rule(
                "flexibilitySpace_operationalPotential.storages[].energyLoss",
                "between",
                "1",
                "101",
            ),
        ),
    ],
)
def test_bad_rules_are_located_and_rejected(code, bad):
    with pytest.raises(StudioError, match="rule 1"):
        validate_requirements(request_v2(guide(code, bad)))


def test_contradictory_requirements():
    prefix = "InterfaceTemplateForHTTP.EndpointMetadata.securityDefinitions.combo_sc."
    terms = guide("02017@1.0.1", rule(prefix + "oneOf"), rule(prefix + "allOf[]"))
    with pytest.raises(StudioError, match="mutually exclusive"):
        validate_requirements(request_v2(terms))
    with pytest.raises(StudioError, match="embedded"):
        validate_requirements(
            request_v2(
                guide("02006", rule("CompanyLogo", "https")), require=["embedded"]
            )
        )


def test_gates_precede_plan_loads(client, monkeypatch):
    def unexpected(_code):
        pytest.fail("unvalidated input selected a plan")

    monkeypatch.setattr(published, "guide", unexpected)
    assert client.get(f"{URL}/fields/not-installed").status_code == 404
    unknown = request_v2(guide("02010@1.0.3"), guide(guide="unregistered"))
    assert client.post(VALIDATE, json=unknown).status_code == 422
    many = request_v2(
        guide("02010@1.0.3", *[rule()] * 130), guide("02006", *[rule()] * 127)
    )
    with pytest.raises(StudioError, match="256"):
        validate_requirements(many)
    huge = request_v2(guide("02010@1.0.3", rule(note="x" * MAX_REQUEST)))
    with pytest.raises(StudioError, match="64 KiB"):
        validate_requirements(huge)
    assert (
        client.post(
            VALIDATE, content=b"{}", headers={"content-type": "text/plain"}
        ).status_code
        == 415
    )
    valid = compact(request_v2(guide()))
    assert client.post(VALIDATE, content=valid, headers=HEADERS).status_code == 200
    duplicate = b'{"version":"earlier",' + valid[1:]
    assert client.post(VALIDATE, content=duplicate, headers=HEADERS).status_code == 422
    assert (
        client.post(
            VALIDATE, content=iter([b" " * MAX_REQUEST, b"{"]), headers=HEADERS
        ).status_code
        == 413
    )
    assert (
        client.post(VALIDATE, content=compact(huge), headers=HEADERS).status_code == 413
    )


def test_damaged_plan_does_not_appear_as_bad_supplier_input(
    client, monkeypatch, tmp_path
):
    code = "02010@1.0.3"
    profile = request_v2(guide(code))
    (tmp_path / f"{code}.json.gz").write_bytes(gzip.compress(b"{}"))
    monkeypatch.setattr(published, "DIRECTORY", tmp_path)
    published.guide.cache_clear()
    published.plan_bytes.cache_clear()
    assert client.get(f"{URL}/fields/{code}").status_code == 503
    assert client.post(VALIDATE, json=profile).status_code == 503


@pytest.mark.parametrize(
    ("left", "right"),
    [("any", "any"), ("every", "any"), ("any", "every"), ("every", "every")],
)
def test_alternative_scope_is_local_to_each_matching_submodel(left, right):
    prefix = "ProductData.SemiFinishedProductSpecification."
    first = rule(prefix + "Tube.WallThickness", scope=left)
    second = rule(prefix + "RectangularTube", scope=right)
    with pytest.raises(StudioError, match="mutually exclusive"):
        validate_requirements(request_v2(guide("02032@1.0.1", first, second)))
    second["severity"] = "recommended"
    validate_requirements(request_v2(guide("02032@1.0.1", first, second)))
    # A repeated parent can use a different branch in two separate rows.
    prefix = "BatteryMaterials[].BatteryMaterialLocation."
    terms = guide(
        "02035-6@1.0.2",
        rule(prefix + "ComponentName", scope=left),
        rule(prefix + "ComponentId", scope=right),
    )
    if left == right == "any":
        validate_requirements(request_v2(terms))
    else:
        with pytest.raises(StudioError, match="mutually exclusive"):
            validate_requirements(request_v2(terms))


@pytest.mark.parametrize(
    ("code", "bad"),
    [
        ("02067@1.0.2", rule("calendar", "mediaTypes", "image/png")),
        ("02075@1.0.2", rule("AutomationMLData", "mediaTypes", "image/png")),
        (
            "02017@1.2.2",
            rule(
                "InterfaceTemplateForCAN.InteractionMetadata.properties.property_name.forms.href",
                "equals",
                "bad",
            ),
        ),
        (
            "02076@1.0.3",
            rule(
                "flexibilitySpace_operationalPotential.flexibleLoads[].regenerationDuration",
                "between",
                "-0.1",
                "1",
            ),
        ),
        (
            "02066",
            rule(
                "ActualPersonnelWorkTime.currentValue", "equals", "PT0.1234567890123S"
            ),
        ),
        (
            "02006",
            rule(
                "ManufacturerName",
                "languages",
                *[f"e{letter}" for letter in "abcdefghijklm"],
            ),
        ),
    ],
)
def test_source_restrictions_and_language_limit_apply_to_operands(code, bad):
    with pytest.raises(StudioError, match="rule 1"):
        validate_requirements(request_v2(guide(code, bad)))


def test_twelve_languages_and_source_specific_values_are_supported():
    validate_requirements(
        request_v2(
            guide(
                "02006",
                rule(
                    "ManufacturerName",
                    "languages",
                    *[f"e{letter}" for letter in "abcdefghijkl"],
                ),
            ),
            guide("02067@1.0.2", rule("calendar", "mediaTypes", "text/calendar")),
            guide(
                "02075@1.0.2", rule("AutomationMLData", "mediaTypes", "application/xml")
            ),
            guide(
                "02017@1.2.2",
                rule(
                    "InterfaceTemplateForCAN.InteractionMetadata.properties.property_name.forms.href",
                    "equals",
                    "0x2a",
                ),
            ),
            guide(
                "02076@1.0.3",
                rule(
                    "flexibilitySpace_operationalPotential.flexibleLoads[].regenerationDuration",
                    "between",
                    "0",
                    "1",
                ),
            ),
            guide(
                "02066",
                rule(
                    "ActualPersonnelWorkTime.currentValue",
                    "equals",
                    "PT0.123456789012S",
                ),
            ),
        )
    )
