# SPDX-License-Identifier: MPL-2.0
"""Edit model declarations in Classic without dispatching events or changing links."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from aas_core3_1 import jsonization, xmlization
from app.dependencies import get_fetcher
from app.main import app
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from app.utils.aas_verification import v31
from basyx.aas import model
from basyx.aas.adapter import aasx
from fastapi.testclient import TestClient
from scripts.classic_profiles import FullProfile
from scripts.classic_readback import FieldComparison, read_output, strict_reopen
from tests.test_template_requirements import _build_aasx


def package(*, locked=False):
    target = model.SubmodelElementCollection("Meter")
    template = model.Submodel(
        id_="urn:test:declarations",
        id_short="Machine",
        kind=model.ModellingKind.TEMPLATE,
        submodel_element=[target],
    )
    template.submodel_element.add(
        model.BasicEventElement(
            "Signal",
            observed=model.ModelReference.from_referable(target),
            direction=model.Direction.OUTPUT,
            state=model.StateOfEvent.OFF,
            message_topic="line/a",
            message_broker=model.ModelReference.from_referable(template),
            last_update=datetime(2023, 10, 4, tzinfo=UTC),
            min_interval=model.datatypes.from_xsd("PT1S", model.datatypes.Duration),
            max_interval=model.datatypes.from_xsd("PT30S", model.datatypes.Duration),
        )
    )
    template.submodel_element.add(
        model.Capability(
            "Pick",
            display_name=model.MultiLanguageNameType({"fr": "Prise", "de": "Greifen"}),
            description=model.MultiLanguageTextType({"fr": "Saisir une pièce"}),
            semantic_id=model.ExternalReference(
                (model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:test:grasp"),)
            ),
            qualifier=(
                [model.Qualifier("SMT/AccessMode", str, value="readOnly")]
                if locked
                else []
            ),
        )
    )
    shell = model.AssetAdministrationShell(
        id_="urn:test:shell",
        id_short="Shell",
        asset_information=model.AssetInformation(
            asset_kind=model.AssetKind.INSTANCE, global_asset_id="urn:test:asset"
        ),
        submodel={model.ModelReference.from_referable(template)},
    )
    data = BytesIO()
    with aasx.AASXWriter(data) as writer:
        writer.write_all_aas_objects(
            "/aasx/data.json",
            model.DictObjectStore([shell, template]),
            aasx.DictSupplementaryFileContainer(),
            write_json=True,
        )
    return data.getvalue()


@pytest.fixture(scope="module")
def source():
    return package()


def _shapes(source):
    schema = ParserService().parse_aasx_to_ui_schema(source)
    return {element["idShort"]: element for element in schema["elements"]}


@pytest.fixture
def client(monkeypatch, source):
    class Source:
        async def fetch_template_aasx(self, path):
            return source

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Source)
    return TestClient(app)


def _form(**edits):
    return {
        "elements": {"Meter": {"elements": {}}, "Pick": {}, "Signal": {}, **edits},
        "metadata": {"submodelId": "urn:test:instance"},
    }


def _read(data, fmt):
    if fmt == "json":
        env = jsonization.environment_from_jsonable(json.loads(data))
    else:
        with ZipFile(BytesIO(data)) as archive:
            if fmt == "aasx-xml":
                env = xmlization.environment_from_str(
                    archive.read("aasx/data.xml").decode()
                )
            else:
                env = jsonization.environment_from_jsonable(
                    json.loads(archive.read("aasx/data.json"))
                )
    assert not list(v31.verify(env))
    sm = jsonization.to_jsonable(env)["submodels"][0]
    return {element["idShort"]: element for element in sm["submodelElements"]}


def test_schema_has_own_translations_and_lexical_event_state(source):
    schema = _shapes(source)
    assert schema["Signal"]["direction"] == "output"
    assert schema["Signal"]["state"] == "off"
    assert schema["Signal"]["maxInterval"] == "PT30S"
    assert schema["Signal"]["eventReferencePaths"] == {
        "observed": ["urn:test:declarations", "Meter"],
        "messageBroker": ["urn:test:declarations"],
    }
    assert schema["Pick"]["capabilityMetadata"] == {
        "displayName": {"fr": "Prise", "de": "Greifen"},
        "description": {"fr": "Saisir une pièce"},
    }


@pytest.mark.parametrize("fmt", ["json", "aasx", "aasx-xml"])
def test_exports_change_only_the_requested_attributes(client, source, fmt):
    form = _form(
        Pick={
            "capability": {
                "displayName": {"de": "Anheben", "en": "Lift"},
                "description": {"en-GB": "Lift one part"},
            }
        },
        Signal={
            "event": {
                "direction": "input",
                "state": "on",
                "messageTopic": "assembly/cell-B",
                "minInterval": "PT0.5S",
                "maxInterval": "",
            }
        },
    )
    result = client.post(f"/api/export/Drive?format={fmt}", json=form)
    assert result.status_code == 200, result.text[:250]
    actual = _read(result.content, fmt)
    event = actual["Signal"]
    assert (event["direction"], event["state"]) == ("input", "on")
    assert event["messageTopic"] == "assembly/cell-B"
    assert event["minInterval"] == "PT0.5S"
    assert "maxInterval" not in event
    assert event["lastUpdate"].startswith("2023-10-04T00:00:00")
    assert event["observed"]["keys"] == [
        {"type": "Submodel", "value": "urn:test:instance"},
        {"type": "SubmodelElementCollection", "value": "Meter"},
    ]
    assert event["messageBroker"]["keys"] == event["observed"]["keys"][:1]
    capability = actual["Pick"]
    assert capability["semanticId"]["keys"][0]["value"] == "urn:test:grasp"
    assert {row["language"]: row["text"] for row in capability["displayName"]} == {
        "fr": "Prise",
        "de": "Anheben",
        "en": "Lift",
    }
    assert {row["language"]: row["text"] for row in capability["description"]} == {
        "fr": "Saisir une pièce",
        "en-GB": "Lift one part",
    }
    comparison = FieldComparison()
    for name in ("Pick", "Signal"):
        comparison.element(
            name, _shapes(source)[name], form["elements"][name], actual[name]
        )
    assert not comparison.issues


def test_clear_is_explicit_unedited_fields_and_legacy_empty_values_survive(source):
    form = _form(
        Pick={"value": "", "capability": {"description": {"fr": ""}}},
        Signal={"value": None, "event": {"messageTopic": "", "minInterval": ""}},
    )
    actual = _read(HydratorService().hydrate_submodel(source, form), "aasx")
    assert "description" not in actual["Pick"]
    assert len(actual["Pick"]["displayName"]) == 2
    assert "messageTopic" not in actual["Signal"]
    assert "minInterval" not in actual["Signal"]
    assert actual["Signal"]["maxInterval"] == "PT30S"
    unchanged = _read(HydratorService().hydrate_submodel(source, _form()), "aasx")
    assert unchanged["Signal"]["messageTopic"] == "line/a"
    assert unchanged["Pick"]["description"][0]["language"] == "fr"


@pytest.mark.parametrize(
    ("name", "changes"),
    [
        ("Meter", {"event": {"state": "on"}}),
        ("Pick", {"event": {"state": "on"}}),
        ("Signal", {"capability": {"displayName": {"en": "Lift"}}}),
        ("Signal", {"value": "off"}),
        ("Signal", {"event": "on"}),
        ("Signal", {"event": {"state": True}}),
        ("Signal", {"event": {"direction": "incoming"}}),
        ("Signal", {"event": {"direction": "input"}}),
        ("Signal", {"event": {"direction": "input", "maxInterval": "PT1M"}}),
        ("Signal", {"event": {"minInterval": "PT31S"}}),
        ("Signal", {"event": {"minInterval": "-PT1S"}}),
        ("Signal", {"event": {"minInterval": "PT0.1234567S"}}),
        ("Signal", {"event": {"minInterval": "P"}}),
        ("Signal", {"event": {"messageTopic": "bad\x00topic"}}),
        ("Signal", {"event": {"messageTopic": 123}}),
        ("Signal", {"event": {"messageTopic": "x" * 256}}),
        ("Signal", {"event": {"observed": "urn:test:other"}}),
        ("Signal", {"event": {"messageBroker": "urn:test:other"}}),
        ("Signal", {"event": {"lastUpdate": "2021-01-01T00:00:00Z"}}),
        ("Signal", {"messageTopic": "misplaced"}),
        ("Pick", {"capability": {"definition": {"en": "Not an own label"}}}),
        ("Pick", {"capability": {"displayName": {"en": "a" * 129}}}),
        ("Pick", {"capability": {"description": {"en": "a" * 1024}}}),
        ("Pick", {"capability": {"description": {"bad.tag": "Invalid"}}}),
        ("Pick", {"capability": {"description": {"en": "Lift", "EN": "Put down"}}}),
        ("Pick", {"capability": {"description": {"FR": "case collision"}}}),
        ("Pick", {"capability": {"description": {"fr": None}}}),
        ("Pick", {"capability": {"displayName": "Missing language"}}),
        ("Pick", {"capability": {"description": {"en": "bad\x01text"}}}),
    ],
)
def test_invalid_edits_fail_validation_and_direct_hydration(source, name, changes):
    form = _form(**{name: changes})
    errors, _ = validate_form_data(
        ParserService().parse_aasx_to_ui_schema(source), form
    )
    assert any(err.code == "declaration" and err.field.endswith(name) for err in errors)
    with pytest.raises(ValueError):
        HydratorService().hydrate_submodel(source, form)


def test_locked_declarations_refuse_edits_on_both_paths():
    source = package(locked=True)
    assert _shapes(source)["Pick"]["readOnly"]
    form = _form(Pick={"capability": {"displayName": {"de": "Heben"}}})
    errors, _ = validate_form_data(
        ParserService().parse_aasx_to_ui_schema(source), form
    )
    assert any(err.code == "declaration" for err in errors)
    with pytest.raises(ValueError, match="read.only"):
        HydratorService().hydrate_submodel(source, form)


def test_full_profile_exercises_declarations_and_measures_actual_loss(source):
    shapes = _shapes(source)
    generator = FullProfile("urn:test:profile")
    pick = generator.element(shapes["Pick"], "Pick")
    signal = generator.element(shapes["Signal"], "Signal")
    assert not generator.unsupported
    assert pick["capability"]["displayName"]["en"]
    assert signal["event"]["messageTopic"] != "line/a"
    actual = _read(
        HydratorService().hydrate_submodel(source, _form(Pick=pick, Signal=signal)),
        "aasx",
    )
    comparison = FieldComparison()
    actual["Signal"]["state"] = "changed"
    actual["Pick"]["displayName"] = []
    actual["Pick"]["description"] = []
    for name, request in (("Pick", pick), ("Signal", signal)):
        comparison.element(name, shapes[name], request, actual[name])
    assert set(comparison.issues) == {
        "Pick.displayName",
        "Pick.description",
        "Signal.state",
    }


@pytest.mark.parametrize("fmt", ["json", "aasx", "aasx-xml"])
@pytest.mark.parametrize(
    "change",
    [
        {"Signal": {"event": {"direction": "input"}}},
        {"Signal": {"event": {"lastUpdate": "2022-01-01T00:00:00Z"}}},
        {"Pick": {"capability": {"displayName": {"en": "x" * 129}}}},
    ],
)
def test_invalid_declarations_never_offer_a_download(client, fmt, change):
    result = client.post(f"/api/export/Drive?format={fmt}", json=_form(**change))
    assert result.status_code == 422
    assert "content-disposition" not in result.headers
    assert "declaration" in result.text


@pytest.fixture
def operation_package():
    return _build_aasx([
        model.Operation(
            "Read",
            input_variable=[
                model.Range("Window", int),
                model.Property("Method", str),
                model.Property("Count", int, value=0),
            ],
            output_variable=[
                model.SubmodelElementCollection(
                    "Result", value=[model.Property("Record", str, value="sample")]
                )
            ],
            in_output_variable=[model.Property("Next", bool, value=False)],
        )
    ])


def test_operation_variables_are_elements_before_their_values(operation_package):
    schema = ParserService().parse_aasx_to_ui_schema(operation_package)
    operation, = schema["elements"]
    assert [v["idShort"] for v in operation["inputVariables"]] == ["Window", "Method", "Count"]
    result, = operation["outputVariables"]
    assert result["idShort"] == "Result"
    assert result["elements"][0]["idShort"] == "Record"
    assert operation["inoutputVariables"][0]["idShort"] == "Next"


def test_wrapped_operation_variable_keeps_the_element_and_rejects_an_invalid_wrapper():
    parser = ParserService()
    store = model.DictObjectStore()
    variable = SimpleNamespace(value=model.Property("Method", str))
    assert parser._operation_variable_schema(variable, store, None)["idShort"] == "Method"
    assert parser._operation_variable_schema(SimpleNamespace(value=False), store, None) is None


@pytest.mark.parametrize(
    "change",
    [
        {"inputVariables": []},
        {"outputVariables": [{"value": {"idShort": "Overwrite"}}]},
        {"inoutputVariables": None},
        {"inOutputVariables": []},
        {"value": False},
    ],
)
def test_operation_variable_edits_cannot_disappear(operation_package, change, monkeypatch):
    form = {"metadata": {"submodelId": "urn:test:read"}, "elements": {"Read": change}}
    errors, _ = validate_form_data(
        ParserService().parse_aasx_to_ui_schema(operation_package), form
    )
    assert any(err.code == "declaration" and err.field.endswith("Read") for err in errors)
    with pytest.raises(ValueError, match="operation|Operation"):
        HydratorService().hydrate_submodel(operation_package, form)

    class Source:
        async def fetch_template_aasx(self, path):
            return operation_package

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Source)
    response = TestClient(app).post("/api/export/Release?format=aasx", json=form)
    assert response.status_code == 422
    assert "content-disposition" not in response.headers


@pytest.mark.parametrize("fmt", ["json-3.1", "aasx-json-3.1", "aasx-xml"])
def test_operation_values_round_trip_without_invoking_them(operation_package, fmt, monkeypatch):
    class Source:
        async def fetch_template_aasx(self, path):
            return operation_package

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Source)
    form = {"metadata": {"submodelId": "urn:test:read"}, "elements": {"Read": {}}}
    response = TestClient(app).post(f"/api/export/Release?format={fmt}", json=form)
    assert response.status_code == 200, response.text[:120]
    encoding = {"json-3.1": "json", "aasx-json-3.1": "aasx"}.get(fmt, fmt)
    result, errors, package = read_output(response.content, encoding)
    assert not errors and (not package or not strict_reopen(package, result))
    operation, = result["submodels"][0]["submodelElements"]
    inputs = [v["value"] for v in operation["inputVariables"]]
    assert [v["idShort"] for v in inputs] == ["Window", "Method", "Count"]
    assert inputs[2]["value"] == "0" and "value" not in inputs[1]
    assert operation["inoutputVariables"][0]["value"]["value"] == "false"
    result = operation["outputVariables"][0]["value"]
    assert result["idShort"] == "Result" and result["value"][0]["value"] == "sample"
