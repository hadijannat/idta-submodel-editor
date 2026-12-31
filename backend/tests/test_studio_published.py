"""Synthetic authoring data for each installed plan, independent of the UI."""

from __future__ import annotations

import base64
import hashlib
import json
from copy import deepcopy
from unittest.mock import patch
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import delivery, handoff, published, reader
from app.services.studio.models import (
    RESOURCES,
    catalogue,
    nodes,
    template_checks,
    template_of,
)
from app.services.studio.safety import StudioError
from scripts.build_studio_catalogue import UPSTREAM
from scripts.studio_guide_sources import (
    AI_MODEL,
    COORDINATES,
    DEVIATION,
    MACHINING,
    MAINTENANCE,
    MATERIALS,
    OMIT,
    PURCHASE_ORDER,
    source_model,
)

MEASUREMENT = "02029-1@1.0.2"
DPP = "02099-1@1.0.2"
RUN = "02031-2@1.0"
GUIDES = sorted(published.summaries())
SAMPLES = {
    "xs:string": "Synthetic test",
    "xs:date": "2026-03-16",
    "xs:dateTime": "2026-03-16T08:30:00+00:00",
    "xs:time": "08:30:00",
    "xs:boolean": "false",
    "xs:duration": "PT1H",
    "xs:gYear": "2026",
    "xs:anyURI": "https://example.org/data",
    "xs:double": "1.5",
    "xs:float": "1.5",
    "xs:decimal": "1.5",
}


def fill(field: dict, ordinal: int = 1) -> dict:
    item = deepcopy(field["element"])
    kind = item["modelType"]
    if (
        "stem" in field
        and (item["idShort"].endswith("__") or field.get("numbered") or ordinal > 1)
        and kind != "Submodel"
    ):
        item["idShort"] = field["stem"] + str(ordinal).zfill(field["digits"])
    if kind in published.CHILDREN:
        if item.get("entityType") == "SelfManagedEntity":
            item["globalAssetId"] = "urn:example:asset:" + item["idShort"]
        members = []
        chosen = set()
        for child in field["children"]:
            if child.get("unavailable"):
                continue
            if (
                field.get("canForm")
                and child["element"].get("idShort") == "canv_payloadMapping"
            ):
                continue  # Exercise the object-mapped alternative separately.
            if group := child.get("exclusive"):
                if group in chosen:
                    continue
                chosen.add(group)
            members.extend(fill(child, i + 1) for i in range(max(1, child["minimum"])))
        if members:
            item[published.CHILDREN[kind]] = members
        if names := field.get("requiredNames"):
            for name, row in zip(names, members, strict=True):
                row["value"][0]["value"] = name
        if field.get("protocol"):
            _link_test_schemes(item, item["idShort"])
    elif kind == "ReferenceElement":
        item["value"] = {
            "type": "ExternalReference",
            "keys": [{"type": "GlobalReference", "value": "urn:example:document:1"}],
        }
    elif kind == "RelationshipElement":
        for end in ("first", "second"):
            item[end] = {
                "type": "ExternalReference",
                "keys": [{"type": "GlobalReference", "value": "urn:example:" + end}],
            }
    elif kind == "BasicEventElement":
        item.update(
            direction="output",
            state="on",
            observed={
                "type": "ModelReference",
                "keys": [{"type": "Submodel", "value": "urn:example:submodel"}],
            },
        )
    elif kind == "Capability":
        pass
    elif kind == "Blob":
        item["value"] = base64.b64encode(b'{"sample":true}').decode("ascii")
        item["contentType"] = "application/json"
    elif field.get("plantFile"):
        item.update(
            value="https://example.org/project.aml",
            contentType="model/vnd.automationml+xml",
        )
    elif field.get("requiredMedia") == "text/calendar":
        item.update(
            value="https://example.org/production.ics", contentType="text/calendar"
        )
    elif kind == "File":
        item["value"] = (
            "https://raw.githubusercontent.com/admin-shell-io/submodel-templates/"
            + UPSTREAM
            + "/LICENSE.txt"
        )
        item["contentType"] = "text/plain"
    elif kind == "MultiLanguageProperty":
        item["value"] = [{"language": "en", "text": "Test"}]
    elif kind == "Range":
        if item["valueType"] == "xs:dateTime":
            item["min"], item["max"] = (
                SAMPLES["xs:dateTime"],
                "2026-03-17T08:30:00+00:00",
            )
        elif item["valueType"] in {"xs:float", "xs:double", "xs:decimal", "xs:string"}:
            item["min"], item["max"] = "1.5", "2.5"
        else:
            item["min"], item["max"] = "1", "2"
    else:
        assert kind == "Property"
        item["value"] = (field.get("choices") or [SAMPLES.get(item["valueType"], "1")])[
            0
        ]
        if field.get("canIdentifier"):
            item["value"] = "can://0x1f2b3a00"
        if field.get("nonNegative"):
            item["value"] = "22.0"
        for pair in field.get("valuePairs", []):
            if pair["value"] == item["value"]:
                item["valueId"] = deepcopy(pair["valueId"])
    return item


