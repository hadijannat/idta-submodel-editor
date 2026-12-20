"""Portable buyer schema v2, field identity and authoring API."""

from __future__ import annotations

import gzip
import json
from typing import get_args
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import published, releases
from app.services.studio.buyer import read_buyer
from app.services.studio.models import compact
from app.services.studio.requirement_fields import (
    FieldCatalogue,
    GuideField,
    Operator,
    field_support,
    installed,
)
from app.services.studio.buyer_schema import MAX_REQUEST
from app.services.studio.requirements import validate_requirements
from app.services.studio.safety import StudioError, digest
from scripts.build_studio_guides import CLIENT_PINS

from .studio_buyer import guide, request_v2, rule

URL = "/api/studio/requirements"
VALIDATE = f"{URL}/validate"
HEADERS = {"content-type": "application/json"}


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_all_released_positions_have_stable_keys_and_explicit_operators(client):
    entries = installed()
    assert len(entries) == 77
    pinned = json.loads(CLIENT_PINS.with_name("clientRelease.json").read_text())[
        "buyerFields"
    ]
    assert pinned.keys() == entries.keys()
    support = json.loads(CLIENT_PINS.with_name("buyerFieldSupport.json").read_text())
    assert support["version"] == releases.CURRENT
    assert support["guides"].keys() == entries.keys()
    selected, unavailable = [], []
    total = 0
    for code, entry in entries.items():
        page = client.get(f"{URL}/fields/{quote(code, safe='')}")
        assert page.status_code == 200
        assert digest(page.content) == pinned[code]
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
        # The report the browser shows is counted from this same page.
        usable = [f for f in fields.values() if f["operators"]]
        assert support["guides"][code] == {
            "release": entry["version"],
            "fieldsSha256": pinned[code],
            "fields": len(fields),
            "usable": len(usable),
            "operators": {
                name: count
                for name in get_args(Operator)
                if (count := sum(name in f["operators"] for f in usable))
            },
            "excluded": [
                {"field": key, "reason": f["unavailableReason"]}
                for key, f in fields.items()
                if not f["operators"]
            ],
        }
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
    reported = support["guides"].values()
    assert sum(guide["fields"] for guide in reported) == 8095
    assert sum(guide["usable"] for guide in reported) == 8094
    assert [
        (code, row["field"], row["reason"])
        for code, guide in support["guides"].items()
        for row in guide["excluded"]
    ] == [
        (
            "02021@1.0.3",
            "TransformationMechanism.RackDrive.MovingPart",
            "conflictingType",
        )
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


def test_gates_precede_plan_loads(client, monkeypatch):
    def unexpected(_code):
        pytest.fail("unvalidated input selected a plan")

    monkeypatch.setattr(published, "guide", unexpected)
    monkeypatch.setattr(published, "plan_bytes", unexpected)
    assert client.get(f"{URL}/fields/not-installed").status_code == 404
    for rules in [[], [rule("ServiceRequestNotification.Priority")]]:
        unknown = request_v2(guide("02010@1.0.3", *rules), guide(guide="unregistered"))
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


def _field(name: str, operators: list[str], reason: str | None = None) -> GuideField:
    return GuideField(
        field=name,
        idShort=name,
        labels={},
        modelType="Property",
        valueType="xs:string",
        semanticId="urn:test",
        unit=None,
        minimum=None,
        maximum=None,
        repeated=False,
        choices=[],
        bounds=None,
        operators=operators,
        unavailableReason=reason,
        alternatives=[],
        mediaTypes=[],
        nonNegative=False,
        canIdentifier=False,
        durationPrecision=False,
        requiredNames=[],
        discriminator=None,
    )


def _page(*fields: GuideField) -> FieldCatalogue:
    return FieldCatalogue(
        guide="02999@1.0.0",
        version="1.0.0",
        releaseHash="0" * 64,
        sourceSha256="1" * 64,
        fields=list(fields),
    )


def test_field_support_counts_usable_positions_and_names_each_exclusion():
    page = _page(
        _field("Name", ["present", "languages"]),
        _field("Mass", ["present", "equals", "oneOf", "between"]),
        _field("Moving", [], "conflictingType"),
        _field("Link", ["present", "equals", "oneOf", "https"]),
        _field("Other", [], "conflictingType"),
    )
    assert field_support(page) == {
        "fields": 5,
        "usable": 3,
        "operators": {
            "present": 3,
            "equals": 2,
            "oneOf": 2,
            "between": 1,
            "languages": 1,
            "https": 1,
        },
        "excluded": [
            {"field": "Moving", "reason": "conflictingType"},
            {"field": "Other", "reason": "conflictingType"},
        ],
    }
    # The operators are listed in the order of the contract, not of appearance.
    assert list(field_support(page)["operators"]) == [
        name for name in get_args(Operator) if name in field_support(page)["operators"]
    ]
    assert field_support(_page()) == {
        "fields": 0,
        "usable": 0,
        "operators": {},
        "excluded": [],
    }


@pytest.mark.parametrize(
    "field",
    [_field("Silent", []), _field("Both", ["present"], "conflictingType")],
    ids=["neither operators nor a reason", "operators and a reason"],
)
def test_field_support_refuses_a_position_it_cannot_explain(field):
    with pytest.raises(releases.ReleaseMismatch, match="operators or a reason"):
        field_support(_page(_field("Name", ["present"]), field))
