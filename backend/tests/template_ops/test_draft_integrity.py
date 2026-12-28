# SPDX-License-Identifier: MPL-2.0
"""A mapping score alone never authorizes switching an editor to another release."""

import base64
import hashlib
from copy import deepcopy
from io import BytesIO

import pytest
from basyx.aas import model
from basyx.aas.adapter import aasx
from fastapi.testclient import TestClient

from app.dependencies import get_fetcher, get_migration_service
from app.main import app
from app.services.parser import ParserService
from app.services.template_ops.form_projection import project
from app.services.template_ops.migration_check import readback_issues, same_value
from app.services.template_ops.migration_service import MigrationService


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


def package(file: bytes = b"original", identifier: str = "1", *, note: bool = False) -> bytes:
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
            *([model.File(id_short="OperatorNote", content_type="text/plain")] if note else []),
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


@pytest.fixture
def migration_with_note(migration_http):
    client, releases, request = migration_http
    releases["published/Guide/1.0"] = package(note=True)
    releases["published/Guide/1.0.1"] = package(identifier="2", note=True)
    request["source_sha256"] = hashlib.sha256(releases["published/Guide/1.0"]).hexdigest()
    return client, releases, request


def selected_note():
    body = b"Pump 402 test sheet"
    return {
        "path": "/aasx/files/operation.txt",
        "sha256": hashlib.sha256(body).hexdigest(),
        "contentType": "text/plain",
        "dataBase64": base64.b64encode(body).decode(),
    }


def test_real_editor_identities_and_selected_file_survive_both_encodings(migration_with_note):
    client, _, request = migration_with_note
    part = selected_note()
    request["attachments"] = [part]
    form = request["form_data"]
    form["elements"]["OperatorNote"] = {"value": part["path"], "contentType": "text/plain"}
    form["metadata"].update(
        aasId="urn:example:shell",
        globalAssetId="urn:example:asset",
        assetKind="Instance",
        idShort="Example",
    )
    items = form["elements"]["EUDeclarationOfConformity"]["items"]
    items[0]["sourceItem"] = 0
    items[1]["sourceItem"] = "new"
    response = client.post(URL, json=request)
    assert response.status_code == 200
    assert part["dataBase64"] not in response.text
    result = response.json()
    assert result["can_apply"] and result["target_verified"], result["warnings"]
    assert result["verified_attachments"] == [
        {key: value for key, value in part.items() if key != "dataBase64"}
    ]
    assert result["migrated_form_data"] == form
    for fmt in ("aasx", "aasx-xml"):
        export = client.post(
            "/api/export/Guide",
            params={"version": "1.0.1", "format": fmt},
            json={**result["migrated_form_data"], "attachments": [part]},
        )
        assert export.status_code == 200, export.text[:200]
        reopened = ParserService().parse_aasx_to_ui_schema(export.content)
        assert not list(readback_issues(form, reopened, target=reopened))
        assert reopened["aas"]["id"] == "urn:example:shell"
        assert reopened["aas"]["assetInformation"]["globalAssetId"] == "urn:example:asset"
        assert reopened["aas"]["submodelRefs"] == ["urn:example:draft"]
        assert part["path"] in reopened["supplementaryFiles"]


@pytest.mark.parametrize("failure", ["omitted", "digest", "media", "duplicate", "unreferenced"])
def test_migration_must_verify_a_selected_attachment(migration_with_note, failure):
    client, _, request = migration_with_note
    part = selected_note()
    request["form_data"]["elements"]["OperatorNote"] = {
        "value": part["path"],
        "contentType": "text/plain",
    }
    request["attachments"] = [part]
    if failure == "omitted":
        request["attachments"] = []
    elif failure == "digest":
        part["sha256"] = "5" * 64
    elif failure == "media":
        part["contentType"] = "application/json"
    elif failure == "duplicate":
        request["attachments"].append(part.copy())
    else:
        del request["form_data"]["elements"]["OperatorNote"]
    response = client.post(URL, json=request)
    assert response.status_code == 200
    assert part["dataBase64"] not in response.text
    result = response.json()
    assert not result["can_apply"] and result["migrated_form_data"] is None
    assert result["verified_attachments"] == [] and result["warnings"]


def test_reject_attachments_in_the_persistable_form(migration_http):
    client, _, request = migration_http
    part = selected_note()
    request["form_data"]["attachments"] = [part]
    response = client.post(URL, json=request)
    assert response.status_code == 422
    assert part["dataBase64"] not in response.text