def _link_test_schemes(item: dict, interface: str) -> None:
    if item["modelType"] == "SubmodelElementList" and item["idShort"] in (
        "security",
        "oneOf",
        "allOf",
    ):
        for i, member in enumerate(item["value"]):
            member["value"] = {
                "type": "ModelReference",
                "keys": [{"type": "Submodel", "value": "urn:example:submodel"}]
                + [
                    {"type": "SubmodelElementCollection", "value": key}
                    for key in (
                        interface,
                        "EndpointMetadata",
                        "securityDefinitions",
                        ["nosec_sc", "basic_sc"][i],
                    )
                ],
            }
    for child in item.get(published.CHILDREN.get(item["modelType"], ""), []):
        _link_test_schemes(child, interface)


PLANT = "02075@1.0.2"
HOST = "11b834a6-66bc-488b-92fa-c8d31d91a1ee"
OWNER = "220621a0-3622-4c8f-a2f7-f7a1fcf11111"


def _plant_example(sm: dict) -> None:
    def reference(*keys: tuple[str, str]) -> dict:
        return {
            "type": "ModelReference",
            "keys": [{"type": "Submodel", "value": sm["id"]}]
            + [{"type": kind, "value": value} for kind, value in keys],
        }

    def fragment(value: str) -> dict:
        return reference(
            ("File", "AutomationMLData"), ("FragmentReference", "AML/" + value)
        )

    _, _, marker, attributes = sm["submodelElements"]
    marker["value"] = fragment(HOST)
    for i, member in enumerate(attributes["value"]):
        prop, link = member["value"]
        link["first"] = fragment(OWNER + "." + prop["idShort"])
        link["second"] = reference(
            ("SubmodelElementList", attributes["idShort"]),
            ("SubmodelElementCollection", str(i)),
            ("Property", prop["idShort"]),
        )


@pytest.mark.parametrize("kind", ["template", "AutomationML link"])
@pytest.mark.parametrize("count", [0, 1, 99, 100, 101, 200])
def test_template_finding_limit(kind, count):
    from app.services.studio import attachments, plant
    from app.services.studio.model_checks import GuideMatch, check_guide
    from app.services.studio.model_data import issue

    def findings():
        for i in range(count):
            if i > 100:
                pytest.fail("The check should stop after the first omitted finding")
            yield f"Invalid entry {i}", f"submodels[2].submodelElements[{i}]"

    code = RUN if kind == "template" else PLANT
    env = product(code)["environment"]
    match = GuideMatch(2, env["submodels"][0], code)
    if kind == "template":
        with patch.object(published, "check_fields", return_value=findings()):
            rows = check_guide(match)
    else:
        with patch.object(plant, "check_links", return_value=findings()):
            rows = attachments.file_checks(env, [], (match,), embedded=False)
    problems = [
        r for r in rows if r["group"] == "template" and r["severity"] == "error"
    ]
    expected = [
        issue("template", f"Invalid entry {i}", f"submodels[2].submodelElements[{i}]")
        for i in range(min(count, 100))
    ]
    if count > 100:
        expected.append(
            issue(
                "template",
                f"More than 100 {kind} errors in submodels[2]. Fix these and run the checks again.",
            )
        )
    assert problems == expected


def product(code: str, fmt: str = "aasx-json") -> dict:
    guide = published.guide(code)
    sm = fill(guide["root"])
    sm["id"] = "urn:example:submodel"
    if code == PLANT:
        _plant_example(sm)
    env = {
        "assetAdministrationShells": [
            {
                "modelType": "AssetAdministrationShell",
                "id": "urn:example:shell",
                "idShort": "Product",
                "assetInformation": {
                    "assetKind": "Instance",
                    "globalAssetId": "urn:example:asset",
                },
                "submodels": [
                    {
                        "type": "ModelReference",
                        "keys": [{"type": "Submodel", "value": sm["id"]}],
                    }
                ],
            }
        ],
        "submodels": [sm],
    }
    if guide["conceptDescriptions"]:
        env["conceptDescriptions"] = deepcopy(guide["conceptDescriptions"])
    return {
        "environment": env,
        "buyer": {
            "schemaVersion": 1,
            "name": "Strict reader",
            "version": "1",
            "target": "3.1",
            "languages": [],
            "template": "any",
            "format": fmt,
            "require": ["definitions", "reader"],
        },
    }


# SHA-256 of each released client's sorted guidePins.json map. These values
# must stay independent of the installed index, even when adding a new release.
@pytest.mark.parametrize(
    ("version", "count", "expected"),
    [
        ("v3", 12, "2c3204f6760d5d2dd4eb539cc0840e4870363cf0bcf31d4d0298cf770addbadd"),
        ("v4", 30, "54f175b5fc35a5b8dc095505014bf9e7da5396e52b8a8ee445b4a36acd65821d"),
        ("v5", 53, "d0093120fe3b486b0ff3eab24f070eaa19b83b52b3b04b0072327dadafbc2f27"),
        ("v6", 72, "6f904ef7bab26401b297febfe56c03fbfe2a82080dfc2e26806ad878a3fa973d"),
    ],
)
def test_released_clients_keep_their_exact_guides(version, count, expected):
    client = TestClient(app)
    path = "/api/studio/templates"
    quick = client.get(path, params={"guides": "v2"}).json()
    response = client.get(path, params={"guides": version})
    assert response.status_code == 200
    entries = response.json()
    assert {key: entries[key] for key in quick} == quick
    pins = {k: v["planSha256"] for k, v in entries.items() if k not in quick}
    assert len(pins) == count
    assert (
        hashlib.sha256(json.dumps(pins, sort_keys=True).encode()).hexdigest()
        == expected
    )
    if version == "v4":
        assert "02035-1@1.0.1" in pins and "02001@1.0.3" not in pins


