# SPDX-License-Identifier: MPL-2.0
"""A mapping score alone never authorizes switching an editor to another release."""

import hashlib
from copy import deepcopy
from io import BytesIO

import pytest
from app.dependencies import get_fetcher, get_migration_service
from app.main import app
from app.services.parser import ParserService
from app.services.template_ops.form_projection import project
from app.services.template_ops.migration_check import readback_issues, same_value
from app.services.template_ops.migration_service import MigrationService
from basyx.aas import model
from basyx.aas.adapter import aasx
from fastapi.testclient import TestClient


def element(name, kind="Property", **extra):
    return {"idShort": name, "modelType": kind, **extra}


def test_project_nested_lists_exact_idshort():
    ranges = element("Ranges", "SubmodelElementList", itemTemplate=element("Row", "Range"))
    row = element(
        "Doc",
        "SubmodelElementCollection",
        elements=[
            element("Title"),
            element("File", "File"),
            ranges,
            element("Meta", "SubmodelElementCollection", elements=[], cardinality="[1]"),
        ],
    )
    source = {"elements": [element("Docs", "SubmodelElementList", itemTemplate=row)]}
    target = deepcopy(source)
    form = {
        "metadata": {"submodelId": "urn:test"},
        "elements": {
            "Docs": {
                "items": [
                    {
                        "elements": {
                            "Title": {"value": f"Title {i}"},
                            "File": {
                                "value": f"https://example.org/{i}.pdf",
                                "contentType": "application/pdf",
                            },
                            "Ranges": {
                                "items": [{"min": i * 10 + j, "max": 80 + j} for j in range(2)]
                            },
                            "Meta": {"elements": {}},
                        }
                    }
                    for i in range(2)
                ]
            }
        },
    }
    snap = deepcopy((form, source, target))
    moves, warnings = [], []
    out = project(form, source, target, moves, warnings)
    assert not warnings
    assert out == form
    paths = {m.original_path: m.migrated_path for m in moves}
    for i in range(2):
        for suffix in ("Title", "File", "Meta", "Ranges[0]", "Ranges[1]"):
            path = f"Docs[{i}].{suffix}"
            assert paths[path] == path
    out["elements"]["Docs"]["items"][0]["elements"]["Ranges"]["items"][1]["min"] = 999
    out["metadata"].clear()
    assert (form, source, target) == snap


def test_lists_of_lists_do_not_flatten_or_skip_empty_rows():
    schema = {
        "elements": [
            element(
                "Groups",
                "SubmodelElementList",
                itemTemplate=element("Group", "SubmodelElementList", itemTemplate=element("Value")),
            )
        ]
    }
    form = {
        "elements": {
            "Groups": {"items": [{"items": []}, {"items": [{"value": "A"}, {"value": "B"}]}]}
        }
    }
    moves, warnings = [], []
    assert project(form, schema, schema, moves, warnings) == form
    assert not warnings
    assert moves[-1].migrated_path == "Groups[1][1]"


@pytest.mark.parametrize(
    "change",
    [
        {"semanticId": "urn:different"},
        {"unit": "mm"},
        {"valueType": "xs:string"},
        {"modelType": "Range"},
        {"idShort": "Renamed"},
    ],
)
def test_refuse_new_meaning_or_name_even_with_similar_paths(change):
    original = element("Length", semanticId="urn:length", unit="m", valueType="xs:int")
    moves, warnings = [], []
    out = project(
        {"elements": {"Length": {"value": 7}}},
        {"elements": [original]},
        {"elements": [{**original, **change}]},
        moves,
        warnings,
    )
    assert out == {"elements": {}}
    assert moves[0].migrated_path is None and warnings


def test_reference_must_keep_the_parent_as_well_as_the_terminal_key():
    def reference(parent):
        return element(
            "Ref",
            "ReferenceElement",
            referencePaths={"value": [("SUBMODEL", parent), ("PROPERTY", "Length")]},
        )

    source = {"elements": [reference("old")]}
    target = {"elements": [reference("other")]}
    form = {"elements": {"Ref": {"value": "Length"}}}
    moves, warnings = [], []
    assert project(form, source, source, moves, warnings) == form
    assert not warnings
    assert project(form, source, target, moves, warnings) == {"elements": {}}
    assert "referencePaths" in warnings[0]
    reopened = {"elements": [dict(reference("other"), value="Length")]}
    assert list(readback_issues(form, reopened, target=source)) == ["Ref.referencePaths"]


