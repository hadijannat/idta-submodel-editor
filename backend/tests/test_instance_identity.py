# SPDX-License-Identifier: MPL-2.0
"""The shell, asset and submodel are three separate business identifiers."""

import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from app.dependencies import get_fetcher
from app.main import app
from app.services.hydrator import HydratorService
from app.services.instance_identity import apply_instance_identity
from app.services.parser import ParserService
from app.services.submodel_identity import set_shell_id
from basyx.aas import model
from fastapi.testclient import TestClient

from tests.test_classic_xml import _environment
from tests.test_export_batch import example, item
from tests.test_hydrator_metadata import _aas_for_submodel
from tests.test_hydrator_supplementary_files import (
    PNG_BYTES,
    THUMBNAIL_BYTES,
    _build_aasx,
    _stored_content,
)


def _identity(n=1):
    return {
        "aasId": f"urn:buyer:aas:{n}",
        "globalAssetId": f"urn:buyer:asset:{n}",
        "submodelId": f"urn:buyer:submodel:{n}",
        "assetKind": "Instance",
    }


@pytest.fixture
def client(monkeypatch):
    class Source:
        async def fetch_template_aasx(self, path):
            assert path == "published/Drive"
            return example()

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Source)
    return TestClient(app)


@pytest.mark.parametrize("kind", ["Instance", "Type", "Role", "NotApplicable"])
@pytest.mark.parametrize("fmt", ["json", "aasx", "aasx-xml"])
def test_identity_is_equal_in_all_supported_encodings(client, fmt, kind):
    form = item()["form_data"]
    identity = {**_identity(), "assetKind": kind}
    form["metadata"] = identity
    checks = client.post("/api/editor/validate/Drive", json=form).json()
    assert checks["valid"], checks
    response = client.post(f"/api/export/Drive?format={fmt}", json=form)
    assert response.status_code == 200, response.text[:260]
    if fmt == "json":
        data = response.json()
    elif fmt == "aasx-xml":
        data = _environment(response.content)
    else:
        with ZipFile(BytesIO(response.content)) as archive:
            data = json.loads(archive.read("aasx/data.json"))
    (shell,) = data["assetAdministrationShells"]
    (submodel,) = data["submodels"]
    assert shell["id"] == identity["aasId"]
    assert shell["assetInformation"]["globalAssetId"] == identity["globalAssetId"]
    assert shell["assetInformation"]["assetKind"] == kind
    assert shell["submodels"][0]["keys"][0]["value"] == identity["submodelId"]
    assert submodel["id"] == identity["submodelId"]
    assert submodel.get("kind", "Instance") == "Instance"
    assert submodel["administration"]["templateId"] == "urn:test:part"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("aasId", ""),
        ("aasId", []),
        ("globalAssetId", None),
        ("globalAssetId", 1),
        ("globalAssetId", "a" * 2049),
        ("submodelId", "urn:buyer:aas:1"),
        ("submodelId", "urn:test:part"),
        ("aasId", "urn:test:template-asset"),
        ("globalAssetId", "urn:test:template-shell"),
        ("aasId", "urn:test:part"),
        ("aasId", "urn:a\nurn:b"),
        ("globalAssetId", " urn:buyer:asset:1"),
        ("assetKind", "inst"),
        ("assetKind", ["Type"]),
    ],
)
def test_invalid_or_reused_identifier_is_rejected_consistently(client, field, value):
    form = item()["form_data"]
    form["metadata"] = {**_identity(), field: value}
    checks = client.post("/api/editor/validate/Drive", json=form).json()
    assert not checks["valid"]
    assert checks["errors"][0]["code"] == "identity"
    assert client.post("/api/export/Drive", json=form).status_code == 422
    batch = client.post("/api/export/batch", json=[item(), item(form_data=form)])
    assert batch.status_code == 422 and batch.json()["detail"]["row"] == 2


def test_partial_metadata_does_not_fall_back_to_legacy_export(client):
    form = item()["form_data"]
    form["metadata"]["aasId"] = "urn:new"
    assert client.post("/api/export/Drive", json=form).status_code == 422


