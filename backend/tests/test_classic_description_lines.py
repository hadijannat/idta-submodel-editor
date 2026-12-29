# SPDX-License-Identifier: MPL-2.0
"""Preserve repeated notes in a template description without altering product values."""

import json
from xml.sax.saxutils import escape

import pytest
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from scripts.classic_readback import read_output, strict_reopen

from tests.test_aasx_reader_templates import _environment_xml, _package


def package(fmt, notes):
    if fmt == "json":
        field = {
            "idShort": "Label",
            "modelType": "Property",
            "valueType": "xs:string",
            "description": [{"language": lang, "text": text} for lang, text in notes],
        }
        sm = {
            "id": "urn:test:notes",
            "idShort": "Notes",
            "modelType": "Submodel",
            "kind": "Template",
            "submodelElements": [field],
        }
        return _package(json.dumps({"submodels": [sm]}).encode(), part="aasx/data.json")
    rows = "".join(
        f"<langStringTextType><language>{lang}</language><text>{escape(text)}</text>"
        "</langStringTextType>"
        for lang, text in notes
    )
    return _package(_environment_xml(
        f"<property><idShort>Label</idShort><description>{rows}</description>"
        "<valueType>xs:string</valueType></property>"
    ))


FORM = {"elements": {"Label": {"value": "product value"}}}
NOTES = [("en", "First & second"), ("de", "Eintrag"), ("en", "Third"), ("en", "Third")]
EXPECTED = {"en": "First & second\nThird\nThird", "de": "Eintrag"}


@pytest.mark.parametrize("source", ["json", "xml"])
def test_descriptions_keep_every_source_note_in_order(source):
    schema = ParserService().parse_aasx_to_ui_schema(package(source, NOTES))
    assert schema["elements"][0]["description"] == EXPECTED
    assert not schema.get("incompleteSource")
    notice, = schema["readWarnings"]
    assert "2 additional" in notice and "description" in notice
    assert all(text not in notice for _, text in NOTES)
    assert not validate_form_data(schema, FORM)[0]


@pytest.mark.parametrize("source", ["json", "xml"])
@pytest.mark.parametrize("fmt", ["json", "aasx", "aasx-xml"])
def test_generated_package_preserves_values_and_description_lines(source, fmt):
    from app.services.classic_render import render_model

    data = render_model(HydratorService(), package(source, NOTES), FORM, fmt)
    result, errors, body = read_output(data, fmt)
    assert not errors
    if body is not None:
        assert not strict_reopen(body, result)
    field, = result["submodels"][0]["submodelElements"]
    assert field["value"] == "product value"
    assert len(field["description"]) == 2
    assert {row["language"]: row["text"] for row in field["description"]} == EXPECTED


@pytest.mark.parametrize("fmt", ["json", "xml"])
def test_unique_descriptions_do_not_inherit_previous_notices(fmt):
    parser = ParserService()
    parser.parse_aasx_to_ui_schema(package(fmt, NOTES))
    schema = parser.parse_aasx_to_ui_schema(package(fmt, NOTES[:2]))
    assert schema["elements"][0]["description"] == dict(NOTES[:2])
    assert not schema.get("readWarnings")
    assert not schema.get("incompleteSource")


@pytest.mark.parametrize("fmt", ["json", "xml"])
@pytest.mark.parametrize("notes", [
    [("en", "x" * 511), ("en", "y" * 512)],
    [("en", "sensitive one"), ("EN", "sensitive two")],
])
def test_unrepresentable_notes_block_download_without_logging_text(fmt, notes):
    body = package(fmt, notes)
    schema = ParserService().parse_aasx_to_ui_schema(body)
    assert schema.get("incompleteSource")
    assert "sensitive" not in str(schema["readWarnings"])
    assert "source_incomplete" in {e.code for e in validate_form_data(schema, FORM)[0]}
    with pytest.raises(ValueError, match="Repair the source"):
        HydratorService().hydrate_to_json(body, FORM)


@pytest.mark.parametrize("fmt", ["json", "xml"])
def test_checked_limit_includes_the_separator(fmt):
    notes = [("de", "ü" * 511), ("de", "β" * 511)]
    schema = ParserService().parse_aasx_to_ui_schema(package(fmt, notes))
    assert len(schema["elements"][0]["description"]["de"]) == 1023
    assert not schema.get("incompleteSource")
