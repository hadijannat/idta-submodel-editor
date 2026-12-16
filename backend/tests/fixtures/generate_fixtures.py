"""
Generate AASX/JSON fixtures for CI conformance checks.

Requires:
- SECRET_KEY env var (min 32 chars)
- Network access to GitHub templates repo
- aas_test_engines installed on PATH
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
from io import BytesIO
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from typing import Any, NamedTuple
from zipfile import ZipFile

from aas_core3 import types as aas30, xmlization as xml30
from basyx.aas import model
from basyx.aas.adapter import aasx as aasx_adapter, json as aas_json

from app.services.fetcher import TemplateFetcherService
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.studio.package import pack
from app.utils.aasx_reader import SafeAASXReader

OUTPUT_DIR = Path(__file__).resolve().parent
OUTPUT_AASX = OUTPUT_DIR / "aasx"
OUTPUT_JSON = OUTPUT_DIR / "json"
NAMEPLATE_IMAGES = OUTPUT_DIR.parents[2] / "e2e-fixtures" / "nameplate-v4"
SVG_MEDIA_TYPE = "image/svg+xml"


# ---------------------------
# Helpers for hydration data
# ---------------------------

def parse_cardinality(cardinality: str | None) -> tuple[int, int | None]:
    if not cardinality:
        return 1, 1
    value = str(cardinality).strip()
    if not value:
        return 1, 1
    mapping = {
        "ZeroToOne": "[0..1]",
        "ZeroToMany": "[0..*]",
        "OneToMany": "[1..*]",
        "One": "[1]",
        "Zero": "[0]",
    }
    if value in mapping:
        value = mapping[value]
    if ".." in value and not value.startswith("["):
        value = f"[{value}]"
    if value.isdigit():
        value = f"[{value}]"
    match = re.match(r"^\[(\d+)(?:\.\.(\d+|\*))?\]$", value)
    if not match:
        return 1, 1
    min_items = int(match.group(1))
    max_group = match.group(2)
    if max_group is None:
        return min_items, min_items
    if max_group == "*":
        return min_items, None
    return min_items, int(max_group)


def sample_value(value_type: str | None):
    vt = (value_type or "xs:string").lower()
    if "bool" in vt:
        return True
    if "int" in vt or "integer" in vt:
        return 1
    if any(t in vt for t in ("float", "double", "decimal")):
        return 1.0
    if "datetime" in vt:
        return "2024-01-01T00:00:00"
    if "date" in vt:
        return "2024-01-01"
    if "time" in vt:
        return "00:00:00"
    if "anyuri" in vt or "uri" in vt:
        return "urn:example"
    return "Example"


def build_element(schema: dict):
    model_type = schema.get("modelType")
    min_items, _ = parse_cardinality(schema.get("cardinality"))
    required = min_items >= 1

    if model_type == "SubmodelElementCollection":
        elements = {}
        for child in schema.get("elements", []) or []:
            child_data = build_element(child)
            if child_data is not None:
                elements[child["idShort"]] = child_data
        if required or elements:
            return {"elements": elements}
        return None

    if model_type == "SubmodelElementList":
        item_template = schema.get("itemTemplate")
        items = []
        if min_items >= 1 and item_template:
            item_data = build_element(item_template)
            if item_data is None:
                item_data = {}
            items.append(item_data)
        if required or items:
            return {"items": items}
        return None

    if model_type == "Property":
        if not required:
            return None
        return {"value": sample_value(schema.get("valueType"))}

    if model_type == "MultiLanguageProperty":
        if not required:
            return None
        return {"value": {"en": "Example"}}

    if model_type == "Range":
        if not required:
            return None
        return {"min": 0, "max": 1}

    if model_type == "File":
        if not required:
            return None
        return {"value": "file://example.txt", "contentType": "text/plain"}

    if model_type == "ReferenceElement":
        if not required:
            return None
        return {"value": "https://example.com"}

    if model_type in ("RelationshipElement", "AnnotatedRelationshipElement"):
        if not required:
            return None
        return {"first": "https://example.com/first", "second": "https://example.com/second"}

    if model_type == "Entity":
        statements = {}
        for child in schema.get("statements", []) or []:
            child_data = build_element(child)
            if child_data is not None:
                statements[child["idShort"]] = child_data
        if required or statements:
            return {"statements": statements}
        return None

    if required:
        return {}
    return None


# ---------------------------
# Fixture generators
# ---------------------------


def _value_reference_pair_sort_key(pair: dict[str, Any]) -> tuple[str, tuple[str, ...]]:
    keys = pair.get("valueId", {}).get("keys", [])
    key_values = tuple(
        f"{key.get('type', '')}:{key.get('value', '')}"
        for key in keys
        if isinstance(key, dict)
    )
    return str(pair.get("value", "")), key_values


def normalize_fixture_json(data: Any) -> Any:
    if isinstance(data, dict):
        normalized = {
            key: normalize_fixture_json(value)
            for key, value in data.items()
        }
        pairs = normalized.get("valueReferencePairs")
        if isinstance(pairs, list):
            normalized["valueReferencePairs"] = sorted(
                pairs,
                key=_value_reference_pair_sort_key,
            )
        # BaSyx stores isCaseOf as a set. Keep the keys of each reference
        # in their original order while making repeated refreshes stable.
        references = normalized.get("isCaseOf")
        if isinstance(references, list):
            references.sort(key=lambda ref: json.dumps(ref, sort_keys=True))
        return normalized
    if isinstance(data, list):
        return [normalize_fixture_json(item) for item in data]
    return data


def fixture_bytes(data: dict[str, object], *, sort_keys: bool = False) -> bytes:
    return json.dumps(data, sort_keys=sort_keys, allow_nan=False).encode("utf-8")


def write_json_from_aasx(aasx_bytes: bytes, output_path: Path) -> None:
    object_store: model.DictIdentifiableStore[model.Identifiable] = model.DictIdentifiableStore()
    file_store = aasx_adapter.DictSupplementaryFileContainer()
    with SafeAASXReader(BytesIO(aasx_bytes)) as reader:
        reader.read_into(object_store, file_store)

    json_buffer = BytesIO()
    aas_json.write_aas_json_file(json_buffer, object_store)
    data = normalize_fixture_json(json.loads(json_buffer.getvalue()))
    output_path.write_bytes(fixture_bytes(data))


def required_elements(schema: dict[str, Any]) -> dict[str, Any]:
    elements = {}
    for element in schema.get("elements", []):
        data = build_element(element)
        if data is not None:
            elements[element["idShort"]] = data
    return elements


def save_pair(stem: str, package: bytes, payload: bytes) -> None:
    """Stage both files beside their destinations and roll back a failed second rename."""
    aasx = OUTPUT_AASX / f"{stem}.aasx"
    companion = OUTPUT_JSON / f"{stem}.json"
    with (
        TemporaryDirectory(dir=aasx.parent) as aasx_stage,
        TemporaryDirectory(dir=companion.parent) as json_stage,
    ):
        new_aasx = Path(aasx_stage) / aasx.name
        new_json = Path(json_stage) / companion.name
        new_aasx.write_bytes(package)
        new_json.write_bytes(payload)
        previous = Path(aasx_stage) / "previous.aasx"
        if aasx.exists():
            copy2(aasx, previous)
        new_aasx.replace(aasx)
        try:
            new_json.replace(companion)
        except OSError:
            if previous.exists():
                previous.replace(aasx)
            else:
                aasx.unlink()
            raise


class FilledExample(NamedTuple):
    stem: str
    elements: dict[str, Any]
    images: dict[str, Path] | None = None


def write_filled_pair(
    example: FilledExample, hydrator: HydratorService, aasx_bytes: bytes
) -> None:
    """Write both formats from one instance with a stable example ID."""
    form_data = {
        "elements": example.elements,
        "metadata": {"submodelId": f"urn:example:submodel:{example.stem}"},
    }
    objects, files = hydrator.hydrate_to_stores(aasx_bytes, form_data)
    for part, image in (example.images or {}).items():
        with image.open("rb") as stream:
            if files.add_file(part, stream, SVG_MEDIA_TYPE) != part:
                raise ValueError(f"Nameplate fixture part already exists: {part}")

    package = hydrator.serialize_stores_to_aasx(objects, files)
    standalone = normalize_fixture_json(json.loads(hydrator.serialize_stores_to_json(objects)))
    # Object member order is insignificant, but Python equates True with 1.
    # Compare sorted JSON bytes and keep the original member order on disk.
    output = BytesIO()
    with ZipFile(BytesIO(package)) as source:
        embedded = normalize_fixture_json(json.loads(source.read("aasx/data.json")))
        if fixture_bytes(embedded, sort_keys=True) != fixture_bytes(standalone, sort_keys=True):
            raise ValueError(f"{example.stem} JSON and AASX exports disagree")
        payload = fixture_bytes(standalone)
        with ZipFile(output, "w") as archive:
            for part in source.infolist():
                data = payload if part.filename == "aasx/data.json" else source.read(part)
                archive.writestr(part, data)
    save_pair(example.stem, output.getvalue(), payload)


async def generate_digital_nameplate_filled(
    fetcher: TemplateFetcherService,
    parser: ParserService,
    hydrator: HydratorService,
) -> None:
    template_path = "published/Digital nameplate"
    aasx_bytes = await fetcher.fetch_template_aasx(template_path)
    schema = parser.parse_aasx_to_ui_schema(aasx_bytes)

    elements = required_elements(schema)

    # AAS 3.1 allows empty Files without contentType. Use real examples
    # for the 3.0 checker, which requires contentType even on empty Files.
    images: dict[str, Path] = {}

    def svg_reference(filename: str) -> dict[str, str]:
        part = f"/aasx/files/{filename}"
        images[part] = NAMEPLATE_IMAGES / filename
        return {"value": part, "contentType": SVG_MEDIA_TYPE}

    if schema.get("semanticId") == "https://admin-shell.io/idta/cds/nameplate/4":
        elements["CompanyLogo"] = svg_reference("company-logo.svg")
        elements["Markings"] = {
            "items": [
                {
                    "elements": {
                        "TypeOfConformityRegulation": {"value": "Test marking"},
                        "MarkingFile": svg_reference("test-marking.svg"),
                    }
                }
            ]
        }

    example = FilledExample("digital-nameplate-filled", elements, images)
    write_filled_pair(example, hydrator, aasx_bytes)


async def generate_ai_dataset_template(fetcher: TemplateFetcherService) -> None:
    template_path = "published/Artificial Intelligence Dataset"
    aasx_bytes = await fetcher.fetch_template_aasx(template_path)

    aasx_path = OUTPUT_AASX / "artificial-intelligence-dataset-template.aasx"
    aasx_path.write_bytes(aasx_bytes)

    json_path = OUTPUT_JSON / "artificial-intelligence-dataset-template.json"
    write_json_from_aasx(aasx_bytes, json_path)


async def generate_carbon_footprint_filled(
    fetcher: TemplateFetcherService,
    parser: ParserService,
    hydrator: HydratorService,
) -> None:
    template_path = "published/Carbon Footprint"
    aasx_bytes = await fetcher.fetch_template_aasx(template_path)
    schema = parser.parse_aasx_to_ui_schema(aasx_bytes)

    example = FilledExample("carbon-footprint-filled", required_elements(schema))
    write_filled_pair(example, hydrator, aasx_bytes)


async def generate_minimal_example() -> None:
    aasx_path = OUTPUT_AASX / "minimal-example.aasx"
    if aasx_path.exists():
        return

    # This fixture exercises the 3.0 compatibility validator. The default
    # BaSyx writer emits 3.1 XML, so select the 3.0 model and writer together.
    submodel = aas30.Submodel(
        id="urn:example:submodel:1",
        id_short="ExampleSubmodel",
        kind=aas30.ModellingKind.INSTANCE,
        submodel_elements=[
            aas30.Property(
                id_short="ManufacturerName",
                value_type=aas30.DataTypeDefXSD.STRING,
                value="ACME",
            )
        ],
    )
    shell = aas30.AssetAdministrationShell(
        id="urn:example:aas:1",
        id_short="ExampleAAS",
        asset_information=aas30.AssetInformation(
            asset_kind=aas30.AssetKind.INSTANCE, global_asset_id="urn:example:asset:1"
        ),
        submodels=[
            aas30.Reference(
                aas30.ReferenceTypes.MODEL_REFERENCE,
                [aas30.Key(aas30.KeyTypes.SUBMODEL, submodel.id)],
            )
        ],
    )
    env = aas30.Environment(asset_administration_shells=[shell], submodels=[submodel])
    aasx_path.write_bytes(pack(xml30.to_str(env).encode("utf-8"), "xml", []))


def run_conformance_checks() -> None:
    for path in OUTPUT_AASX.glob("*.aasx"):
        subprocess.run(
            ["aas_test_engines", "check_file", "--format", "aasx", str(path)],
            check=True,
        )

    for path in OUTPUT_JSON.glob("*.json"):
        subprocess.run(
            ["aas_test_engines", "check_file", "--format", "json", str(path)],
            check=True,
        )


async def main() -> None:
    OUTPUT_AASX.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.mkdir(parents=True, exist_ok=True)

    fetcher = TemplateFetcherService()
    parser = ParserService()
    hydrator = HydratorService()

    await generate_minimal_example()
    await generate_digital_nameplate_filled(fetcher, parser, hydrator)
    await generate_carbon_footprint_filled(fetcher, parser, hydrator)
    await generate_ai_dataset_template(fetcher)

    run_conformance_checks()


if __name__ == "__main__":
    asyncio.run(main())
