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


@pytest.mark.parametrize(
    "stem", ["digital-nameplate-filled", "carbon-footprint-filled"]
)
def test_checked_in_filled_pair_matches_one_stable_instance(stem):
    fixtures = Path(__file__).parent
    companion = (fixtures / "json" / f"{stem}.json").read_bytes()
    with zipfile.ZipFile(fixtures / "aasx" / f"{stem}.aasx") as package:
        assert package.read("aasx/data.json") == companion

    document = json.loads(companion)
    (submodel,) = document["submodels"]
    (shell,) = document["assetAdministrationShells"]
    (reference,) = shell["submodels"]
    assert submodel["id"] == f"urn:example:submodel:{stem}"
    assert reference["keys"][0]["value"] == submodel["id"]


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


def fixture_source(tmp_path, monkeypatch, *objects: model.Identifiable):
    template = BytesIO()
    with aasx.AASXWriter(template) as writer:
        writer.write_all_aas_objects(
            "/aasx/data.xml",
            model.DictIdentifiableStore(objects),
            aasx.DictSupplementaryFileContainer(),
        )
    fetcher = AsyncMock()
    fetcher.fetch_template_aasx.return_value = template.getvalue()
    monkeypatch.setattr(generate_fixtures, "OUTPUT_AASX", tmp_path)
    monkeypatch.setattr(generate_fixtures, "OUTPUT_JSON", tmp_path)
    return fetcher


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
    fetcher = fixture_source(tmp_path, monkeypatch, nameplate)
    await generate_fixtures.generate_digital_nameplate_filled(
        fetcher, ParserService(), HydratorService()
    )

    package = tmp_path / "digital-nameplate-filled.aasx"
    result = aas_file.check_aasx_file(BytesIO(package.read_bytes()))
    assert result.ok(), "\n".join(result.to_lines())
    exported = (tmp_path / "digital-nameplate-filled.json").read_bytes()
    with zipfile.ZipFile(package) as archive:
        assert archive.read("aasx/data.json") == exported
        data = json.loads(exported)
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


@pytest.mark.asyncio
async def test_carbon_footprint_pair_shares_one_stable_identity(tmp_path, monkeypatch):
    footprint = model.Submodel(
        id_="urn:example:footprint-template",
        id_short="CarbonFootprint",
        kind=model.ModellingKind.TEMPLATE,
        submodel_element=[
            model.Property("ProductCarbonFootprint", model.datatypes.String),
            model.Property("CalculationMethod", model.datatypes.String),
            model.Property("Unit", model.datatypes.String),
        ],
    )
    shell = model.AssetAdministrationShell(
        id_="urn:example:asset-shell",
        asset_information=model.AssetInformation(
            asset_kind=model.AssetKind.INSTANCE, global_asset_id="urn:example:asset"
        ),
        submodel={model.ModelReference.from_referable(footprint)},
    )
    concept = model.ConceptDescription(
        id_="urn:example:measure",
        is_case_of=[
            model.ExternalReference((model.Key(model.KeyTypes.GLOBAL_REFERENCE, uri),))
            for uri in ("urn:example:z", "urn:example:a")
        ],
    )
    fetcher = fixture_source(tmp_path, monkeypatch, shell, footprint, concept)
    packages = []
    for _ in range(2):
        await generate_fixtures.generate_carbon_footprint_filled(
            fetcher, ParserService(), HydratorService()
        )
        package = tmp_path / "carbon-footprint-filled.aasx"
        packages.append(package.read_bytes())
        with zipfile.ZipFile(package) as archive:
            embedded = archive.read("aasx/data.json")
        assert embedded == (tmp_path / "carbon-footprint-filled.json").read_bytes()
        exported = json.loads(embedded)
        (description,) = exported["conceptDescriptions"]
        assert [ref["keys"][0]["value"] for ref in description["isCaseOf"]] == [
            "urn:example:a",
            "urn:example:z",
        ]
        (submodel,) = exported["submodels"]
        assert submodel["id"] == "urn:example:submodel:carbon-footprint-filled"
        assert submodel["administration"]["templateId"] == footprint.id
        assert [field["idShort"] for field in submodel["submodelElements"]] == [
            "ProductCarbonFootprint",
            "CalculationMethod",
            "Unit",
        ]
        (link,) = exported["assetAdministrationShells"][0]["submodels"]
        assert link["keys"][0]["value"] == submodel["id"]
    assert packages[0] == packages[1]


