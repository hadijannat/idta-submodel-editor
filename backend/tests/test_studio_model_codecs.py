# SPDX-License-Identifier: MPL-2.0
"""AAS version and encoding dispatch, and the modules behind ``studio.models``."""

from __future__ import annotations

import ast
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

from app.services.studio import (
    model_checks,
    model_codecs,
    model_data,
    model_sources,
    models,
)
from app.services.studio.model_codecs import (
    ModelError,
    legacy_iec_count,
    model_from_json,
    parse_model,
    serialize,
    verify_model,
)
from app.services.studio.package import pack, unpack
from app.services.studio.product_checks import read_product
from app.services.studio.safety import StudioError

BACKEND = Path(__file__).resolve().parents[1]
STUDIO = BACKEND / "app" / "services" / "studio"
NAMESPACE = {
    "3.0": "https://admin-shell.io/aas/3/0",
    "3.1": "https://admin-shell.io/aas/3/1",
}
UNKNOWN_VERSIONS = ["3.2", "2.0", "3", "", "3.1 ", " 3.0", None, 3.1, ["3.1"]]
UNKNOWN_ENCODINGS = ["aasx-json", "aasx-xml", "aasx", "yaml", "", "XML", "Json", None]
MEDIA_TYPE_HINT = "AAS 3.0 requires a media type here."


def reference(value: str) -> dict:
    return {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": value}],
    }


def environment() -> dict:
    """A shell, a linked submodel, an unlinked submodel and an unused definition."""
    return {
        "assetAdministrationShells": [
            {
                "modelType": "AssetAdministrationShell",
                "id": "urn:example:shell:1",
                "idShort": "Pump",
                "assetInformation": {
                    "assetKind": "Instance",
                    "globalAssetId": "urn:example:asset:1",
                },
                "submodels": [
                    {
                        "type": "ModelReference",
                        "keys": [
                            {"type": "Submodel", "value": "urn:example:submodel:1"}
                        ],
                    }
                ],
            }
        ],
        "submodels": [
            {
                "modelType": "Submodel",
                "id": "urn:example:submodel:1",
                "idShort": "Linked",
                "semanticId": reference("urn:example:semantic:linked"),
                "submodelElements": [
                    {
                        "modelType": "Property",
                        "idShort": "Mass",
                        "valueType": "xs:decimal",
                        "value": "12.50",
                    },
                    {
                        "modelType": "MultiLanguageProperty",
                        "idShort": "Title",
                        "value": [
                            {"language": "en", "text": "Pump"},
                            {"language": "de", "text": "Pumpe"},
                        ],
                    },
                    {
                        "modelType": "ReferenceElement",
                        "idShort": "Related",
                        "value": reference("urn:example:other"),
                    },
                    {
                        "modelType": "File",
                        "idShort": "Manual",
                        "contentType": "application/pdf",
                        "value": "https://example.org/manual.pdf",
                    },
                ],
            },
            {
                "modelType": "Submodel",
                "id": "urn:example:submodel:2",
                "idShort": "Unlinked",
            },
        ],
        "conceptDescriptions": [
            {
                "modelType": "ConceptDescription",
                "id": "urn:example:definition:unused",
                "idShort": "Unused",
            }
        ],
    }


def with_element(element: dict) -> dict:
    return {
        "submodels": [
            {
                "modelType": "Submodel",
                "id": "urn:example:submodel:1",
                "idShort": "Documents",
                "submodelElements": [element],
            }
        ]
    }


def xml_with_element(version: str, tag: str) -> bytes:
    return (
        f'<environment xmlns="{NAMESPACE[version]}"><submodels><submodel>'
        "<idShort>Documents</idShort><id>urn:example:submodel:1</id>"
        f"<submodelElements><{tag}><idShort>Manual</idShort></{tag}>"
        "</submodelElements></submodel></submodels></environment>"
    ).encode()


def test_the_engine_table_names_exactly_the_two_supported_versions():
    assert list(models.ENGINES) == ["3.1", "3.0"]
    assert models.ENGINES["3.1"].startswith("aas-core3.1 ")
    assert models.ENGINES["3.0"].startswith("aas-core3.0 ")
    assert models.FORMATS == {"aasx-json", "aasx-xml", "json", "xml"}
    assert model_codecs.ENCODINGS == {"json", "xml"}


@pytest.mark.parametrize("target", UNKNOWN_VERSIONS)
def test_an_unknown_version_is_refused_by_every_codec_function(target):
    obj = environment()
    xml = serialize(obj, "xml", "3.0")
    calls = [
        lambda: model_from_json(obj, target),
        lambda: verify_model(obj, target),
        lambda: serialize(obj, "json", target),
        lambda: serialize(obj, "xml", target),
        lambda: parse_model(models.compact(obj), "json", target),
        lambda: parse_model(xml, "xml", target),
        lambda: legacy_iec_count(obj, target),
    ]
    for call in calls:
        with pytest.raises(StudioError, match=r"^Select AAS 3\.0 or 3\.1\.$"):
            call()
    assert obj == environment()


