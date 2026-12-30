# SPDX-License-Identifier: MPL-2.0
"""A missing metadata value is different from a typed zero or false."""

from __future__ import annotations

import json
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest
from aas_core3_1 import jsonization, xmlization
from app.services.hydrator import HydratorService
from app.utils.aas_verification import v31
from basyx.aas import model
from basyx.aas.adapter import aasx


def _read(store, fmt):
    writer = HydratorService()
    if fmt == "json":
        return json.loads(writer.serialize_stores_to_json(store))
    data = writer.serialize_stores_to_aasx(
        store, aasx.DictSupplementaryFileContainer(), write_json=fmt == "aasx"
    )
    with ZipFile(BytesIO(data)) as package:
        if fmt == "aasx":
            return json.loads(package.read("aasx/data.json"))
        raw = package.read("aasx/data.xml")
    parsed = xmlization.environment_from_str(raw.decode("utf-8"))
    assert not list(v31.verify(parsed))
    return jsonization.to_jsonable(parsed)


def _values(item, kind):
    key = "type" if kind == "qualifiers" else "name"
    return {entry[key]: entry.get("value") for entry in item[kind]}


def _item(name, kind, value):
    prop = model.Property(name, str, value="unchanged")
    prop.qualifier.add(model.Qualifier("Measured", kind, value=value))
    prop.extension.add(model.Extension("Offset", value_type=kind, value=value))
    return prop


@pytest.mark.parametrize("fmt", ["json", "aasx", "aasx-xml"])
@pytest.mark.parametrize(
    "kind, value", [(bool, False), (int, 0), (float, 0.0), (Decimal, Decimal("0.00"))]
)
def test_preserve_typed_zeroes_separately_from_missing_and_positive_values(fmt, kind, value):
    records = model.SubmodelElementList(
        "History",
        model.Property,
        value_type_list_element=str,
        value=[_item(None, kind, n) for n in (None, value, kind(1))],
    )
    root = model.Submodel("urn:test:history", submodel_element=[records])
    store = model.DictObjectStore([root])
    original = next(iter(records.value[1].qualifier))
    document = _read(store, fmt)
    result = document["submodels"][0]["submodelElements"][0]["value"]
    assert [row["value"] for row in result] == ["unchanged"] * 3
    for field, key in [("qualifiers", "Measured"), ("extensions", "Offset")]:
        assert key in _values(result[0], field)
        assert _values(result[0], field)[key] is None
        assert _values(result[1], field)[key] == model.datatypes.xsd_repr(value)
        assert _values(result[2], field)[key] == model.datatypes.xsd_repr(kind(1))
    assert next(iter(records.value[1].qualifier)) is original
    assert type(original.value) is kind and original.value == value


@pytest.mark.parametrize("fmt", ["json", "aasx", "aasx-xml"])
def test_match_the_exact_owner_in_each_model_and_operation(fmt):
    roots = []
    for key, value in (("assembly", False), ("module", True)):
        operation = model.Operation("Read", input_variable=[_item("Flag", bool, value)])
        branch = model.SubmodelElementCollection("Section", value=[operation])
        root = model.Submodel("urn:test:" + key, submodel_element=[branch])
        root.qualifier.add(model.Qualifier("Enabled", bool, value=value))
        roots.append(root)
    doc = _read(model.DictObjectStore(roots), fmt)
    for root in doc["submodels"]:
        lexical = "false" if root["id"].endswith("assembly") else "true"
        assert _values(root, "qualifiers")["Enabled"] == lexical
        operation = root["submodelElements"][0]["value"][0]
        child = operation["inputVariables"][0]["value"]
        assert _values(child, "qualifiers")["Measured"] == lexical
        assert _values(child, "extensions")["Offset"] == lexical


@pytest.mark.parametrize("damage", ["wrong-name", "wrong-type", "duplicate", "changed"])
def test_unmatched_or_changed_slots_stop_the_export(damage):
    from app.utils.aas_metadata_output import retain_metadata, zero_metadata

    root = model.Submodel("urn:test:metadata")
    root.qualifier.add(model.Qualifier("Enabled", bool, value=False))
    store = model.DictObjectStore([root])
    document = _read(store, "json")
    group = document["submodels"][0]["qualifiers"]
    assert group[0].pop("value") == "false"
    if damage == "wrong-name":
        group[0]["type"] = "Different"
    elif damage == "wrong-type":
        group[0]["valueType"] = "xs:integer"
    elif damage == "duplicate":
        group.append(dict(group[0]))
    else:
        group[0]["value"] = "true"
    with pytest.raises(ValueError, match="metadata"):
        retain_metadata(document, zero_metadata(store))
