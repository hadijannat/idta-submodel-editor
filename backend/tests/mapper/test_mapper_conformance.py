"""
Mapper conformance tests.

Tests the complete mapper flow (profile → map → export) and validates
the output AASX against expected structure.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fastapi import UploadFile

from app.config import get_settings
from app.schemas.mapper import (
    MappingItem,
    MapperMode,
    MapperRecipe,
    MapperRunRequest,
    MapperSourceColumn,
    MapperSourceProfileRef,
    MapperTargetField,
    MapperTemplateRef,
)
from app.services.fetcher import TemplateFetcherService
from app.services.hydrator import HydratorService
from app.services.mapper import MapperService
from app.services.parser import ParserService

if TYPE_CHECKING:
    pass


FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "mapper"


@pytest.fixture
def mapper_service(monkeypatch) -> MapperService:
    """Create a MapperService for testing."""
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    get_settings.cache_clear()

    return MapperService(
        fetcher=TemplateFetcherService(),
        parser=ParserService(),
        hydrator=HydratorService(),
    )


@pytest.fixture
def nameplate_csv() -> bytes:
    """CSV data that can be mapped to Digital Nameplate template."""
    return b"""ManufacturerName,ManufacturerProductDesignation,YearOfConstruction,SerialNumber
ACME Corp,Industrial Pump Model X,2024,SN-12345
"""


@pytest.mark.asyncio
async def test_mapper_single_row_produces_valid_form_data(mapper_service, nameplate_csv):
    """Test that mapper produces valid form data structure."""
    # Profile the CSV
    file = UploadFile(filename="nameplate.csv", file=io.BytesIO(nameplate_csv))
    profile = await mapper_service.profile(file, sheet=None, header_row=1, sample_rows=10)

    assert len(profile.columns) == 4
    assert profile.columns[0].name_original == "ManufacturerName"

    # Create a simple mapping
    # Note: id_short_path should be just the element name (no .value suffix)
    # The field/language is specified separately in the target
    recipe = MapperRecipe(
        name="test-recipe",
        schema_version="1.0.0",
        template=MapperTemplateRef(name="Digital nameplate", status="published"),
        source_profile=MapperSourceProfileRef(format="csv", header_row=1),
        mode=MapperMode(type="single"),
        mappings=[
            MappingItem(
                source=MapperSourceColumn(column_name="ManufacturerName", column_index=0),
                target=MapperTargetField(
                    id_short_path="ManufacturerName",
                    element_type="MultiLanguageProperty",
                    language="en",
                ),
                required=True,
            ),
            MappingItem(
                source=MapperSourceColumn(
                    column_name="ManufacturerProductDesignation", column_index=1
                ),
                target=MapperTargetField(
                    id_short_path="ManufacturerProductDesignation",
                    element_type="MultiLanguageProperty",
                    language="en",
                ),
                required=True,
            ),
            MappingItem(
                source=MapperSourceColumn(column_name="YearOfConstruction", column_index=2),
                target=MapperTargetField(
                    id_short_path="YearOfConstruction",
                    element_type="Property",
                    value_type="xs:integer",
                ),
                required=True,
            ),
            MappingItem(
                source=MapperSourceColumn(column_name="SerialNumber", column_index=3),
                target=MapperTargetField(
                    id_short_path="SerialNumber",
                    element_type="Property",
                    value_type="xs:string",
                ),
                required=True,
            ),
        ],
    )

    # Run the mapper
    request = MapperRunRequest(
        template_name="Digital nameplate",
        status="published",
        profile_id=profile.profile_id,
        recipe=recipe,
        output_format="form",
        row_index=1,
    )

    result = await mapper_service.run(request)

    # Verify the output structure
    assert result.form_data is not None
    elements = result.form_data.get("elements", {})

    # Check that mapped values are present
    assert "ManufacturerName" in elements
    assert elements["ManufacturerName"]["value"]["en"] == "ACME Corp"

    assert "ManufacturerProductDesignation" in elements
    assert elements["ManufacturerProductDesignation"]["value"]["en"] == "Industrial Pump Model X"

    assert "YearOfConstruction" in elements
    assert elements["YearOfConstruction"]["value"] == 2024  # Converted to int

    assert "SerialNumber" in elements
    assert elements["SerialNumber"]["value"] == "SN-12345"


@pytest.mark.asyncio
async def test_mapper_produces_hydratable_form_data(mapper_service, nameplate_csv):
    """Test that mapper produces form data that can be used with the hydrator.

    This test verifies the mapper output structure is compatible with
    the hydrator's expectations, without requiring full template validation.
    """
    # Profile the CSV
    file = UploadFile(filename="nameplate.csv", file=io.BytesIO(nameplate_csv))
    profile = await mapper_service.profile(file, sheet=None, header_row=1, sample_rows=10)

    # Create mapping with multiple field types
    recipe = MapperRecipe(
        name="test-recipe",
        schema_version="1.0.0",
        template=MapperTemplateRef(name="Digital nameplate", status="published"),
        source_profile=MapperSourceProfileRef(format="csv", header_row=1),
        mode=MapperMode(type="single"),
        mappings=[
            MappingItem(
                source=MapperSourceColumn(column_name="ManufacturerName", column_index=0),
                target=MapperTargetField(
                    id_short_path="ManufacturerName",
                    element_type="MultiLanguageProperty",
                    language="en",
                ),
                required=True,
            ),
            MappingItem(
                source=MapperSourceColumn(column_name="SerialNumber", column_index=3),
                target=MapperTargetField(
                    id_short_path="SerialNumber",
                    element_type="Property",
                    value_type="xs:string",
                ),
                required=True,
            ),
        ],
    )

    # Run the mapper to get form data
    request = MapperRunRequest(
        template_name="Digital nameplate",
        status="published",
        profile_id=profile.profile_id,
        recipe=recipe,
        output_format="form",
        row_index=1,
    )

    result = await mapper_service.run(request)

    # Verify form data structure is correct for hydrator
    assert result.form_data is not None
    assert "elements" in result.form_data
    elements = result.form_data["elements"]

    # MultiLanguageProperty structure
    assert "ManufacturerName" in elements
    assert "value" in elements["ManufacturerName"]
    assert isinstance(elements["ManufacturerName"]["value"], dict)
    assert "en" in elements["ManufacturerName"]["value"]

    # Property structure
    assert "SerialNumber" in elements
    assert "value" in elements["SerialNumber"]

    # The form_data should be JSON-serializable
    import json
    json_str = json.dumps(result.form_data)
    assert len(json_str) > 0


@pytest.mark.asyncio
async def test_mapper_export_passes_conformance(mapper_service, tmp_path, monkeypatch):
    """Export a complete CSV row against the bundled Digital Nameplate 4.0."""
    import csv
    import json
    from zipfile import ZipFile

    from aas_core3_1 import jsonization, verification

    from app.services.conformance import run_conformance_check
    from app.services.validation import validate_form_data
    from scripts.classic_readback import strict_reopen

    source = (
        Path(__file__).resolve().parents[2]
        / "app/services/studio/resources/02006-4.0.aasx"
    ).read_bytes()

    async def fetch(path):
        assert path == "published/Digital nameplate/4.0"
        return source

    monkeypatch.setattr(mapper_service.fetcher, "fetch_template_aasx", fetch)
    marking = "https://supplier.example.invalid/mark.pdf"
    logo = "https://supplier.example.invalid/logo.png"
    # Both value and media type must reach the same file within the same list item.
    fields = [
        (
            "Company",
            "Synthetic supplier",
            "ManufacturerName",
            "MultiLanguageProperty",
            "value",
        ),
        ("Postal", "52062", "AddressInformation.PostalCode", "Property", "value"),
        (
            "City",
            "Aachen",
            "AddressInformation.CityName",
            "MultiLanguageProperty",
            "value",
        ),
        ("Country", "DE", "AddressInformation.CountryCode", "Property", "value"),
        (
            "Regulation",
            "Example regulation",
            "Markings[].TypeOfConformityRegulation",
            "Property",
            "value",
        ),
        ("Certificate", marking, "Markings[].MarkingFile", "File", "value"),
        (
            "Certificate type",
            "application/pdf",
            "Markings[].MarkingFile",
            "File",
            "contentType",
        ),
        ("Logo", logo, "CompanyLogo", "File", "value"),
        ("Logo type", "image/png", "CompanyLogo", "File", "contentType"),
    ]
    text = io.StringIO()
    csv.writer(text).writerows([[row[0] for row in fields], [row[1] for row in fields]])
    profile = await mapper_service.profile(
        UploadFile(filename="complete.csv", file=io.BytesIO(text.getvalue().encode())),
        sheet=None,
        header_row=1,
        sample_rows=5,
    )
    recipe = MapperRecipe(
        name="complete-nameplate",
        template=MapperTemplateRef(
            name="Digital nameplate", status="published", version="4.0"
        ),
        source_profile=MapperSourceProfileRef(format="csv", header_row=1),
        mode=MapperMode(type="single"),
        mappings=[
            MappingItem(
                source=MapperSourceColumn(column_name=column, column_index=index),
                target=MapperTargetField(
                    id_short_path=path,
                    element_type=kind,
                    field=field,
                    language="en" if kind == "MultiLanguageProperty" else None,
                ),
                required=True,
            )
            for index, (column, _, path, kind, field) in enumerate(fields)
        ],
    )
    request = MapperRunRequest(
        template_name="Digital nameplate",
        version="4.0",
        profile_id=profile.profile_id,
        recipe=recipe,
        output_format="aasx",
        row_index=1,
    )
    result = await mapper_service.run(request)
    assert not result.diagnostics
    assert len(result.form_data["elements"]["Markings"]["items"]) == 1
    schema = mapper_service.parser.parse_aasx_to_ui_schema(source)
    errors, _ = validate_form_data(schema, result.form_data)
    assert not errors

    content, _, _ = await mapper_service.export(request)
    with ZipFile(io.BytesIO(content)) as package:
        assert package.testzip() is None
        model = json.loads(package.read("aasx/data.json"))
    environment = jsonization.environment_from_jsonable(model)
    assert not list(verification.verify(environment))
    assert jsonization.to_jsonable(environment) == model
    assert not strict_reopen(content, model)
    (submodel,) = model["submodels"]
    elements = {e["idShort"]: e for e in submodel["submodelElements"]}
    (mark,) = elements["Markings"]["value"]
    by_id = {e["idShort"]: e for e in mark["value"]}
    assert by_id["TypeOfConformityRegulation"]["value"] == "Example regulation"
    assert by_id["MarkingFile"]["value"] == marking
    assert by_id["MarkingFile"]["contentType"] == "application/pdf"
    assert elements["CompanyLogo"]["value"] == logo
    assert elements["CompanyLogo"]["contentType"] == "image/png"

    path = tmp_path / "mapper-output.aasx"
    path.write_bytes(content)
    check = run_conformance_check(path, "aasx")
    assert check.engine_version
    assert check.passed, check.errors


@pytest.mark.asyncio
async def test_mapper_batch_mode_produces_form_data_batch(mapper_service):
    """Test that row-per-submodel mode produces form_data_batch with one item per row."""
    # Create CSV with multiple rows
    csv_data = b"""ManufacturerName,SerialNumber