@pytest.mark.parametrize("fmt", UNKNOWN_ENCODINGS)
def test_an_unknown_encoding_is_refused_instead_of_being_read_as_xml(fmt):
    obj = environment()
    for data in (models.compact(obj), serialize(obj, "xml", "3.1")):
        with pytest.raises(StudioError, match="^Select JSON or XML"):
            parse_model(data, fmt)
    with pytest.raises(StudioError, match="^Select JSON or XML"):
        serialize(obj, fmt, "3.1")


@pytest.mark.parametrize("target", ["3.0", "3.1"])
@pytest.mark.parametrize("encoding", ["json", "xml"])
def test_each_version_and_encoding_reads_back_what_it_wrote(target, encoding):
    obj = environment()
    data = serialize(obj, encoding, target)
    if encoding == "xml":
        assert f'xmlns="{NAMESPACE[target]}"'.encode() in data
    else:
        assert data == models.compact(obj)
    # The other version is requested on purpose. Only JSON follows the request.
    other = "3.0" if target == "3.1" else "3.1"
    reopened, version = parse_model(data, encoding, other)
    assert reopened == obj == environment()
    assert version == (target if encoding == "xml" else other)

    package = pack(data, encoding, [])
    body, packed_encoding, parts, notes = unpack(package)
    assert (packed_encoding, parts, notes) == (encoding, [], [])
    assert parse_model(body, packed_encoding, target) == (obj, target)
    product = read_product(package, "aasx", target)
    assert (product.environment, product.format, product.target) == (
        obj,
        f"aasx-{encoding}",
        target,
    )


@pytest.mark.parametrize("target", ["3.0", "3.1"])
def test_a_standalone_submodel_is_wrapped_in_json_and_in_xml(target):
    submodel = environment()["submodels"][1]
    as_json = models.compact(submodel)
    assert parse_model(as_json, "json", target) == ({"submodels": [submodel]}, target)
    as_xml = (
        f'<submodel xmlns="{NAMESPACE[target]}"><idShort>Unlinked</idShort>'
        "<id>urn:example:submodel:2</id></submodel>"
    ).encode()
    assert parse_model(as_xml, "xml") == ({"submodels": [submodel]}, target)


@pytest.mark.parametrize(
    "namespace",
    [
        "https://admin-shell.io/aas/3/2",
        "https://admin-shell.io/aas/3/0x",
        "https://admin-shell.io/aas/3/",
        "https://admin-shell.io/aas/3/1/",
        "http://admin-shell.io/aas/3/0",
        "",
    ],
)
def test_xml_in_another_namespace_is_refused(namespace):
    attribute = f' xmlns="{namespace}"' if namespace else ""
    data = f"<environment{attribute}/>".encode()
    with pytest.raises(StudioError, match="3.0 or 3.1 namespace"):
        parse_model(data, "xml")


def test_verification_uses_the_rules_of_the_requested_version():
    # AAS 3.1 requires at least two characters in an idShort. AAS 3.0 does not.
    obj = with_element({"modelType": "Property", "idShort": "A", "valueType": "xs:int"})
    assert verify_model(obj, "3.0") == []
    paths = [row["path"] for row in verify_model(obj, "3.1")]
    assert paths == ["submodels[0].submodel_elements[0].id_short"]


@pytest.mark.parametrize("model_type", ["File", "Blob"])
def test_a_file_without_a_media_type_follows_the_rule_of_its_version(model_type):
    element = {"modelType": model_type, "idShort": "Manual"}
    obj = with_element(element)

    for call in (model_from_json, verify_model):
        with pytest.raises(ModelError, match=MEDIA_TYPE_HINT) as refused:
            call(obj, "3.0")
        assert refused.value.path == "submodels[0].submodelElements[0]"
    with pytest.raises(ModelError, match=MEDIA_TYPE_HINT):
        parse_model(models.compact(obj), "json", "3.0")
    with pytest.raises(ModelError, match=MEDIA_TYPE_HINT):
        serialize(obj, "xml", "3.0")

    assert verify_model(obj, "3.1") == []
    assert parse_model(models.compact(obj), "json", "3.1") == (obj, "3.1")
    written = serialize(obj, "xml", "3.1")
    assert b"contentType" not in written
    assert parse_model(written, "xml") == (obj, "3.1")
    assert obj == with_element(element)

    tag = model_type.lower()
    with pytest.raises(StudioError, match="contentType") as unread:
        parse_model(xml_with_element("3.0", tag), "xml")
    assert not isinstance(unread.value, ModelError)
    reopened, version = parse_model(xml_with_element("3.1", tag), "xml")
    assert version == "3.1"
    assert reopened["submodels"][0]["submodelElements"] == [element]


def test_another_missing_property_keeps_the_general_message_in_both_versions():
    obj = with_element({"modelType": "Property", "idShort": "Mass"})
    for target in ("3.0", "3.1"):
        with pytest.raises(ModelError, match=f"^AAS {target} at ") as refused:
            model_from_json(obj, target)
        assert "valueType" in str(refused.value)
        assert MEDIA_TYPE_HINT not in str(refused.value)


