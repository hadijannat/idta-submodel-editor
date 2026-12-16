import json
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from basyx.aas import model
from basyx.aas.adapter import aasx as aasx_adapter

from app.errors import APIError, ErrorCode
from app.routers.export import export_submodel
from app.schemas.form_data import SubmodelFormData
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.utils.aasx_reader import SafeAASXReader


def test_apply_metadata_updates_submodel_fields():
    submodel = model.Submodel(
        id_="urn:old-submodel",
        id_short="OldId",
        submodel_element=[],
    )
    hydrator = HydratorService()

    metadata = {
        "idShort": "NewId",
        "submodelId": "urn:new-submodel",
        "administration": {
            "version": "2",
            "revision": "5",
            "templateId": "template-42",
        },
    }

    hydrator._apply_metadata_with_reference_updates(
        model.DictObjectStore([submodel]), submodel, metadata
    )

    assert submodel.id_short == "NewId"
    submodel_id = getattr(submodel, "id_", None) or getattr(submodel, "id", None)
    assert submodel_id == "urn:new-submodel"
    assert submodel.administration is not None
    assert submodel.administration.version == "2"
    assert submodel.administration.revision == "5"
    assert submodel.administration.template_id == "template-42"


def test_metadata_id_change_rewrites_aas_submodel_reference_and_store_index():
    hydrator = HydratorService()
    submodel = model.Submodel(
        id_="urn:old-submodel",
        id_short="OldId",
        submodel_element=[],
    )
    aas = _aas_for_submodel(submodel)
    object_store: model.DictObjectStore[model.Identifiable] = model.DictObjectStore(
        [aas, submodel]
    )

    hydrator._apply_metadata_with_reference_updates(
        object_store,
        submodel,
        {"submodelId": "urn:new-submodel"},
    )

    assert submodel.id == "urn:new-submodel"
    assert object_store.get_item("urn:new-submodel") is submodel
    assert "urn:old-submodel" not in object_store
    assert _aas_submodel_reference_ids(aas) == ["urn:new-submodel"]


def test_metadata_id_change_serializes_to_json_with_updated_aas_reference():
    hydrator = HydratorService()
    aasx_bytes = _create_aasx_from_submodel(
        model.Submodel(
            id_="urn:old-submodel",
            id_short="OldId",
            submodel_element=[],
        )
    )

    payload = json.loads(
        hydrator.hydrate_to_json(
            aasx_bytes,
            {"elements": {}, "metadata": {"submodelId": "urn:new-submodel"}},
        )
    )

    assert payload["submodels"][0]["id"] == "urn:new-submodel"
    assert (
        payload["assetAdministrationShells"][0]["submodels"][0]["keys"][-1]["value"]
        == "urn:new-submodel"
    )


def test_metadata_id_change_serializes_to_aasx_with_updated_aas_reference():
    hydrator = HydratorService()
    aasx_bytes = _create_aasx_from_submodel(
        model.Submodel(
            id_="urn:old-submodel",
            id_short="OldId",
            submodel_element=[],
        )
    )

    hydrated_bytes = hydrator.hydrate_submodel(
        aasx_bytes,
        {"elements": {}, "metadata": {"submodelId": "urn:new-submodel"}},
    )

    object_store: model.DictObjectStore[model.Identifiable] = model.DictObjectStore()
    file_store = aasx_adapter.DictSupplementaryFileContainer()
    with SafeAASXReader(BytesIO(hydrated_bytes)) as reader:
        reader.read_into(object_store, file_store)

    submodels = [obj for obj in object_store if isinstance(obj, model.Submodel)]
    aases = [
        obj for obj in object_store if isinstance(obj, model.AssetAdministrationShell)
    ]
    assert [submodel.id for submodel in submodels] == ["urn:new-submodel"]
    assert _aas_submodel_reference_ids(aases[0]) == ["urn:new-submodel"]