def test_current_catalogue_is_bounded_and_only_serves_installed_plans():
    client = TestClient(app)
    path = "/api/studio/templates"
    v2 = client.get(path + "?guides=v2")
    current = client.get(path + "?guides=v6")
    assert len(current.content) - len(v2.content) < 150_000
    assert len(GUIDES) == 72
    assert set(current.json()) == set(catalogue()) | set(GUIDES)
    assert client.get(path + "?guides=bogus").status_code == 422
    for name in ("index.json", "02099-1", "02002@0.0.0", "index%2F..%2Findex.json"):
        assert client.get("/api/studio/guides/" + name).status_code == 404


@pytest.mark.parametrize("code", GUIDES)
def test_guide_matches_one_published_file_and_contains_no_example_data(code):
    entry = published.summaries()[code]
    assert "plan" not in entry and "environment" not in entry
    assert entry["key"] == code
    assert code.removesuffix("~pea") == entry["number"] + "@" + entry["version"]
    assert entry["commit"] == UPSTREAM
    manifest = json.loads((RESOURCES / "idta-catalogue.json").read_bytes())
    matches = [
        f
        for line in manifest["entries"]
        if line["status"] == "published" and line["number"] == entry["number"]
        for release in line["releases"]
        if release["version"] == entry["version"]
        for f in release["files"]
        if entry["source"] == release["path"] + "/" + f["name"]
    ]
    assert len(matches) == 1
    assert not matches[0]["sample"] and matches[0]["sha256"] == entry["sha256"]
    result = TestClient(app).get("/api/studio/guides/" + quote(code))
    assert result.status_code == 200
    assert hashlib.sha256(result.content).hexdigest() == entry["planSha256"]
    plan = result.json()
    assert plan == published.guide(code)
    ids = [cd["id"] for cd in plan["conceptDescriptions"]]
    assert len(set(ids)) == len(ids)
    assert plan["root"]["element"]["semanticId"] == entry["reference"]
    for _, row in nodes(plan["root"]):
        assert not row.keys() & {
            "value",
            "valueId",
            "first",
            "second",
            "observed",
            "direction",
            "state",
            "globalAssetId",
            "specificAssetIds",
            "contentType",
            "min",
            "max",
            "qualifiers",
        }


def test_mismatched_installed_guide_is_rejected(monkeypatch, tmp_path):
    import gzip

    monkeypatch.setattr(published, "DIRECTORY", tmp_path)
    (tmp_path / (MEASUREMENT + ".json.gz")).write_bytes(gzip.compress(b"{}"))
    published.plan_bytes.cache_clear()
    with pytest.raises(StudioError, match="does not match"):
        published.plan_bytes(MEASUREMENT)


@pytest.mark.parametrize("code", GUIDES)
@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_full_example_reopens_with_exact_receipt_and_independent_reader(code, fmt):
    payload = product(code, fmt)
    if published.summaries()[code].get("omittedDefinitions"):
        blocked, data = delivery.review(payload, set())
        assert not blocked["ready"] and data is None
        assert any(
            i["path"] == "definitions" and i["severity"] == "error"
            for i in blocked["issues"]
        )
        payload["buyer"]["require"] = ["reader"]
    original = deepcopy(payload["environment"])
    assert "reader" in payload["buyer"]["require"]
    result, data = delivery.review(payload, set())
    assert result["ready"] and result["roundtrip"] and data, result["issues"][:4]
    assert payload["environment"] == original
    assert result["reader"]["status"] == "passed"
    assert result["reader"]["modelMatches"]
    assert result["reader"]["identifiersMatch"]
    assert result["reader"]["attachmentsMatch"]
    assert result["reader"]["firstDifference"] is None
    meta = published.summaries()[code]
    assert result["templates"] == [meta["number"]]
    assert result["templateSources"] == [
        {
            "submodel": 0,
            **{
                k: meta[k]
                for k in ("number", "title", "version", "semanticId", "sha256")
            },
        }
    ]
    package = handoff.deliver(dict(payload, expectedSha256=result["sha256"]), set())
    reopened = handoff.open_delivery(base64.b64decode(package["data"]))
    assert reopened["environment"] == payload["environment"]
    assert reopened["source"]["sha256"] == hashlib.sha256(data).hexdigest()


def test_a_required_value_must_be_in_its_declared_scope():
    env = product(MEASUREMENT)["environment"]
    members = env["submodels"][0]["submodelElements"]
    group = next(row for row in members if row["idShort"] == "MeasuredValue")
    value = next(row for row in group["value"] if row["idShort"] == "Value")
    group["value"].remove(value)
    members.append(value)
    assert any("Add Value" in issue["message"] for issue in template_checks(env))
    group["value"].append(members.pop())
    value["valueType"] = "xs:boolean"
    assert any("Check the type" in issue["message"] for issue in template_checks(env))


