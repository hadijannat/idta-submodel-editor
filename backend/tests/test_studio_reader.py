"""Strict BaSyx read-back must preserve populated IDs and unrelated collections."""

import io
import json
from copy import deepcopy

import pytest
from basyx.aas import model
from basyx.aas.adapter.json import AASToJsonEncoder

from app.services.studio import delivery, reader
from app.services.studio.models import nodes

from .test_studio_published import product


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("invalid", [[], None])
def test_invalid_specific_asset_ids_do_not_reach_independent_reader(fmt, invalid):
    payload = product("02004@2.0.4", fmt)
    entity = next(
        row
        for _, row in nodes(payload["environment"])
        if row.get("modelType") == "Entity"
    )
    entity["specificAssetIds"] = invalid
    report, data = delivery.review(payload, set())
    assert not report["ready"] and data is None
    assert report["reader"]["status"] == "not-tested"
    assert any(
        i["group"] == "model" and i["severity"] == "error" for i in report["issues"]
    )
    assert "specificAssetIds" in entity and entity["specificAssetIds"] == invalid


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("damage", ["missing", "empty", "changed"])
def test_populated_entity_ids_must_survive_independent_read(fmt, damage, monkeypatch):
    payload = product("02011@1.1.4", fmt)
    payload["buyer"]["require"] = ["reader"]
    entity = next(
        row
        for _, row in nodes(payload["environment"])
        if row.get("entityType") == "SelfManagedEntity"
    )
    entity.pop("globalAssetId")
    entity["specificAssetIds"] = [{"name": "PlantTag", "value": "BR-42"}]
    original = deepcopy(payload["environment"])
    accepted, data = delivery.review(payload, set())
    assert accepted["ready"] and accepted["reader"]["modelMatches"] and data
    assert delivery.inspect(data, "aasx")["environment"] == original

    encode = AASToJsonEncoder.default

    def corrupt_readback(encoder, obj):
        value = encode(encoder, obj)
        if isinstance(obj, model.Entity) and obj.specific_asset_id:
            if damage == "missing":
                del value["specificAssetIds"]
            elif damage == "empty":
                value["specificAssetIds"] = []
            else:
                value["specificAssetIds"] = [{"name": "PlantTag", "value": "BR-43"}]
        return value

    monkeypatch.setattr(AASToJsonEncoder, "default", corrupt_readback)
    blocked, data = delivery.review(payload, set())
    assert blocked["roundtrip"] and not blocked["ready"] and data is None
    assert blocked["reader"]["status"] == "different"
    assert "specificAssetIds" in blocked["reader"]["firstDifference"]
    assert any(
        i["group"] == "buyer" and i["severity"] == "error" for i in blocked["issues"]
    )
    assert payload["environment"] == original


@pytest.mark.parametrize(
    ("target", "field"),
    [(model.Entity, "extensions"), (model.AssetInformation, "specificAssetIds")],
)
def test_reader_does_not_ignore_other_empty_collections(monkeypatch, target, field):
    payload = product("02004@2.0.4")
    payload["buyer"]["require"] = ["reader"]
    encode = AASToJsonEncoder.default

    def add_unexpected_list(encoder, obj):
        value = encode(encoder, obj)
        if isinstance(obj, target):
            value[field] = []
        return value

    monkeypatch.setattr(AASToJsonEncoder, "default", add_unexpected_list)
    blocked, data = delivery.review(payload, set())
    assert blocked["roundtrip"] and not blocked["ready"] and data is None
    assert blocked["reader"]["firstDifference"].endswith("." + field)


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_store_text_matches_the_streamed_model_and_is_checked_each_time(
    fmt, monkeypatch
):
    """The same AASX must still be reopened and checked on a repeat request."""
    payload = product("02004@2.0.4", fmt)
    payload["buyer"]["require"] = ["reader"]
    encode = reader.basyx_json.object_store_to_json
    comparisons = []

    def render(store, *, encoder):
        text = encode(store, encoder=encoder)
        previous = io.StringIO()
        reader.basyx_json.write_aas_json_file(previous, store, encoder=encoder)
        comparisons.append(text == previous.getvalue())
        # A second read that includes a duplicate field must fail the strict
        # JSON check even if a permissive decoder would keep the correct value.
        if len(comparisons) == 2:
            return '{"submodels":[],' + text[1:]
        return text

    monkeypatch.setattr(reader.basyx_json, "object_store_to_json", render)
    accepted, data = delivery.review(payload, set())
    assert accepted["ready"] and data
    assert comparisons == [True]
    blocked, data = delivery.review(payload, set())
    assert comparisons == [True, True]
    assert blocked["roundtrip"] and not blocked["ready"] and data is None
    assert blocked["reader"]["status"] == "unreadable"
    assert blocked["reader"]["reason"] == "StudioError"