def test_embed_concept_descriptions_creates_external_reference_description():
    hydrator = HydratorService()
    semantic_ref = model.ExternalReference(
        key=(model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:semantic"),)
    )
    prop = model.Property(
        id_short="Temperature",
        value_type=model.datatypes.String,
        value="25",
        semantic_id=semantic_ref,
    )
    submodel = model.Submodel(
        id_="urn:submodel",
        id_short="TestSubmodel",
        submodel_element=[prop],
    )
    object_store: model.DictObjectStore[model.Identifiable] = model.DictObjectStore(
        [submodel]
    )

    hydrator._embed_concept_descriptions(object_store, submodel)

    concept_descriptions = [
        obj for obj in object_store if isinstance(obj, model.ConceptDescription)
    ]
    assert [cd.id for cd in concept_descriptions] == ["urn:semantic"]
    assert concept_descriptions[0].id_short == "Temperature"
    assert concept_descriptions[0].display_name == model.MultiLanguageNameType(
        {"en": "Temperature"}
    )


def test_generated_concept_cannot_reuse_an_existing_product_id():
    shared_id = "urn:owned"
    source = model.Submodel(
        id_=shared_id,
        semantic_id=model.ExternalReference(
            key=(model.Key(model.KeyTypes.GLOBAL_REFERENCE, shared_id),)
        ),
    )
    store = model.DictIdentifiableStore([source])

    with pytest.raises(ValueError, match="semantic identifier"):
        HydratorService()._embed_concept_descriptions(store, source)
    assert list(store) == [source]
    assert store.get_item(shared_id) is source


def _aas_for_submodel(submodel: model.Submodel) -> model.AssetAdministrationShell:
    return model.AssetAdministrationShell(
        id_="urn:test-aas",
        id_short="TestAAS",
        asset_information=model.AssetInformation(
            asset_kind=model.AssetKind.INSTANCE,
            global_asset_id="urn:test-asset",
        ),
        submodel={model.ModelReference.from_referable(submodel)},
    )


def _create_aasx_from_submodel(
    submodel: model.Submodel, *extra: model.Identifiable
) -> bytes:
    object_store: model.DictObjectStore[model.Identifiable] = model.DictObjectStore(
        [_aas_for_submodel(submodel), submodel, *extra]
    )
    file_store = aasx_adapter.DictSupplementaryFileContainer()

    buffer = BytesIO()
    with aasx_adapter.AASXWriter(buffer) as writer:
        writer.write_all_aas_objects(
            part_name="/aasx/aas/aas.json",
            objects=object_store,
            file_store=file_store,
            write_json=True,
        )
    return buffer.getvalue()


def _aas_submodel_reference_ids(aas: model.AssetAdministrationShell) -> list[str]:
    return sorted(
        ref.key[-1].value for ref in aas.submodel or () if getattr(ref, "key", None)
    )


@pytest.mark.parametrize("occupied", ["urn:other", "urn:test-aas", "urn:concept"])
def test_metadata_collision_preserves_original_package(occupied):
    original = model.Submodel(id_="urn:original", id_short="Original")
    shell = _aas_for_submodel(original)
    store = model.DictObjectStore(
        [
            shell,
            original,
            model.Submodel(id_="urn:other"),
            model.ConceptDescription(id_="urn:concept"),
        ]
    )
    owner = store.get_item(occupied)
    refs = shell.submodel

    with pytest.raises(ValueError, match="already in use"):
        HydratorService()._apply_metadata_with_reference_updates(
            store,
            original,
            {"submodelId": f" {occupied} ", "idShort": "Renamed"},
        )

    assert store.get_item(occupied) is owner
    assert store.get_item("urn:original") is original
    assert original.id == "urn:original"
    assert original.id_short == "Original"
    assert shell.submodel is refs
    assert _aas_submodel_reference_ids(shell) == ["urn:original"]


@pytest.mark.parametrize("requested", [None, "urn:missing", "urn:new"])
def test_dangling_reference_rejected_before_metadata_changes(requested):
    original = model.Submodel(id_="urn:original", id_short="Original")
    shell = _aas_for_submodel(original)
    shell.submodel.add(
        model.ModelReference.from_referable(model.Submodel(id_="urn:missing"))
    )
    store = model.DictObjectStore([shell, original])
    metadata = {"submodelId": requested, "idShort": "Renamed"} if requested else None

    with pytest.raises(ValueError, match="missing submodel"):
        HydratorService()._apply_metadata_with_reference_updates(
            store, original, metadata
        )

    assert store.get_item("urn:original") is original
    assert original.id == "urn:original"
    assert original.id_short == "Original"
    assert _aas_submodel_reference_ids(shell) == ["urn:missing", "urn:original"]


def test_generated_instance_id_updates_all_shells_and_preserves_other_links():
    source = model.Submodel(id_="urn:source", kind=model.ModellingKind.TEMPLATE)
    other = model.Submodel(id_="urn:other")
    first = _aas_for_submodel(source)
    second = _aas_for_submodel(source)
    second.id = "urn:second"
    semantic = model.ExternalReference(
        key=(model.Key(model.KeyTypes.GLOBAL_REFERENCE, "urn:meaning"),)
    )
    first.submodel = {
        model.ModelReference(
            key=(model.Key(model.KeyTypes.SUBMODEL, source.id),),
            type_=model.Submodel,
            referred_semantic_id=semantic,
        ),
        model.ModelReference.from_referable(other),
    }
    store = model.DictObjectStore([first, second, source, other])

    HydratorService()._finalize_instance(store, source, source.id)

    assert source.id.startswith("urn:uuid:")
    assert source.administration.template_id == "urn:source"
    assert store.get_item(source.id) is source
    assert "urn:source" not in store
    assert _aas_submodel_reference_ids(first) == ["urn:other", source.id]
    assert _aas_submodel_reference_ids(second) == [source.id]
    updated = next(ref for ref in first.submodel if ref.key[-1].value == source.id)
    assert updated.referred_semantic_id == semantic
    assert store.get_item(other.id) is other


def test_only_local_model_links_are_updated_across_submodels():
    source = model.Submodel(id_="urn:source")
    semantic = model.ExternalReference(
        key=(model.Key(model.KeyTypes.GLOBAL_REFERENCE, source.id),)
    )
    local = model.ModelReference(
        key=(model.Key(model.KeyTypes.SUBMODEL, source.id),),
        type_=model.Submodel,
        referred_semantic_id=semantic,
    )
    unrelated = model.ModelReference.from_referable(model.Submodel(id_="urn:other"))
    nested = model.SubmodelElementCollection(
        id_short="Links",
        value=[
            model.ReferenceElement(id_short="Local", value=local, semantic_id=semantic),
            model.ReferenceElement(id_short="External", value=semantic),
            model.ReferenceElement(id_short="Other", value=unrelated),
        ],
    )
    other = model.Submodel(id_="urn:other", submodel_element=[nested])
    store = model.DictIdentifiableStore([source, other])
    HydratorService()._apply_metadata_with_reference_updates(
        store, source, {"submodelId": "urn:instance"}
    )
    changed = nested.get_referable("Local")
    assert changed.value.resolve(store) is source
    assert changed.value.referred_semantic_id is semantic
    assert changed.semantic_id is semantic
    assert nested.get_referable("External").value is semantic
    assert nested.get_referable("Other").value is unrelated


def test_form_and_export_target_the_same_referenced_submodel():
    source = model.Submodel(id_="urn:referenced", id_short="Source")
    decoy = model.Submodel(id_="urn:SubmodelTemplate:decoy", id_short="Decoy")
    concept = model.ConceptDescription(
        id_="urn:concept",
        id_short="Preserved",
        display_name=model.MultiLanguageNameType({"de": "Förderhöhe"}),
    )
    template = _create_aasx_from_submodel(source, decoy, concept)

    schema = ParserService().parse_aasx_to_ui_schema(template)
    assert schema["submodelId"] == source.id
    assert schema["idShort"] == "Source"
    assert any("2 submodels" in warning for warning in schema["readWarnings"])

    form = {"metadata": {"submodelId": "urn:instance", "idShort": "Instance"}}
    hydrator = HydratorService()
    exported = hydrator.hydrate_submodel(template, form)
    store = model.DictObjectStore()
    with SafeAASXReader(BytesIO(exported)) as reader:
        reader.read_into(store, aasx_adapter.DictSupplementaryFileContainer())
    assert store.get_item("urn:instance").id_short == "Instance"
    assert _aas_submodel_reference_ids(store.get_item("urn:test-aas")) == [
        "urn:instance"
    ]
    assert store.get_item(decoy.id).id_short == "Decoy"
    assert store.get_item(concept.id).display_name == concept.display_name
    assert source.id not in store
    assert json.loads(hydrator.serialize_stores_to_json(store)) == json.loads(
        hydrator.hydrate_to_json(template, form)
    )


@pytest.mark.parametrize(
    "keys",
    [
        (model.Key(model.KeyTypes.CONCEPT_DESCRIPTION, "urn:source"),),
        (
            model.Key(model.KeyTypes.SUBMODEL, "urn:missing"),
            model.Key(model.KeyTypes.PROPERTY, "urn:source"),
        ),
    ],
)
def test_shell_link_cannot_masquerade_as_a_submodel_by_its_last_value(keys):
    source = model.Submodel(id_="urn:source")
    shell = _aas_for_submodel(source)
    shell.submodel = {model.ModelReference(key=keys, type_=model.Submodel)}
    store = model.DictObjectStore([shell, source])
    with pytest.raises(ValueError, match="direct submodel reference"):
        HydratorService()._apply_metadata_with_reference_updates(
            store, source, {"submodelId": "urn:instance"}
        )
    assert store.get_item(source.id) is source
    assert source.id == "urn:source"
    assert next(iter(shell.submodel)).key == keys


@pytest.mark.asyncio
@pytest.mark.parametrize("format", ["aasx", "json"])
async def test_export_reports_a_correctable_id_collision(format):
    template = _create_aasx_from_submodel(
        model.Submodel(id_="urn:source", id_short="Source"),
        model.Submodel(id_="urn:other", id_short="Other"),
    )
    fetcher = AsyncMock()
    fetcher.fetch_template_aasx.return_value = template
    with pytest.raises(APIError) as error:
        await export_submodel(
            "Composite",
            SubmodelFormData(elements={}, metadata={"submodelId": "urn:other"}),
            format=format,
            fetcher=fetcher,
            parser=ParserService(),
            hydrator=HydratorService(),
        )
    assert error.value.code == ErrorCode.BAD_REQUEST
    assert "Choose a unique submodel ID" in error.value.message


def test_rejected_store_update_rolls_back_id_and_links(monkeypatch):
    source = model.Submodel(id_="urn:source")
    shell = _aas_for_submodel(source)
    store = model.DictObjectStore([source, shell])
    add = store.add

    def reject_new_id(obj):
        if obj.id == "urn:new":
            raise RuntimeError("store rejected update")
        add(obj)

    monkeypatch.setattr(store, "add", reject_new_id)
    with pytest.raises(RuntimeError, match="store rejected update"):
        HydratorService()._apply_metadata_with_reference_updates(
            store, source, {"submodelId": "urn:new"}
        )
    assert store.get_item("urn:source") is source
    assert source.id == "urn:source"
    assert "urn:new" not in store
    assert _aas_submodel_reference_ids(shell) == ["urn:source"]


def test_late_link_failure_restores_both_relationship_ends_shell_and_index():
    source = model.Submodel(id_="urn:source")
    shell = _aas_for_submodel(source)
    original = model.ModelReference.from_referable(source)

    class RejectSecondLink(model.RelationshipElement):
        def __setattr__(self, name, value):
            if name == "second" and value is not None and value.key[0].value == "urn:new":
                assert self.first.key[0].value == "urn:new"
                assert _aas_submodel_reference_ids(shell) == ["urn:new"]
                raise RuntimeError("rejected second link")
            super().__setattr__(name, value)

    relation = RejectSecondLink(id_short="Links", first=original, second=original)
    other = model.Submodel(id_="urn:other", submodel_element=[relation])
    store = model.DictObjectStore([source, other, shell])
    with pytest.raises(RuntimeError, match="rejected second link"):
        HydratorService()._apply_metadata_with_reference_updates(
            store, source, {"submodelId": "urn:new"}
        )

    assert store.get_item("urn:source") is source
    assert source.id == "urn:source"
    assert "urn:new" not in store
    assert _aas_submodel_reference_ids(shell) == ["urn:source"]
    assert relation.first is original
    assert relation.second is original