def test_ambiguous_shape_flags_every_descendant():
    name = element("Name")
    source = {"elements": [element("Bank", "SubmodelElementCollection", elements=[name])]}
    target = {"elements": [element("Bank", "SubmodelElementList", itemTemplate=name)]}
    moves, warnings = [], []
    project(
        {"elements": {"Bank": {"elements": {"Name": {"value": "A"}}}}},
        source,
        target,
        moves,
        warnings,
    )
    assert [m.original_path for m in moves] == ["Bank", "Bank.Name"]
    assert warnings and all(m.migrated_path is None for m in moves)
    moves.clear()
    project(
        {"elements": {"Name": {"value": "A"}}},
        {"elements": [name]},
        {"elements": [name, name]},
        moves,
        warnings,
    )
    assert moves[0].match_reason == "unmapped"


@pytest.mark.parametrize(
    "node", [None, [], {"items": {}}, {"elements": []}, {"items": [], "elements": {}}]
)
def test_reject_malformed_containers(node):
    with pytest.raises(ValueError):
        project({"elements": {"Bad": node}}, {}, {}, [], [])


def test_comparison_checks_row_count_empty_shapes_and_exact_numbers():
    assert same_value("9007199254740993", 9007199254740993, "xs:long")
    assert not same_value("9007199254740993", 9007199254740992, "xs:long")
    assert not same_value(True, 1, "xs:int")
    assert same_value("1.020", "1.02", "xs:decimal")
    assert list(
        readback_issues(
            {"metadata": {"administration": {"version": "", "revision": None}}},
            {"administration": {"version": "2", "revision": "1"}},
        )
    ) == ["metadata.administration.version", "metadata.administration.revision"]
    assert list(readback_issues({"value": None}, {"value": "template default"})) == ["draft.value"]
    assert not same_value("01", "1", "xs:string")
    multilingual = {"modelType": "MultiLanguageProperty", "value": {"de": "Mustermann"}}
    assert not list(readback_issues({"value": {"de": "Mustermann", "en": ""}}, multilingual))
    assert list(readback_issues({"value": {"de": "Mustermann", "en": "Example"}}, multilingual))
    form = {
        "elements": {"List": {"items": [{"value": "a"}, {"value": "b"}]}, "Empty": {"elements": {}}}
    }
    reopened = {"elements": [element("List", "SubmodelElementList", items=[{"value": "b"}])]}
    assert list(readback_issues(form, reopened)) == [
        "List.items (row count)",
        "List[0].value",
        "Empty",
    ]


def package(file: bytes = b"original", identifier: str = "1") -> bytes:
    files = aasx.DictSupplementaryFileContainer()
    path = "/aasx/evidence.txt"
    files.add_file(path, BytesIO(file), "text/plain")
    sm = model.Submodel(
        id_=f"urn:example:template:{identifier}",
        id_short="Example",
        kind=model.ModellingKind.TEMPLATE,
        submodel_element=[
            model.SubmodelElementCollection(id_short="AddressInformation", value=[]),
            model.SubmodelElementList(
                id_short="EUDeclarationOfConformity",
                type_value_list_element=model.Property,
                value_type_list_element=model.datatypes.String,
                value=[model.Property(id_short=None, value_type=model.datatypes.String)],
            ),
            model.File(id_short="Evidence", value=path, content_type="text/plain"),
        ],
    )
    shell = model.AssetAdministrationShell(
        id_="urn:test:aas",
        id_short="ExampleAAS",
        asset_information=model.AssetInformation(
            asset_kind=model.AssetKind.INSTANCE, global_asset_id="urn:test:asset"
        ),
        submodel={model.ModelReference.from_referable(sm)},
    )
    output = BytesIO()
    with aasx.AASXWriter(output) as writer:
        writer.write_all_aas_objects(
            "/aasx/data.json", model.DictObjectStore([sm, shell]), files, write_json=True
        )
    return output.getvalue()


@pytest.fixture
def migration_http(monkeypatch):
    releases = {"published/Guide/1.0": package(), "published/Guide/1.0.1": package(identifier="2")}

    class Fixture:
        async def fetch_template_aasx(self, path):
            if path not in releases:
                raise ValueError("Unknown template")
            return releases[path]

    fetcher = Fixture()
    service = MigrationService(fetcher, ParserService())
    monkeypatch.setitem(app.dependency_overrides, get_migration_service, lambda: service)
    monkeypatch.setitem(app.dependency_overrides, get_fetcher, lambda: fetcher)
    request = {
        "source_template": "Guide",
        "target_template": "Guide",
        "source_sha256": hashlib.sha256(releases["published/Guide/1.0"]).hexdigest(),
        "source_version": "1.0",
        "target_version": "1.0.1",
        "form_data": {
            "metadata": {"submodelId": "urn:example:draft"},
            "elements": {
                "EUDeclarationOfConformity": {"items": [{"value": "EU-A"}, {"value": "EU-B"}]},
                "AddressInformation": {"elements": {}},
                "Evidence": {"value": "/aasx/evidence.txt", "contentType": "text/plain"},
            },
        },
    }
    return TestClient(app), releases, request