def test_basyx_diagnostics_are_private_only_while_checking_supplier_bytes(
    monkeypatch, caplog
):
    import logging

    sources = (
        "basyx.aas.adapter.aasx",
        "basyx.aas.adapter.xml.xml_deserialization",
        "basyx.aas.adapter.json.json_deserialization",
    )

    def broken(*args, **kwargs):
        for name in sources:
            logging.getLogger(name).warning("Received %s", "confidential-id")
        logging.getLogger("other.service").warning("Keep unrelated messages")
        raise ValueError("confidential-id")

    with caplog.at_level(logging.WARNING):
        monkeypatch.setattr(reader.aasx, "AASXReader", broken)
        result = reader.independent(b"example", {}, [])
        assert result["status"] == "unreadable" and result["reason"] == "ValueError"
        assert (
            "confidential-id" not in str(result)
            and "confidential-id" not in caplog.text
        )
        assert "Keep unrelated messages" in caplog.text
        for name in sources:
            logging.getLogger(name).warning("Other request")
        assert caplog.messages.count("Other request") == len(sources)


@pytest.mark.parametrize(
    "root", ["assetAdministrationShells", "submodels", "conceptDescriptions"]
)
@pytest.mark.parametrize("changed", [0, 1])
def test_read_back_diagnostic_aligns_descriptions_by_id(root, changed):
    subject = {
        "id": "urn:original",
        "description": [{"language": "en", "text": "Rotor"}],
    }
    other = {"id": "urn:other", "description": [{"language": "en", "text": "Motor"}]}
    rows = [other]
    rows.insert(changed, subject)
    before = {root: deepcopy(rows)}
    actual = {root: list(reversed(deepcopy(rows)))}
    assert reader.source_difference({root: rows}, actual) is None
    actual[root][1 - changed]["description"][0]["text"] = "Bearing"
    observed = deepcopy(actual)
    assert (
        reader.source_difference({root: rows}, actual)
        == f"environment.{root}[{changed}].description[0].text"
    )
    assert {root: rows} == before and actual == observed


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("multilingual", [False, True])
def test_reader_points_to_changed_definition_after_reordering(
    fmt, multilingual, monkeypatch
):
    payload = product("02004@2.0.4", fmt)
    payload["buyer"]["require"] = ["reader"]
    entries = payload["environment"]["conceptDescriptions"]
    for row, text in zip(entries[:2], ("Motor", "Rotor")):
        row["description"] = [{"language": "en", "text": text}]
        if multilingual:
            row["description"].insert(0, {"language": "fr", "text": "Pièce"})
    original = deepcopy(payload)
    report, artifact = delivery.review(payload, set())
    assert report["ready"] and artifact
    render = reader.basyx_json.object_store_to_json

    def change_one(store, *, encoder):
        model = json.loads(render(store, encoder=encoder))
        definitions = model["conceptDescriptions"]
        definitions.reverse()
        changed = next(item for item in definitions if item["id"] == entries[1]["id"])
        changed["description"].reverse()
        target = next(row for row in changed["description"] if row["language"] == "en")
        target["text"] = "Bearing"
        return json.dumps(model)

    monkeypatch.setattr(reader.basyx_json, "object_store_to_json", change_one)
    refused, data = delivery.review(payload, set())
    assert data is None and not refused["ready"] and refused["roundtrip"]
    assert refused["reader"]["status"] == "different"
    index = 1 if multilingual else 0
    expected = f"environment.conceptDescriptions[1].description[{index}].text"
    assert refused["reader"]["firstDifference"] == expected
    assert any(issue["path"] == expected for issue in refused["issues"])
    assert payload == original