def test_repeated_groups_checked_individually_and_vendor_fields_preserved():
    env = product(RUN)["environment"]
    rows = env["submodels"][0]["submodelElements"]
    first = next(row for row in rows if row["idShort"] == "Run01")
    second = deepcopy(first)
    second["idShort"] = "Run02"
    rows.extend(
        [
            {"modelType": "Property", "idShort": "RunNote", "valueType": "xs:string"},
            second,
        ]
    )
    assert not template_checks(env)
    second.pop("value")
    issues = template_checks(env)
    assert len(issues) == 1 and "RunResult" in issues[0]["message"]
    assert f"submodelElements[{len(rows) - 1}]" in issues[0]["path"]


def test_invalid_choice_and_inconsistent_identifier_block_delivery():
    payload = product(DPP)
    rows = payload["environment"]["submodels"][0]["submodelElements"]
    choice = next(row for row in rows if row["idShort"] == "granularity")
    for value, error in (("bad", "listed value"), ("Item", "coded value reference")):
        choice["value"] = value
        result, data = delivery.review(payload, set())
        assert not result["ready"] and not data
        assert any(error in issue["message"] for issue in result["issues"])


def test_installed_source_ids_are_reserved_and_strict_definitions_must_match():
    payload = product(DPP)
    env = payload["environment"]
    sm = env["submodels"][0]
    sm["id"] = published.summaries()[DPP]["sourceId"]
    env["assetAdministrationShells"][0]["submodels"][0]["keys"][0]["value"] = sm["id"]
    env["conceptDescriptions"].pop()
    result, _ = delivery.review(payload, set())
    assert not result["ready"]
    assert any("template" in issue["message"].lower() for issue in result["issues"])
    assert any("missing or changed" in issue["message"] for issue in result["issues"])


def test_value_reference_pairs_are_a_set_but_integrity_of_each_pair_is_required():
    a, b = (
        {"value": "a", "valueId": {"keys": [{"value": "A"}]}},
        {"value": "b", "valueId": {"keys": [{"value": "B"}]}},
    )

    def view(*rows):
        return reader.comparison_view({"valueReferencePairs": list(rows)})

    assert view(a, b) == view(b, a)
    assert view(a, b) != view(a)
    assert view(a, b) != view(a, a, b)
    assert view(a, b) != view(dict(a, value="x"), b)
    assert view(a, b) != view(
        dict(a, valueId=b["valueId"]), dict(b, valueId=a["valueId"])
    )
    assert reader.comparison_view({"keys": [a, b]}) != reader.comparison_view(
        {"keys": [b, a]}
    )


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("Value", "0", "0.0"),
        ("MeasurementTimestamp", "2026-03-16T08:30:00Z", "+00:00"),
    ],
)
def test_numeric_and_timestamp_reader_differences_are_actionable_and_still_block(
    name, value, message
):
    payload = product(MEASUREMENT)
    _, row = next(
        (path, r)
        for path, r in nodes(payload["environment"])
        if r.get("idShort") == name
    )
    row["value"] = value
    result, data = delivery.review(payload, set())
    assert (
        result["reader"]["status"] == "different" and not data and not result["ready"]
    )
    assert row["value"] == value
    assert any(
        message in i["message"] and i["severity"] == "error" for i in result["issues"]
    )


def test_wrong_release_declaration_and_invalid_list_members_block_review():
    model = product("02031-1@1.0")["environment"]
    model["submodels"][0]["administration"]["templateId"] = "urn:example:different"
    assert any("declared template ID" in i["message"] for i in template_checks(model))
    model = product(DPP)["environment"]
    spec = next(
        row
        for _, row in nodes(model)
        if row.get("idShort") == "contentSpecificationIds"
    )
    spec["value"][0].pop("value")
    assert any("Enter list item" in i["message"] for i in template_checks(model))
    spec["value"][0]["valueType"] = "xs:boolean"
    assert any("Check the type" in i["message"] for i in template_checks(model))


@pytest.mark.parametrize(
    ("code", "name", "expected"),
    [
        ("02046@1.0.2", "WorkstationConfigurationRecords", True),
        (DPP, "contentSpecificationIds", False),
    ],
)
def test_list_ordering_compares_effective_flags_without_mutating_the_import(
    code, name, expected
):
    payload = product(code)
    row = next(r for _, r in nodes(payload["environment"]) if r.get("idShort") == name)
    assert row["orderRelevant"] is expected
    row["orderRelevant"] = not expected
    result, data = delivery.review(payload, set())
    assert not result["ready"] and not data
    assert any("orderRelevant" in i["message"] for i in result["issues"])
    row.pop("orderRelevant")
    result, data = delivery.review(payload, set())
    assert result["ready"] is expected
    assert bool(data) is expected
    assert "orderRelevant" not in row


def combined_product(codes, fmt="aasx-json"):
    payload = product(codes[0], fmt)
    env = payload["environment"]
    shell = env["assetAdministrationShells"][0]
    definitions = {cd["id"]: cd for cd in env.get("conceptDescriptions", [])}
    conflicts = set()
    for code in codes[1:]:
        additional = product(code, fmt)["environment"]
        (sm,) = additional["submodels"]
        sm["id"] += ":" + code
        env["submodels"].append(sm)
        ref = additional["assetAdministrationShells"][0]["submodels"][0]
        ref["keys"][0]["value"] = sm["id"]
        shell["submodels"].append(ref)
        for cd in additional.get("conceptDescriptions", []):
            if definitions.setdefault(cd["id"], cd) != cd:
                conflicts.add(cd["id"])
    env["conceptDescriptions"] = list(definitions.values())
    return payload, conflicts