Company A,SN-001
Company B,SN-002
Company C,SN-003
"""
    file = UploadFile(filename="batch.csv", file=io.BytesIO(csv_data))
    profile = await mapper_service.profile(file, sheet=None, header_row=1, sample_rows=10)

    # Create mapping
    recipe = MapperRecipe(
        name="batch-test",
        schema_version="1.0.0",
        template=MapperTemplateRef(name="Digital nameplate", status="published"),
        source_profile=MapperSourceProfileRef(format="csv", header_row=1),
        mode=MapperMode(type="row-per-submodel"),
        mappings=[
            MappingItem(
                source=MapperSourceColumn(column_name="ManufacturerName", column_index=0),
                target=MapperTargetField(
                    id_short_path="ManufacturerName",
                    element_type="MultiLanguageProperty",
                    language="en",
                ),
                required=True,
            ),
            MappingItem(
                source=MapperSourceColumn(column_name="SerialNumber", column_index=1),
                target=MapperTargetField(
                    id_short_path="SerialNumber",
                    element_type="Property",
                    value_type="xs:string",
                ),
                required=True,
            ),
        ],
    )

    # Run mapper in batch mode to get form_data_batch
    request = MapperRunRequest(
        template_name="Digital nameplate",
        status="published",
        profile_id=profile.profile_id,
        recipe=recipe,
        output_format="form",  # Request form data, not export
    )

    result = await mapper_service.run(request)

    # Should have 3 form_data items (one per CSV row)
    assert result.form_data_batch is not None
    assert len(result.form_data_batch) == 3
    assert result.row_count == 3

    # Verify each form_data has correct structure
    expected_names = ["Company A", "Company B", "Company C"]
    expected_serials = ["SN-001", "SN-002", "SN-003"]

    for i, form_data in enumerate(result.form_data_batch):
        assert "elements" in form_data
        elements = form_data["elements"]

        # Check ManufacturerName (MLP)
        assert "ManufacturerName" in elements
        assert elements["ManufacturerName"]["value"]["en"] == expected_names[i]

        # Check SerialNumber (Property)
        assert "SerialNumber" in elements
        assert elements["SerialNumber"]["value"] == expected_serials[i]