def test_no_owner_only_in_an_otherwise_single_model_package():
    objects, files, sm = HydratorService().hydrate_package(
        _build_aasx(with_shell=False), {"metadata": _identity()}
    )
    assert sm.id == _identity()["submodelId"]
    assert objects.get_item(_identity()["aasId"]).submodel == {
        model.ModelReference.from_referable(sm)
    }
    assert [_stored_content(files, path) for path in files] == [PNG_BYTES]


def test_shell_references_and_thumbnail_survive_while_semantic_ids_are_external():
    objects, files, sm = HydratorService().hydrate_package(
        _build_aasx(), {"metadata": _identity()}
    )
    shell = objects.get_item(_identity()["aasId"])
    assert (
        _stored_content(files, shell.asset_information.default_thumbnail.path)
        == THUMBNAIL_BYTES
    )
    old = model.ModelReference.from_referable(shell)
    second = model.AssetAdministrationShell(
        id_="urn:second",
        asset_information=model.AssetInformation(
            asset_kind=model.AssetKind.INSTANCE, global_asset_id="urn:second:asset"
        ),
        derived_from=old,
    )
    objects.add(second)
    link = model.ReferenceElement(id_short="LocalRoot", value=old)
    semantic = model.ExternalReference(
        (model.Key(model.KeyTypes.GLOBAL_REFERENCE, shell.id),)
    )
    link.semantic_id = semantic
    sm.submodel_element.add(link)
    sm.extension.add(model.Extension(name="Original", refers_to={old}))
    set_shell_id(objects, shell, "urn:changed")
    assert _identity()["aasId"] not in objects
    assert objects.get_item("urn:changed") is shell
    changed = model.ModelReference.from_referable(shell)
    assert link.value == changed
    assert second.derived_from == changed
    assert next(iter(sm.extension)).refers_to == {changed}
    assert link.semantic_id == semantic
    assert link.semantic_id.key[0].value == _identity()["aasId"]
    assert second.id == "urn:second"


def test_reject_ambiguous_owner_and_preserve_unrelated_shell():
    sm = model.Submodel(id_="urn:part")
    owner = _aas_for_submodel(sm)
    other = model.AssetAdministrationShell(
        id_="urn:other",
        asset_information=model.AssetInformation(
            asset_kind=model.AssetKind.INSTANCE, global_asset_id="urn:other:asset"
        ),
        submodel={model.ModelReference.from_referable(sm)},
    )
    store = model.DictIdentifiableStore([other, owner, sm])
    original = owner.id
    with pytest.raises(ValueError, match="exactly one"):
        apply_instance_identity(store, sm, _identity())
    assert owner.id == original
    other.submodel.clear()
    with pytest.raises(ValueError, match="differ"):
        apply_instance_identity(store, sm, {**_identity(), "aasId": "urn:other:asset"})
    apply_instance_identity(store, sm, _identity())
    assert owner.id == _identity()["aasId"]
    assert other.id == "urn:other"


def test_existing_secondary_identifier_needs_explicit_review():
    sm = model.Submodel(id_="urn:part")
    owner = _aas_for_submodel(sm)
    specific = model.SpecificAssetId(name="publisher", value="catalogue")
    owner.asset_information.specific_asset_id.append(specific)
    store = model.DictIdentifiableStore([owner, sm])
    for approval in (False, None, "true", 1):
        with pytest.raises(ValueError, match="specific asset IDs"):
            apply_instance_identity(
                store, sm, {**_identity(), "confirmSpecificAssetIds": approval}
            )
    apply_instance_identity(store, sm, {**_identity(), "confirmSpecificAssetIds": True})
    assert specific in owner.asset_information.specific_asset_id


def test_template_mode_is_explicit(monkeypatch):
    assert ParserService().parse_aasx_to_ui_schema(example())["instanceIdentity"]
    monkeypatch.setattr(
        "app.services.parser.get_settings",
        lambda: type("S", (), {"export_submodel_kind": "template"})(),
    )
    assert not ParserService().parse_aasx_to_ui_schema(example())["instanceIdentity"]
    with pytest.raises(ValueError, match="instance export mode"):
        HydratorService().hydrate_submodel(
            example(), {"metadata": _identity()}, "template"
        )