def test_definition_checks_do_not_reread_evicted_guides():
    codes = GUIDES[:9]
    payload, _ = combined_product(codes)
    del payload["environment"]["conceptDescriptions"]
    # Count actual plan loads, including the first load for each release.
    published.guide.cache_clear()
    published.plan_bytes.cache_clear()
    with patch.object(published.gzip, "open", wraps=published.gzip.open) as reads:
        report, data = delivery.review(payload, set())
    assert not report["ready"] and data is None
    assert report["templates"] == [
        published.summaries()[code]["number"] for code in codes
    ]
    assert any(issue["path"] == "definitions" for issue in report["issues"])
    assert [call.args[0] for call in reads.call_args_list] == [
        published.DIRECTORY / (code + ".json.gz") for code in codes
    ]


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_seven_part_battery_delivery_preserves_definitions_and_reports_all_exceptions(
    fmt,
):
    codes = [k for k in GUIDES if k.startswith("02035-")]
    assert len(codes) == 7
    payload, conflicts = combined_product(codes, fmt)
    env = payload["environment"]
    assert conflicts == {
        "0173-1#02-AAO099#004",
        "urn:samm:io.admin-shell.idta.batterypass.technical_data:1.0.0#manufacturerIdentifier",
    }
    original = deepcopy(env)
    report, data = delivery.review(payload, set())
    assert not report["ready"] and data is None
    blocked = [i["message"] for i in report["issues"] if i["path"] == "definitions"]
    assert len(blocked) == 3
    for part in ["02035-4", "02035-5", "02035-6"]:
        assert any(part in reason for reason in blocked)
    payload["buyer"]["require"] = ["reader"]
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]
    assert report["reader"]["status"] == "passed"
    assert report["templates"] == [code.split("@")[0] for code in codes]
    package = handoff.deliver(dict(payload, expectedSha256=report["sha256"]), set())
    reopened = handoff.open_delivery(base64.b64decode(package["data"]))
    assert reopened["environment"] == env == original


@pytest.mark.parametrize(
    "code",
    [
        "02004@2.0.4",
        "02023@1.0.3",
        "02035-2@1.0.2",
        "02035-3@1.0.2",
    ],
)
def test_shared_semantic_reference_requires_an_unambiguous_template_id(code):
    payload = product(code)
    sm = payload["environment"]["submodels"][0]
    assert template_of(sm) == code
    for declared in [None, sm["administration"]["templateId"].upper()]:
        if declared:
            sm["administration"]["templateId"] = declared
        else:
            del sm["administration"]["templateId"]
        assert template_of(sm) is None
        report, data = delivery.review(payload, set())
        assert not report["ready"] and data is None
        assert any(
            i["path"] == "submodels[0].administration.templateId"
            and i["severity"] == "error"
            for i in report["issues"]
        )


def test_general_handover_request_distinguishes_the_battery_specific_template():
    old = catalogue()["02004"]["environment"]["submodels"][0]
    assert template_of(old) == "02004"
    for code in ["02004@2.0.4", "02035-2@1.0.2"]:
        payload = product(code)
        payload["buyer"]["require"] = ["handover"]
        report, _ = delivery.review(payload, set())
        assert report["ready"] is (code == "02004@2.0.4")
        assert any(i["path"] == "02004" for i in report["issues"]) is code.startswith(
            "02035-"
        )


def test_scoped_either_or_preserves_other_locations_and_rejects_an_extra_choice():
    code = "02035-6@1.0.2"
    payload = product(code)
    payload["buyer"]["require"] = ["reader"]
    env = payload["environment"]
    items = next(
        n["value"] for _, n in nodes(env) if n.get("idShort") == "BatteryMaterials"
    )
    items.append(deepcopy(items[0]))
    location = next(
        n for _, n in nodes(items[1]) if n.get("idShort") == "BatteryMaterialLocation"
    )
    alternative = next(
        n
        for _, n in nodes(published.guide(code)["root"])
        if n.get("idShort") == "ComponentId"
    )
    location["value"].append({**deepcopy(alternative), "value": "PC-001"})
    issues = template_checks(env)
    assert any(
        "Choose only one" in i["message"] and ".value[1]." in i["path"] for i in issues
    )
    del location["value"][0]
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]
    assert not any("Choose only one" in i["message"] for i in report["issues"])


def test_generated_exceptions_apply_only_to_the_verified_source_bytes():
    marked = {
        g["sha256"]: g["omittedDefinitions"]
        for g in published.summaries().values()
        if g.get("omittedDefinitions")
    }
    assert set(marked) == set(OMIT) | set(COORDINATES) | {
        MAINTENANCE,
        AI_MODEL,
        MACHINING,
        PURCHASE_ORDER,
    }
    assert len(marked[MACHINING]) == 1 and len(marked[PURCHASE_ORDER]) == 10
    assert marked[MAINTENANCE] == [
        "https://admin-shell.io/idta/PredictiveMaintenance/RULCondition/1/0",
        DEVIATION,
    ]
    assert marked[AI_MODEL] == [
        "https://admin-shell.io/idta/AIModelNameplate/AITypeSpecificInformation/Hyperparameter/1/0"
    ]
    assert {sha: marked[sha] for sha in OMIT} == {sha: [cd] for sha, cd in OMIT.items()}
    for sha, (_, count) in COORDINATES.items():
        assert len(set(marked[sha])) == count
    for sha in marked:
        entry = {"sha256": sha, "name": "tampered", "sample": False, "opens": True}
        with pytest.raises(ValueError, match="original bytes"):
            source_model(entry, b"{}")
    assert [
        g["sha256"] for g in published.summaries().values() if g.get("embeddedModel")
    ] == [MATERIALS]
    # Even well-formed new bytes do not inherit an exemption by name.
    data = b'{"conceptDescriptions":[{"modelType":"ConceptDescription","id":"urn:test","idShort":"A"}]}'
    unreviewed = {
        "name": "same-name.json",
        "sha256": hashlib.sha256(data).hexdigest(),
        "sample": False,
        "opens": True,
    }
    with pytest.raises(ValueError, match="Review the source"):
        source_model(unreviewed, data)


