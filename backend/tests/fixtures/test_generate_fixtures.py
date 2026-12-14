"""Tests for fixture generation helpers."""

import importlib.util
import json
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock
from xml.etree import ElementTree

import pytest
from aas_test_engines import file as aas_file
from basyx.aas import model
from basyx.aas.adapter import aasx

from app.services.hydrator import HydratorService
from app.services.parser import ParserService

_SPEC = importlib.util.spec_from_file_location(
    "generate_fixtures",
    Path(__file__).with_name("generate_fixtures.py"),
)
assert _SPEC and _SPEC.loader
generate_fixtures = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(generate_fixtures)
normalize_fixture_json = generate_fixtures.normalize_fixture_json


def test_normalize_fixture_json_sorts_value_reference_pairs_recursively():
    data = {
        "outer": [
            {
                "valueReferencePairs": [
                    {
                        "value": "ISO 14044",
                        "valueId": {
                            "keys": [
                                {
                                    "type": "GlobalReference",
                                    "value": "0173-1#07-ABV506#002",
                                }
                            ]
                        },
                    },
                    {
                        "value": "EN 15804",
                        "valueId": {
                            "keys": [
                                {
                                    "type": "GlobalReference",
                                    "value": "0173-1#07-ABU223#002",
                                }
                            ]
                        },
                    },
                ],
            }
        ]
    }

    normalized = normalize_fixture_json(data)

    pairs = normalized["outer"][0]["valueReferencePairs"]
    assert [pair["value"] for pair in pairs] == ["EN 15804", "ISO 14044"]


def test_normalize_is_case_of_preserves_reference_key_order():
    first = {"keys": [{"value": "a"}]}
    second = {"keys": [{"value": "z"}, {"value": "b"}]}
    data = {"conceptDescriptions": [{"isCaseOf": [second, first]}]}

    normalized = normalize_fixture_json(data)

    assert normalized["conceptDescriptions"][0]["isCaseOf"] == [first, second]


@pytest.mark.asyncio
async def test_nameplate_v4_fills_both_empty_files_with_packaged_svgs(tmp_path, monkeypatch):
    """Reproduce the two unpopulated Files in the upstream 4.0 template offline."""
    marking = model.SubmodelElementCollection(
        id_short=None,
        value=[
            model.Property("TypeOfConformityRegulation", model.datatypes.String),
            model.File("MarkingFile"),
        ],
    )
    nameplate = model.Submodel(
        id_="urn:example:nameplate-template",
        id_short="Nameplate",
        kind=model.ModellingKind.TEMPLATE,
        semantic_id=model.ModelReference(
            (model.Key(model.KeyTypes.SUBMODEL, "https://admin-shell.io/idta/cds/nameplate/4"),),
            model.Submodel,
        ),
        submodel_element=[
            model.File("CompanyLogo"),
            model.SubmodelElementList("Markings", model.SubmodelElementCollection, [marking]),
        ],
    )
    template = BytesIO()
    with aasx.AASXWriter(template) as writer:
        writer.write_all_aas_objects(
            "/aasx/data.xml", model.DictIdentifiableStore([nameplate]),
            aasx.DictSupplementaryFileContainer(),
        )
    fetcher = AsyncMock()
    fetcher.fetch_template_aasx.return_value = template.getvalue()
    monkeypatch.setattr(generate_fixtures, "OUTPUT_AASX", tmp_path)
    monkeypatch.setattr(generate_fixtures, "OUTPUT_JSON", tmp_path)
    await generate_fixtures.generate_digital_nameplate_filled(
        fetcher, ParserService(), HydratorService()
    )

    package = tmp_path / "digital-nameplate-filled.aasx"
    result = aas_file.check_aasx_file(BytesIO(package.read_bytes()))
    assert result.ok(), "\n".join(result.to_lines())
    exported = json.loads((tmp_path / "digital-nameplate-filled.json").read_text())
    with zipfile.ZipFile(package) as archive:
        data = json.loads(archive.read("aasx/data.json"))
        assert data["submodels"] == exported["submodels"]
        elements = {e["idShort"]: e for e in data["submodels"][0]["submodelElements"]}
        item = {e["idShort"]: e for e in elements["Markings"]["value"][0]["value"]}
        types = ElementTree.fromstring(archive.read("[Content_Types].xml"))
        relationships = ElementTree.fromstring(archive.read("aasx/_rels/data.json.rels"))
        supplements = {
            rel.get("Target")
            for rel in relationships
            if rel.get("Type") == "http://admin-shell.io/aasx/relationships/aas-suppl"
            and rel.get("TargetMode", "Internal") == "Internal"
        }
        for field, filename in [
            (elements["CompanyLogo"], "company-logo.svg"),
            (item["MarkingFile"], "test-marking.svg"),
        ]:
            path = f"/aasx/files/{filename}"
            assert field["value"] == path
            assert path in supplements
            assert field["contentType"] == "image/svg+xml"
            part = types.find(f"{{*}}Override[@PartName='{path}']")
            assert part is not None and part.get("ContentType") == "image/svg+xml"
            source = generate_fixtures.NAMEPLATE_IMAGES / filename
            assert archive.read(path.lstrip("/")) == source.read_bytes()