URL = "/api/template-ops/migrate-form"


def test_reopen_two_declarations_and_original_attachment(migration_http):
    client, _, request = migration_http
    result = client.post(URL, json=request).json()
    assert result["target_verified"] and result["can_apply"], result["warnings"]
    assert result["migrated_form_data"] == request["form_data"]
    assert result["source_sha256"] != result["target_sha256"]
    exported = client.post("/api/export/Guide?version=1.0.1", json=result["migrated_form_data"])
    assert exported.status_code == 200
    actual = ParserService().parse_aasx_to_ui_schema(exported.content)
    entries = {v["idShort"]: v for v in actual["elements"]}
    assert [v["value"] for v in entries["EUDeclarationOfConformity"]["items"]] == ["EU-A", "EU-B"]
    assert entries["AddressInformation"]["elements"] == []


@pytest.mark.parametrize("fingerprint", [None, "0" * 64])
def test_unpinned_or_stale_editor_only_gets_a_preview(migration_http, fingerprint):
    client, _, request = migration_http
    result = client.post(URL, json={**request, "source_sha256": fingerprint}).json()
    assert result["migration_coverage"] == 1
    assert result["target_verified"] and not result["can_apply"]
    assert result["migrated_form_data"] is None
    assert result["preview_form_data"] == request["form_data"]


def test_only_inherited_template_id_moves_and_instance_stays_stable(migration_http):
    client, _, request = migration_http
    metadata = request["form_data"]["metadata"]
    metadata["administration"] = {"templateId": "urn:example:template:1"}
    result = client.post(URL, json=request).json()
    assert result["can_apply"] and result["updated_template_id"] == "urn:example:template:2"
    assert result["migrated_form_data"]["metadata"]["submodelId"] == "urn:example:draft"
    assert metadata["administration"]["templateId"] == "urn:example:template:1"
    metadata["administration"]["templateId"] = "urn:custom"
    result = client.post(URL, json=request).json()
    assert not result["can_apply"] and not result["updated_template_id"]
    assert result["preview_form_data"]["metadata"]["administration"]["templateId"] == "urn:custom"


def test_changed_file_bytes_block_even_at_full_coverage(migration_http):
    client, releases, request = migration_http
    releases["published/Guide/1.0.1"] = package(b"replacement")
    result = client.post(URL, json=request).json()
    assert result["migration_coverage"] == 1
    assert not result["can_apply"] and not result["target_verified"]
    assert any("supplementary file" in w for w in result["warnings"])


def test_unknown_target_and_malformed_draft_return_typed_errors(migration_http):
    client, _, request = migration_http
    for change in ({"target_version": "42.0"}, {"form_data": {"elements": {"Bad": []}}}):
        resp = client.post(URL, json={**request, **change})
        assert resp.status_code == 422
        assert resp.json()["code"] == "VALIDATION_FAILED"


def test_corrupt_release_is_a_typed_refusal(migration_http):
    client, releases, request = migration_http
    releases["published/Guide/1.0.1"] = b"unreadable"
    response = client.post(URL, json=request)
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_FAILED"


def test_reference_constraint_is_a_validation_error(migration_http, monkeypatch):
    client, _, request = migration_http

    def invalid(*args):
        raise model.AASConstraintViolation(123, "invalid reference")

    monkeypatch.setattr("app.services.hydrator.HydratorService.hydrate_submodel", invalid)
    result = client.post(URL, json=request).json()
    assert not result["can_apply"] and "123" in result["warnings"][0]
    response = client.post("/api/export/Guide?version=1.0.1", json=result["preview_form_data"])
    assert response.status_code == 422
    assert response.json()["detail"] == {"constraint_id": 123}


def test_readback_difference_blocks_apply(migration_http, monkeypatch):
    client, _, request = migration_http
    parse = ParserService.parse_aasx_to_ui_schema

    def changed(self, raw):
        result = parse(self, raw)
        if result["submodelId"] == "urn:example:draft":
            next(e for e in result["elements"] if "items" in e)["items"].reverse()
        return result

    monkeypatch.setattr(ParserService, "parse_aasx_to_ui_schema", changed)
    result = client.post(URL, json=request).json()
    assert not result["can_apply"]
    assert any("EUDeclarationOfConformity[1].value" in warning for warning in result["warnings"])