@pytest.mark.parametrize(
    ("value", "valid"),
    [
        ("0", True),
        ("100.0", True),
        ("53.25", True),
        ("-0.0001", False),
        ("145", False),
        ("100.000000000000000001", False),
    ],
)
def test_02080_enforces_percentages_without_float_rounding(value, valid):
    payload = product("02080@1.0.2")
    members = {
        "RecycledContent",
        "FillerMassPercentage",
        "ContentOfTheMainPlasticType",
        "PercentConfidenceOfCertificateOfAnalysis",
        "CoefficientOfVariationWRTCertificateOfAnalysis",
    }
    rows = {
        el["idShort"]: el
        for _, el in nodes(payload["environment"]["submodels"])
        if el.get("idShort") in members
    }
    assert rows.keys() == members
    for row in rows.values():
        row["value"] = value
    payload["buyer"]["require"] = ["definitions"]
    report, data = delivery.review(payload, set())
    assert report["ready"] is valid and bool(data) is valid
    errors = [
        i["message"]
        for i in report["issues"]
        if i["group"] == "template" and i["severity"] == "error"
    ]
    if valid:
        assert not errors
    else:
        assert len(errors) == len(members)
        for name in members:
            assert any(name in msg and "between 0 and 100" in msg for msg in errors)


CAPABILITIES = "02020@1.0.3"


def _item(env: dict, name: str) -> dict:
    return next(row for _, row in nodes(env["submodels"]) if row.get("idShort") == name)


def _plan_field(code: str, name: str) -> dict:
    def descend(field):
        yield field
        for child in field.get("children", []):
            yield from descend(child)

    return next(
        f
        for f in descend(published.guide(code)["root"])
        if f["element"].get("idShort") == name
    )


def test_constraint_set_needs_a_constraint_and_its_type_must_match():
    env = product(CAPABILITIES)["environment"]
    assert not template_checks(env)
    constraint = _item(env, "ConstraintType")
    constraint["value"] = "OperationConstraint"
    assert any("Match ConstraintType" in i["message"] for i in template_checks(env))
    constraint.update(modelType="SubmodelElementCollection", value=[])
    assert any("Check the type" in i["message"] for i in template_checks(env))
    _item(env, "ConstraintSet").pop("value")
    assert any("Choose at least one" in i["message"] for i in template_checks(env))


@pytest.mark.parametrize("kind", ["Property", "Range", "MultiLanguageProperty"])
@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_capability_property_list_specialization_and_roles(kind, fmt):
    payload = product(CAPABILITIES, fmt)
    env = payload["environment"]
    capability = _item(env, "Capability")
    roles = _plan_field(CAPABILITIES, "Capability")["roles"]
    capability["qualifiers"] = [
        {
            **deepcopy(role),
            "kind": "ValueQualifier",
            "valueType": "xs:boolean",
            "value": "true",
        }
        for role in roles
        if role["type"] == "Offered"
    ]
    container = _item(env, "PropertyContainer")
    members = container["value"]
    members.remove(_item(env, "PropertyRange"))
    assert any("Choose at least one" in i["message"] for i in template_checks(env))
    seq = fill(_plan_field(CAPABILITIES, "PropertySubmodelList"))
    seq["typeValueListElement"] = kind
    member = {"modelType": kind}
    if kind != "MultiLanguageProperty":
        member["valueType"] = "xs:string"
    seq["value"] = [fill({"element": member})]
    members.append(seq)
    assert not template_checks(env)
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]
    assert report["reader"]["status"] == "passed" and report["roundtrip"]
    seq.pop("valueTypeListElement")
    assert any("Check the type" in i["message"] for i in template_checks(env))
    seq["valueTypeListElement"] = "xs:string"
    seq["value"] = []
    assert any("Add list item" in i["message"] for i in template_checks(env))
    members.append(fill(_plan_field(CAPABILITIES, "PropertyProperty")))
    assert any("Choose only one" in i["message"] for i in template_checks(env))