@pytest.mark.parametrize(
    "entries",
    [
        None,
        {},
        [None],
        [{}],
        [{"id": ""}],
        [{"id": 123}],
        [{"id": ["urn:x"]}],
        [{"id": "urn:x"}, {"id": "urn:x"}],
    ],
)
def test_ambiguous_collection_cannot_supply_a_match_or_disclose_values(entries):
    data = {"submodels": entries}
    assert reader.source_difference(data, deepcopy(data)) == "environment.submodels"


def test_replaced_identifier_locates_the_absent_supplier_row_without_its_value():
    source = {"submodels": [{"id": "urn:b"}, {"id": "urn:a"}]}
    observed = {"submodels": [{"id": "urn:z"}, {"id": "urn:b"}]}
    assert reader.source_difference(source, observed) == "environment.submodels[1].id"
    assert (
        reader.source_difference(source, {"submodels": []}) == "environment.submodels"
    )
    assert reader.source_difference(source, {}) == "environment.submodels"


def test_case_distinct_concept_identifiers_are_never_combined():
    source = {
        "conceptDescriptions": [
            {"id": "urn:RecycledContent", "idShort": "First"},
            {"id": "urn:recycledContent", "idShort": "Second"},
        ]
    }
    observed = deepcopy(source)
    observed["conceptDescriptions"].reverse()
    assert reader.source_difference(source, observed) is None
    observed["conceptDescriptions"][0]["idShort"] = "First"
    assert reader.source_difference(source, observed) == (
        "environment.conceptDescriptions[1].idShort"
    )


def test_nested_lists_and_references_remain_ordered_after_id_matching():
    keys = [{"type": "Submodel", "value": "a"}, {"type": "Property", "value": "b"}]
    original = {"submodels": [{"id": "urn:s", "semanticId": {"keys": keys}}]}
    actual = deepcopy(original)
    actual["submodels"][0]["semanticId"]["keys"].reverse()
    assert reader.source_difference(original, actual) == (
        "environment.submodels[0].semanticId.keys[0].type"
    )


def test_language_diagnostic_keeps_supplier_order_inside_a_moved_object():
    source = {
        "submodels": [
            {"id": "urn:one"},
            {
                "id": "urn:two",
                "description": [
                    {"language": "fr", "text": "Arbre"},
                    {"language": "en", "text": "Shaft"},
                ],
            },
        ]
    }
    observed = deepcopy(source)
    observed["submodels"].reverse()
    rows = observed["submodels"][0]["description"]
    rows.reverse()
    assert reader.source_difference(source, observed) is None
    rows[0]["text"] = "Changed"
    assert reader.source_difference(source, observed) == (
        "environment.submodels[1].description[1].text"
    )
    rows[1]["text"] = "Also changed"
    assert reader.source_difference(source, observed) == (
        "environment.submodels[1].description"
    )


@pytest.mark.parametrize(
    "name", ["isCaseOf", "supplementalSemanticIds", "valueReferencePairs"]
)
def test_unordered_diagnostic_only_names_a_unique_supplier_row(name):
    def entry(value):
        ref = {
            "type": "ExternalReference",
            "keys": [{"type": "GlobalReference", "value": value}],
        }
        return (
            {"value": value, "valueId": ref} if name == "valueReferencePairs" else ref
        )

    rows = [entry("urn:b"), entry("urn:c")]
    before = {"conceptDescriptions": [{"id": "urn:one", name: rows}]}
    after = deepcopy(before)
    other = after["conceptDescriptions"][0][name]
    other.reverse()
    assert reader.source_difference(before, after) is None
    other[0] = entry("urn:a")
    path = f"environment.conceptDescriptions[0].{name}"
    suffix = "value" if name == "valueReferencePairs" else "keys[0].value"
    assert reader.source_difference(before, after) == f"{path}[1].{suffix}"
    rows[1] = deepcopy(rows[0])
    assert reader.source_difference(before, after) == path