def test_the_nameplate_quick_start_opens_as_3_1_and_names_its_first_empty_file_in_3_0():
    entry = models.catalogue()["02006"]
    obj = deepcopy(entry["environment"])
    assert verify_model(obj, "3.1") == []
    empty = [
        path
        for path, node in models.nodes(obj)
        if node["modelType"] == "File" and "contentType" not in node
    ]
    assert empty
    with pytest.raises(ModelError, match=MEDIA_TYPE_HINT) as refused:
        verify_model(obj, "3.0")
    assert refused.value.path == empty[0]
    assert obj == entry["environment"]


def test_the_legacy_definition_note_is_given_for_3_1_only():
    obj = {
        "conceptDescriptions": [
            {
                "modelType": "ConceptDescription",
                "id": "urn:example:definition:1",
                "embeddedDataSpecifications": [
                    {
                        "dataSpecification": reference(alias),
                        "dataSpecificationContent": {
                            "modelType": "DataSpecificationIec61360",
                            "preferredName": [{"language": "en", "text": "Mass"}],
                        },
                    }
                    for alias in sorted(models.IEC61360_ALIASES)
                ],
            }
        ]
    }
    assert legacy_iec_count(obj, "3.1") == 4
    assert legacy_iec_count(obj, "3.0") == 0


OWNERS = {
    model_data: ["compact", "field", "issue", "nodes", "semantic"],
    model_codecs: [
        "ENGINES",
        "FORMATS",
        "IEC61360_ALIASES",
        "IEC61360_ID",
        "MODEL_ERRORS",
        "ModelError",
        "legacy_iec_count",
        "model_from_json",
        "parse_model",
        "serialize",
        "verify_model",
    ],
    model_sources: [
        "RESOURCES",
        "TEMPLATES",
        "catalogue",
        "definitions_for",
        "matches_source",
        "source_for",
        "template_of",
    ],
    model_checks: [
        "FIELD_NAMES",
        "GuideMatch",
        "check_guide",
        "excessive_duration_precision",
        "has_guided_values",
        "match_guides",
        "present",
        "template_checks",
    ],
}


def test_the_earlier_import_path_gives_the_same_objects_as_the_new_modules():
    expected = {name for names in OWNERS.values() for name in names}
    assert set(models.__all__) == expected
    assert len(models.__all__) == len(expected) == 31
    for owner, names in OWNERS.items():
        for name in names:
            assert getattr(models, name) is getattr(owner, name), name


def loaded_after_import(module: str) -> set[str]:
    """Import one module in a new interpreter and list what it brought in."""
    code = (
        "import importlib, sys\n"
        f"importlib.import_module({module!r})\n"
        "print('\\n'.join(sorted(sys.modules)))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    return set(result.stdout.split())


def studio_imports(name: str, seen: dict[str, set[str]]) -> dict[str, set[str]]:
    """Collect the imports of one studio module and of the studio modules it uses."""
    if name in seen:
        return seen
    tree = ast.parse((STUDIO / f"{name}.py").read_text(encoding="utf-8"))
    seen[name] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            seen[name].update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            seen[name].add(node.module or "")
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 1, f"{name} imports from outside the studio package"
            local = [node.module] if node.module else [a.name for a in node.names]
            for module in local:
                studio_imports(module.split(".")[0], seen)
    return seen


def test_the_read_back_module_loads_no_aas_core_sdk_and_no_codec_module():
    loaded = loaded_after_import("app.services.studio.reader")
    assert "app.services.studio.model_data" in loaded
    assert "basyx.aas.adapter.aasx" in loaded
    unwanted = {
        name
        for name in loaded
        if name.split(".")[0] in {"aas_core3", "aas_core3_1"}
        or name
        in {
            "app.services.studio.models",
            "app.services.studio.model_codecs",
            "app.services.studio.model_sources",
            "app.services.studio.model_checks",
        }
    }
    assert unwanted == set()


def test_the_codec_module_and_the_modules_it_uses_never_import_the_read_back():
    imports = studio_imports("model_codecs", {})
    assert set(imports) == {
        "model_codecs",
        "model_data",
        "guide_integers",
        "safety",
        "calendar_file",
    }
    external = {name.split(".")[0] for names in imports.values() for name in names}
    assert {"aas_core3", "aas_core3_1"} <= external
    assert "basyx" not in external
    loaded = loaded_after_import("app.services.studio.model_codecs")
    assert "app.services.studio.model_codecs" in loaded
    assert "app.services.studio.reader" not in loaded


def test_the_plain_helpers_import_no_aas_sdk():
    imports = studio_imports("model_data", {})
    assert set(imports) == {"model_data", "safety", "calendar_file"}
    external = {name.split(".")[0] for names in imports.values() for name in names}
    assert external.isdisjoint({"aas_core3", "aas_core3_1", "basyx"})