def test_readback_compares_identity_locations_and_only_retargets_the_typed_root():
    form = {
        "metadata": {
            "aasId": "urn:example:shell",
            "globalAssetId": "urn:example:asset",
            "submodelId": "urn:example:sm",
            "assetKind": "NotApplicable",
        },
        "elements": {"Ref": {"value": "Name"}},
    }
    reference = element(
        "Ref",
        "ReferenceElement",
        referencePaths={"value": [("SUBMODEL", "urn:template"), ("PROPERTY", "Name")]},
        value="Name",
    )
    target = {"submodelId": "urn:template", "elements": [reference]}
    reopened = {
        "aas": {
            "id": "urn:example:shell",
            "assetInformation": {
                "assetKind": "NOT_APPLICABLE",
                "globalAssetId": "urn:example:asset",
            },
            "submodelRefs": ["urn:example:sm"],
        },
        "submodelId": "urn:example:sm",
        "elements": [deepcopy(reference)],
    }
    chain = reopened["elements"][0]["referencePaths"]["value"]
    chain[0] = ("SUBMODEL", "urn:example:sm")
    assert not list(readback_issues(form, reopened, target=target))
    chain[0] = ("SUBMODEL", "urn:another:sm")
    assert list(readback_issues(form, reopened, target=target)) == ["Ref.referencePaths"]
    chain[0] = ("SUBMODEL", "urn:example:sm")
    chain[1] = ("FILE", "Name")
    assert list(readback_issues(form, reopened, target=target)) == ["Ref.referencePaths"]
    chain[1] = ("PROPERTY", "Name")
    reopened["aas"]["id"] = "urn:other:shell"
    reopened["aas"]["submodelRefs"] = ["urn:template"]
    reopened["aas"]["assetInformation"] = {"globalAssetId": "urn:other", "assetKind": "TYPE"}
    assert set(readback_issues(form, reopened, target=target)) == {
        "metadata.aasId",
        "metadata.globalAssetId",
        "metadata.assetKind",
        "metadata.submodelReference",
    }


def test_project_uses_the_selected_list_definition_and_rejects_repeated_origins():
    a, b = element("A", unit="mm"), element("B", unit="m")
    source = {"elements": [element("Sizes", "SubmodelElementList", items=[a, b], itemTemplate=a)]}
    target = deepcopy(source)
    target["elements"][0]["items"][0]["unit"] = "cm"
    form = {"elements": {"Sizes": {"items": [{"sourceItem": 1, "value": "2"}]}}}
    warnings = []
    assert project(form, source, target, [], warnings) == form
    assert not warnings
    items = form["elements"]["Sizes"]["items"]
    items.append({"sourceItem": 0, "value": "5"})
    project(form, source, target, [], warnings)
    assert warnings == ["Sizes[1] could not be migrated (changed unit)."]
    items[-1]["sourceItem"] = 1
    with pytest.raises(ValueError, match="source position"):
        project(form, source, target, [], [])


def test_major_version_requires_review_even_if_export_is_unchanged(migration_http):
    client, releases, request = migration_http
    releases["published/Guide/2.0"] = releases["published/Guide/1.0.1"]
    result = client.post(URL, json={**request, "target_version": "2.0"}).json()
    assert result["target_verified"] and result["migration_coverage"] == 1
    assert not result["can_apply"] and result["migrated_form_data"] is None
    assert "major version" in result["warnings"][0]
    assert result["review"]["groups"] == [{
        "reason": "Release and package checks", "paths": [], "warning_indexes": [0]
    }]
    assert "review" not in client.post(URL, json=request).json()
    assert "review" not in client.post(URL, json={**request, "source_sha256": None}).json()


def test_held_draft_covers_every_unmapped_path_and_warning(migration_http):
    client, _, request = migration_http
    elements = request["form_data"]["elements"]
    elements["Legacy"] = {"elements": {"OldValue": {"value": "confidential"}}}
    elements["Other"] = {"value": "sensitive"}
    result = client.post(URL, json=request).json()
    assert not result["can_apply"]
    groups = result["review"]["groups"]
    assert sorted(i for group in groups for i in group["warning_indexes"]) == list(
        range(len(result["warnings"]))
    )
    assert groups[0]["paths"] == ["Legacy", "Legacy.OldValue", "Other"]
    assert groups[0]["reason"] == "missing or ambiguous path"
    assert all(value not in str(groups) for value in ("confidential", "sensitive"))


def test_hold_binds_values_releases_and_actual_attachment_bytes(migration_with_note):
    client, releases, request = migration_with_note
    part = selected_note()
    request["attachments"] = [part]
    form = request["form_data"]
    form["elements"]["OperatorNote"] = {"value": part["path"], "contentType": "text/plain"}
    form["elements"]["Retired"] = {"value": "private value"}

    def preview():
        response = client.post(URL, json=request)
        assert response.status_code == 200
        result = response.json()
        assert not result["can_apply"] and result["verified_attachments"] == []
        review = result["review"]
        assert review["selected_file_sha256s"] == [part["sha256"]]
        for private in (part["path"], part["dataBase64"], "private value"):
            assert private not in str(review)
        return review["sha256"]

    digests = {preview()}
    assert preview() in digests
    form["elements"]["Retired"]["value"] = "value changed"
    digests.add(preview())
    form["metadata"]["submodelId"] = "urn:example:draft-two"
    digests.add(preview())
    releases["published/Guide/1.0.1"] = package(identifier="different", note=True)
    digests.add(preview())
    # Hold the declared hash fixed while changing the supplied file twice.
    for value in (b"other-file", b"other-size"):
        part["dataBase64"] = base64.b64encode(value).decode()
        digests.add(preview())
    part["path"] = "/aasx/files/operation-2.txt"
    digests.add(preview())
    assert len(digests) == 7