@pytest.mark.asyncio
async def test_fixture_pair_rejects_number_instead_of_boolean(tmp_path, monkeypatch):
    example = model.Submodel(
        id_="urn:example:footprint",
        id_short="CarbonFootprint",
        submodel_element=[
            model.SubmodelElementList("Items", model.SubmodelElementCollection, order_relevant=True)
        ],
    )
    fetcher = fixture_source(tmp_path, monkeypatch, example)
    hydrator = HydratorService()
    original = hydrator.serialize_stores_to_json

    def change_type(store):
        data = json.loads(original(store))
        element = data["submodels"][0]["submodelElements"][0]
        assert element["orderRelevant"] is True
        element["orderRelevant"] = 1
        return json.dumps(data)

    monkeypatch.setattr(hydrator, "serialize_stores_to_json", change_type)
    with pytest.raises(ValueError, match="JSON and AASX exports disagree"):
        await generate_fixtures.generate_carbon_footprint_filled(
            fetcher, ParserService(), hydrator
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_fixture_pair_rejects_divergent_serializer_output(tmp_path, monkeypatch):
    footprint = model.Submodel(id_="urn:example:footprint", id_short="CarbonFootprint")
    fetcher = fixture_source(tmp_path, monkeypatch, footprint)
    hydrator = HydratorService()
    monkeypatch.setattr(hydrator, "serialize_stores_to_json", lambda _store: '{"submodels":[]}')
    with pytest.raises(ValueError, match="JSON and AASX exports disagree"):
        await generate_fixtures.generate_carbon_footprint_filled(
            fetcher, ParserService(), hydrator
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_minimal_example_is_compatible_when_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(generate_fixtures, "OUTPUT_AASX", tmp_path)

    await generate_fixtures.generate_minimal_example()

    raw = (tmp_path / "minimal-example.aasx").read_bytes()
    result = aas_file.check_aasx_file(BytesIO(raw))
    assert result.ok(), "\n".join(result.to_lines())
    with zipfile.ZipFile(BytesIO(raw)) as archive:
        root = ElementTree.fromstring(archive.read("aasx/data.xml"))
        assert root.tag == "{https://admin-shell.io/aas/3/0}environment"
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    assert schema["aas"]["submodelRefs"] == [schema["submodelId"]] == ["urn:example:submodel:1"]
    assert schema["idShort"] == "ExampleSubmodel"
    (field,) = schema["elements"]
    assert field["idShort"] == "ManufacturerName"
    assert field["value"] == "ACME"


@pytest.mark.asyncio
async def test_minimal_example_preserves_existing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(generate_fixtures, "OUTPUT_AASX", tmp_path)
    sample = tmp_path / "minimal-example.aasx"
    sample.write_bytes(b"existing sample")

    await generate_fixtures.generate_minimal_example()

    assert sample.read_bytes() == b"existing sample"


@pytest.mark.asyncio
async def test_fixture_pair_accepts_reordered_object_keys(tmp_path, monkeypatch):
    example = model.Submodel(id_="urn:example:footprint", id_short="CarbonFootprint")
    fetcher = fixture_source(tmp_path, monkeypatch, example)
    hydrator = HydratorService()
    original = hydrator.serialize_stores_to_json
    monkeypatch.setattr(
        hydrator,
        "serialize_stores_to_json",
        lambda store: json.dumps(json.loads(original(store)), sort_keys=True),
    )
    await generate_fixtures.generate_carbon_footprint_filled(
        fetcher, ParserService(), hydrator
    )
    with zipfile.ZipFile(tmp_path / "carbon-footprint-filled.aasx") as archive:
        standalone = (tmp_path / "carbon-footprint-filled.json").read_bytes()
        assert archive.read("aasx/data.json") == standalone


@pytest.mark.asyncio
@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("operation", ["write_bytes", "replace"])
async def test_failed_json_write_preserves_previous_pair(tmp_path, monkeypatch, existing, operation):
    example = model.Submodel(id_="urn:example:footprint", id_short="CarbonFootprint")
    fetcher = fixture_source(tmp_path, monkeypatch, example)
    package = tmp_path / "carbon-footprint-filled.aasx"
    companion = package.with_suffix(".json")
    if existing:
        package.write_bytes(b"previous package")
        companion.write_bytes(b"previous JSON")
    original = getattr(Path, operation)

    def fail_json(path, arg):
        if path.name == companion.name:
            raise OSError("cannot write companion")
        return original(path, arg)

    monkeypatch.setattr(Path, operation, fail_json)
    with pytest.raises(OSError, match="cannot write companion"):
        await generate_fixtures.generate_carbon_footprint_filled(
            fetcher, ParserService(), HydratorService()
        )
    if existing:
        assert package.read_bytes() == b"previous package"
        assert companion.read_bytes() == b"previous JSON"
        assert set(tmp_path.iterdir()) == {package, companion}
    else:
        assert not list(tmp_path.iterdir())