def test_roles_reject_conflicts_and_do_not_erase_other_qualifiers():
    env = product(CAPABILITIES)["environment"]
    el = _item(env, "Capability")
    assert "qualifiers" not in el
    el["qualifiers"] = [{"type": "Other", "valueType": "xs:string", "value": "yes"}]
    assert not template_checks(env)
    required, offered, _ = _plan_field(CAPABILITIES, "Capability")["roles"]

    def role(spec, value):
        return {
            **deepcopy(spec),
            "kind": "ValueQualifier",
            "valueType": "xs:boolean",
            "value": value,
        }

    el["qualifiers"].append(role(required, "0"))
    assert any("boolean role" in i["message"] for i in template_checks(env))
    el["qualifiers"].append(role(offered, "1"))
    assert not template_checks(env)
    el["qualifiers"][2]["semanticId"]["referredSemanticId"] = {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": "urn:example:role"}],
    }
    assert not template_checks(env)
    el["qualifiers"][2]["type"] = "OtherName"
    assert any("boolean role" in i["message"] for i in template_checks(env))
    el["qualifiers"][2]["type"] = offered["type"]
    el["qualifiers"][1]["value"] = "true"
    assert any("boolean role" in i["message"] for i in template_checks(env))
    el["qualifiers"][1]["value"] = "false"
    el["qualifiers"][2]["semanticId"] = required["semanticId"]
    assert any("boolean role" in i["message"] for i in template_checks(env))


@pytest.mark.parametrize(
    ("code", "name"), [("02026@1.0.3", "AxisX"), ("02045@1.0.2", "AxisY")]
)
def test_axis_changes_are_local_to_instances_and_disclosed(code, name):
    env = product(code)["environment"]
    meta = published.summaries()[code]
    row = _item(env, name)
    assert row["semanticId"]["keys"][0]["value"] in meta["omittedDefinitions"]
    assert all(row.get("idShort") not in {"X", "Y", "Z"} for _, row in nodes(env))
    assert not any(
        cd["id"] in meta["omittedDefinitions"] for cd in env["conceptDescriptions"]
    )


def test_numbered_policy_check_uses_semantics_even_after_renaming():
    env = product("02056@1.0.3")["environment"]
    policy = _item(env, "Policy01")
    for name in ("Policy", "Policy3", "Policy1000", "PolicyAlias", "Other"):
        policy["idShort"] = name
        assert any("two or three digits" in i["message"] for i in template_checks(env))
    policy["idShort"] = "Policy999"
    assert not template_checks(env)


def test_model_references_entities_and_optional_relationships_have_their_own_checks():
    env = product("02001@1.0.3~pea")["environment"]
    link = _item(env, "M0013_FAT_Protocol")
    del link["second"]
    assert any("both ends" in i["message"] for i in template_checks(env))
    env = product("02011@1.1.4")["environment"]
    entity = next(
        row
        for _, row in nodes(env["submodels"])
        if row.get("entityType") == "SelfManagedEntity"
    )
    entity.pop("globalAssetId")
    assert any("asset identity" in i["message"] for i in template_checks(env))
    entity["specificAssetIds"] = [{"name": "Tag", "value": "BR-42"}]
    assert not template_checks(env)
    entity["globalAssetId"] = "urn:example:asset"
    assert any("asset identity" in i["message"] for i in template_checks(env))
    env = product("02036@1.0.1")["environment"]
    _item(env, "PcnEventsOutgoing")["observed"]["type"] = "ExternalReference"
    assert any("observed model path" in i["message"] for i in template_checks(env))


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("originals", [(0,), (1,), (0, 1)])
def test_pcn_source_addresses_reopen_in_place(fmt, originals):
    payload = product("02036@1.0.1", fmt)
    env = payload["environment"]
    for index in originals:
        _item(env, f"PhysicalAddress{index}")["idShort"] = f"PhysicalAddress__{index}__"
    _item(env, "Manufacturer")["value"].reverse()
    original = deepcopy(env)
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]
    assert report["reader"]["status"] == "passed"
    assert delivery.inspect(data, "aasx")["environment"] == original == env


