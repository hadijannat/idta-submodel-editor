"""Strict BaSyx read-back must preserve populated IDs and unrelated collections."""

import io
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