@pytest.mark.parametrize("value", [" urn:free", "urn:free ", "urn:bad\nline", " "])
def test_submodel_only_rename_never_silently_trims_the_request(client, value):
    form = item()["form_data"]
    form["metadata"] = {"submodelId": value}
    checks = client.post("/api/editor/validate/Drive", json=form).json()
    assert not checks["valid"]
    assert any(
        entry["field"] == "metadata.submodelId" and entry["code"] == "identity"
        for entry in checks["errors"]
    )
    reply = client.post("/api/export/Drive", json=form)
    assert reply.status_code == 422
    assert "content-disposition" not in reply.headers


@pytest.mark.parametrize("value", ["urn:reserved ", "urn:reserved", " urn:reserved"])
def test_submodel_rename_keeps_padded_concept_id_and_original_links(value):
    sm = model.Submodel(id_="urn:original", id_short="Before")
    shell = _aas_for_submodel(sm)
    concept = model.ConceptDescription(id_="urn:reserved ")
    store = model.DictObjectStore([sm, shell, concept])
    with pytest.raises(ValueError, match="already in use"):
        HydratorService()._apply_metadata_with_reference_updates(
            store, sm, {"submodelId": value, "idShort": "After"}
        )
    assert store.get_item("urn:reserved ") is concept
    assert store.get_item("urn:original") is sm
    assert sm.id_short == "Before"
    assert [ref.key[0].value for ref in shell.submodel] == ["urn:original"]


def test_repeating_the_padded_source_id_preserves_its_exact_spelling():
    sm = model.Submodel(id_="urn:source ")
    shell = _aas_for_submodel(sm)
    store = model.DictObjectStore([sm, shell])
    HydratorService()._apply_metadata_with_reference_updates(
        store, sm, {"submodelId": "urn:source ", "idShort": "Reviewed"}
    )
    assert store.get_item("urn:source ") is sm
    assert sm.id == "urn:source "
    assert sm.id_short == "Reviewed"
    assert [ref.key[0].value for ref in shell.submodel] == ["urn:source "]


@pytest.mark.parametrize("key", ["aasId", "globalAssetId", "submodelId"])
def test_new_identity_cannot_reuse_a_padded_source_identifier(key):
    sm = model.Submodel(id_="urn:original")
    shell = _aas_for_submodel(sm)
    concept = model.ConceptDescription(id_="urn:reserved ")
    store = model.DictObjectStore([sm, shell, concept])
    with pytest.raises(ValueError, match="already present"):
        apply_instance_identity(store, sm, {**_identity(), key: "urn:reserved"})
    assert store.get_item("urn:test-aas") is shell
    assert store.get_item("urn:reserved ") is concept
    assert shell.asset_information.global_asset_id == "urn:test-asset"


def test_invalid_rename_leaves_an_unoccupied_id_untouched():
    sm = model.Submodel(id_="urn:original")
    shell = _aas_for_submodel(sm)
    store = model.DictObjectStore([sm, shell])
    with pytest.raises(ValueError, match="outer spaces"):
        HydratorService()._apply_metadata_with_reference_updates(
            store, sm, {"submodelId": "urn:fresh "}
        )
    assert store.get_item("urn:original") is sm
    assert [ref.key[0].value for ref in shell.submodel] == ["urn:original"]


def test_explicit_correction_to_own_id_rewrites_the_owner_link():
    sm = model.Submodel(id_="urn:source ")
    shell = _aas_for_submodel(sm)
    store = model.DictObjectStore([sm, shell])
    HydratorService()._apply_metadata_with_reference_updates(
        store, sm, {"submodelId": "urn:source"}
    )
    assert store.get_item("urn:source") is sm
    assert [ref.key[0].value for ref in shell.submodel] == ["urn:source"]
