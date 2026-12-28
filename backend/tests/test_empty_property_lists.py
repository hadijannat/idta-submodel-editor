# SPDX-License-Identifier: MPL-2.0
"""No user data may be guessed or dropped to repair an untyped template list."""

import hashlib
import json

import pytest
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data

from tests.test_aasx_reader_templates import (
    PLAIN_PROPERTY,
    UNREADABLE_PROPERTY,
    _environment_xml,
    _package,
)


def untyped(xml=False, populated=False):
    if xml:
        values = (
            "<value><property><valueType>xs:int</valueType><value>1</value></property></value>"
            if populated
            else ""
        )
        return _package(
            _environment_xml(
                PLAIN_PROPERTY,
                "<submodelElementList><idShort>enum</idShort>"
                "<typeValueListElement>Property</typeValueListElement>"
                f"{values}</submodelElementList>",
            )
        )
    element = {
        "modelType": "SubmodelElementList",
        "idShort": "enum",
        "typeValueListElement": "Property",
    }
    if populated:
        element["value"] = [
            {"modelType": "Property", "valueType": "xs:int", "value": "1"}
        ]
    doc = {
        "submodels": [
            {
                "modelType": "Submodel",
                "id": "urn:test:part",
                "kind": "Template",
                "submodelElements": [
                    {
                        "modelType": "Property",
                        "idShort": "Fine",
                        "valueType": "xs:string",
                    },
                    element,
                ],
            }
        ]
    }
    return _package(json.dumps(doc).encode(), part="aasx/data.json")


@pytest.mark.parametrize("xml", [True, False])
def test_text_requires_approval_tied_to_the_exact_source_and_reopens(xml):
    raw = untyped(xml)
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    assert not schema.get("incompleteSource")
    assert schema["textListProposals"] == {"enum": 1}
    assert [element["idShort"] for element in schema["elements"]] == ["Fine", "enum"]
    form = {
        "elements": {"Fine": {"value": "OK"}, "enum": {"items": [{"value": "0005"}]}}
    }
    for stale in (None, True, "f" * 64):
        form["metadata"] = {"acceptTextListsFor": stale}
        errors, _ = validate_form_data(schema, form)
        assert any(e.code == "list_type" for e in errors)
        with pytest.raises(ValueError, match="empty Property"):
            HydratorService().hydrate_to_json(raw, form)
    form["metadata"] = {"acceptTextListsFor": hashlib.sha256(raw).hexdigest()}
    assert not validate_form_data(schema, form)[0]
    for writer in (True, False):
        data = HydratorService().hydrate_submodel(raw, form, write_json=writer)
        result = ParserService().parse_aasx_to_ui_schema(data)
        assert not result.get("textListProposals")
        assert result["elements"][1]["valueTypeListElement"] == "xs:string"
        assert result["elements"][1]["items"][0]["value"] == "0005"


@pytest.mark.parametrize(
    "raw",
    [
        untyped(True, True),
        untyped(False, True),
        _package(_environment_xml(PLAIN_PROPERTY, UNREADABLE_PROPERTY)),
    ],
)
def test_incomplete_source_remains_inspectable_but_cannot_be_approved(raw):
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    assert not schema.get("textListProposals")
    assert schema["incompleteSource"]
    form = {"metadata": {"acceptTextListsFor": hashlib.sha256(raw).hexdigest()}}
    assert validate_form_data(schema, form)[0][0].code == "source_incomplete"
    with pytest.raises(ValueError, match="unreadable elements"):
        HydratorService().hydrate_submodel(raw, form)