def test_pcn_source_addresses_keep_cardinality_and_distinct_concepts():
    env = product("02036@1.0.1")["environment"]
    manufacturer = _item(env, "Manufacturer")
    a = _item(env, "PhysicalAddress0")
    b = _item(env, "PhysicalAddress1")
    clone = deepcopy(a)
    a["idShort"] = "PhysicalAddress__0__"
    b["idShort"] = "PhysicalAddress__1__"
    assert not template_checks(env)
    manufacturer["value"].append(clone)
    assert any(
        "number of entries for PhysicalAddress0" in x["message"]
        for x in template_checks(env)
    )
    manufacturer["value"].pop()
    b["idShort"] = "PhysicalAddress__2__"
    assert any("Add PhysicalAddress1" in x["message"] for x in template_checks(env))
    b["idShort"] = "PhysicalAddress__1__"
    b["semanticId"] = deepcopy(a["semanticId"])
    assert any(
        "semantic reference for PhysicalAddress1" in x["message"]
        for x in template_checks(env)
    )


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_explicit_false_role_retained_and_independent_reader_difference_blocks(fmt):
    payload = product(CAPABILITIES, fmt)
    el = _item(payload["environment"], "Capability")
    required, offered, _ = _plan_field(CAPABILITIES, "Capability")["roles"]
    el["qualifiers"] = [
        {
            **deepcopy(role),
            "kind": "ValueQualifier",
            "valueType": "xs:boolean",
            "value": value,
        }
        for role, value in [(required, "false"), (offered, "true")]
    ]
    before = deepcopy(el)
    assert not template_checks(payload["environment"])
    report, data = delivery.review(payload, set())
    assert el == before and not report["ready"] and data is None
    assert report["reader"]["status"] == "different"
    assert any(
        "qualifier value" in i["message"] and i["severity"] == "error"
        for i in report["issues"]
    )


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("position", [0, 1, 2])
@pytest.mark.parametrize("blank", ["   ", "\ufeff", " \ufeff\u00a0\ufeff  "])
def test_event_paths_must_have_nonblank_keys_at_every_depth(fmt, position, blank):
    payload = product("02036@1.0.1", fmt)
    event = _item(payload["environment"], "PcnEventsOutgoing")
    keys = event["observed"]["keys"]
    keys.extend(
        [
            {"type": "SubmodelElementCollection", "value": "Measurements"},
            {"type": "Property", "value": "Temperature"},
        ]
    )
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]
    keys[position]["value"] = blank
    report, data = delivery.review(payload, set())
    assert keys[position]["value"] == blank
    assert not report["ready"] and data is None
    assert any(
        "observed model path" in i["message"] and i["severity"] == "error"
        for i in report["issues"]
    )


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_moving_part_conflict_follows_renamed_rack_members(fmt):
    code = "02021@1.0.3"
    payload = product(code, fmt)
    payload["buyer"]["require"] = ["definitions"]
    env = payload["environment"]
    rack = _item(env, "RackDrive")
    member = deepcopy(_plan_field(code, "MovingPart")["element"])
    member["idShort"] = "PartOnThisDrive"
    member["value"] = "1"
    rack["statements"].append(member)
    iri = member["semanticId"]["keys"][0]
    for name in ("RackDrive", "LineOne"):
        rack["idShort"] = name
        for concept in ("RackMovingPart", "MovingPart"):
            iri["value"] = (
                f"https://admin-shell.io/idta/PowerDriveTrainSizing/{concept}/1/0"
            )
            report, data = delivery.review(payload, set())
            assert not report["ready"] and data is None
            assert any(
                "Omit MovingPart" in i["message"] and i["severity"] == "error"
                for i in report["issues"]
            )
    iri["value"] = "urn:example:custom-rack-sensor"
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]


def test_guided_ids_treat_blank_pasted_text_as_absent_without_normalising_identifiers():
    row = {
        "modelType": "Entity",
        "entityType": "SelfManagedEntity",
        "globalAssetId": "\ufeff",
    }
    assert not published.populated(row)
    del row["globalAssetId"]
    row["specificAssetIds"] = [{"name": "Serial", "value": " \ufeff "}]
    assert not published.populated(row)
    row["specificAssetIds"][0]["value"] = " 0 "
    assert published.populated(row)
    assert row["specificAssetIds"][0]["value"] == " 0 "
    ref = {"type": "ModelReference", "keys": [{"type": "Submodel", "value": "\ufeff"}]}
    assert not published.populated({"modelType": "ReferenceElement", "value": ref})
    good = {
        "type": "ModelReference",
        "keys": [{"type": "Submodel", "value": "urn:example:asset"}],
    }
    for first, second in ((ref, good), (good, ref)):
        assert not published.populated(
            {"modelType": "RelationshipElement", "first": first, "second": second}
        )


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_optional_reference_can_be_cleared_but_never_delivered_with_a_blank_key(fmt):
    payload = product("02012@1.0.2", fmt)
    reference = _item(payload["environment"], "EnterpriseReference")
    reference["value"]["keys"][0]["value"] = " \ufeff "
    report, data = delivery.review(payload, set())
    assert not report["ready"] and data is None
    assert any(
        "Complete each key for EnterpriseReference" in i["message"]
        for i in report["issues"]
    )
    del reference["value"]
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_optional_probability_checks_every_supplied_code_before_presence(fmt):
    payload = product("02019@1.0.4", fmt)
    probability = _item(payload["environment"], "FailureProbability")
    for value in ("low", None, "   ", "\ufeff", " \ufeff ", "unknown", "critical"):
        if value is None:
            del probability["value"]
        else:
            probability["value"] = value
        report, data = delivery.review(payload, set())
        if value in ("low", None, "critical"):
            assert report["ready"] and data, report["issues"][:4]
        else:
            assert not report["ready"] and data is None
            assert any(
                "listed value for FailureProbability" in issue["message"]
                for issue in report["issues"]
            )
            assert probability["value"] == value


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize(
    "code, name",
    [
        ("02012@1.0.2", "TagName"),
        ("02019@1.0.4", "PAMSpecificationSheetIdentification"),
        ("02029-1@1.0.2", "Unit"),
        ("02036@1.0.1", "ReasonClassificationSystem"),
        ("02036@1.0.1", "ManufacturerName"),
    ],
)
def test_required_text_rejects_pasted_blank_values_in_both_serialisations(
    fmt, code, name
):
    payload = product(code, fmt)
    row = _item(payload["environment"], name)
    # A nonblank translation in any language is sufficient.
    translated = row["modelType"] == "MultiLanguageProperty"
    for text in ("\ufeff", " \ufeff\u00a0\ufeff ", "Werk Mitte"):
        row["value"] = (
            [{"language": "en", "text": "\ufeff"}, {"language": "de", "text": text}]
            if translated
            else text
        )
        expected = deepcopy(row)
        report, data = delivery.review(payload, set())
        assert row == expected
        if text == "Werk Mitte":
            assert report["ready"] and data, report["issues"][:4]
        else:
            assert not report["ready"] and data is None
            assert any(
                f"Enter {name}." in i["message"] and i["severity"] == "error"
                for i in report["issues"]
            )
