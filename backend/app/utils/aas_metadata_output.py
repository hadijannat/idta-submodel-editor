# SPDX-License-Identifier: MPL-2.0
"""Retain typed zero and false in generated AAS qualifiers and extensions.

BaSyx 2.1 omits these metadata values in both writers. Index the source by
AAS reference path and metadata name, never by serialization order. A lost
or ambiguous target must stop the export. This does not change the store.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from decimal import Decimal
from typing import Any

from basyx.aas import model
from lxml import etree

from app.services.submodel_elements import iterate_all_elements

_AAS = "{https://admin-shell.io/aas/3/1}"
MetadataValues = dict[tuple[tuple[str, ...], str, str], tuple[str, str]]
_MISMATCH = "Could not preserve a zero or false metadata value. Review the source template."


def _owners(objects: Iterable[model.Identifiable]) -> Iterator[model.Referable]:
    for obj in objects:
        yield obj
        if isinstance(obj, model.Submodel):
            yield from iterate_all_elements(obj.submodel_element)


def zero_metadata(objects: Iterable[model.Identifiable]) -> MetadataValues:
    result: MetadataValues = {}
    for owner in _owners(objects):
        for group, key in (("qualifier", "type"), ("extension", "name")):
            for field in getattr(owner, group, ()):
                if not isinstance(field.value, (int, float, Decimal)) or field.value != 0:
                    continue
                path = tuple(k.value for k in model.ModelReference.from_referable(owner).key)
                address = (path, group, getattr(field, key))
                if address in result:
                    raise ValueError(_MISMATCH)
                result[address] = (
                    model.datatypes.XSD_TYPE_NAMES[field.value_type],
                    model.datatypes.xsd_repr(field.value),
                )
    return result


def _text(node: Any, tag: str) -> str | None:
    if isinstance(node, dict):
        return node.get(tag)
    return node.findtext(_AAS + tag)


def _members(node: Any, tag: str) -> Iterable[Any]:
    if isinstance(node, dict):
        children = node.get(tag)
        return children if isinstance(children, list) else ()
    group = node.find(_AAS + tag)
    return group if group is not None else ()


def _elements(node: Any) -> Iterator[tuple[str, Any]]:
    kind = node.get("modelType") if isinstance(node, dict) else node.tag.removeprefix(_AAS)
    if kind in ("SubmodelElementList", "submodelElementList"):
        for i, row in enumerate(_members(node, "value")):
            yield str(i), row
        return
    tags = ["submodelElements", "statements", "annotations"]
    if kind in ("SubmodelElementCollection", "submodelElementCollection"):
        tags.append("value")
    for tag in tags:
        for child in _members(node, tag):
            if name := _text(child, "idShort"):
                yield name, child
    for tag in ("inputVariables", "outputVariables", "inoutputVariables"):
        for variable in _members(node, tag):
            values = [variable["value"]] if isinstance(variable, dict) else _members(variable, "value")
            for child in values:
                if name := _text(child, "idShort"):
                    yield name, child


def retain_metadata(root: Any, expected: MetadataValues) -> None:
    """Restore only the generated model's matching metadata slots."""
    if not expected:
        return
    remaining = expected.copy()

    def visit(node: Any, path: tuple[str, ...]) -> None:
        for group, key in (("qualifier", "type"), ("extension", "name")):
            for field in _members(node, group + "s"):
                address = (path, group, _text(field, key) or "")
                if address not in expected:
                    continue
                if address not in remaining:
                    raise ValueError(_MISMATCH)
                value_type, text = remaining.pop(address)
                if _text(field, "valueType") != value_type or _text(field, "value") not in (None, text):
                    raise ValueError(_MISMATCH)
                if _text(field, "value") is None:
                    if isinstance(field, dict):
                        field["value"] = text
                    else:
                        value = etree.Element(_AAS + "value")
                        value.text = text
                        field.find(_AAS + "valueType").addnext(value)
        for key_name, child in _elements(node):
            visit(child, (*path, key_name))

    for tag in ("assetAdministrationShells", "submodels", "conceptDescriptions"):
        for obj in _members(root, tag):
            visit(obj, (_text(obj, "id") or "",))
    if remaining:
        raise ValueError(_MISMATCH)


def retain_xml_metadata(data: bytes, expected: MetadataValues) -> bytes:
    if not expected:
        return data
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    root = etree.fromstring(data, parser)
    retain_metadata(root, expected)
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)
