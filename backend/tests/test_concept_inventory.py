# SPDX-License-Identifier: MPL-2.0
"""Exercise the actual AASX decoders, form decisions and exported model."""

import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from itertools import permutations
from zipfile import ZipFile

import pytest
from aas_core3_1 import jsonization, xmlization
from fastapi.testclient import TestClient

from app.dependencies import get_fetcher
from app.main import app
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from app.utils.concept_inventory import digest
from tests.test_aasx_reader_templates import _package


def ref(identifier):
    return {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": identifier}],
    }


def definition(name, identifier="urn:test:concept"):
    return {
        "modelType": "ConceptDescription",
        "id": identifier,
        "idShort": name,
        "isCaseOf": [ref(f"urn:ref:{k}") for k in ("z", "a", "m")],
        "embeddedDataSpecifications": [
            {
                "dataSpecification": ref(
                    "https://admin-shell.io/DataSpecificationTemplates/DataSpecificationIEC61360/3/0"
                ),
                "dataSpecificationContent": {
                    "modelType": "DataSpecificationIec61360",
                    "preferredName": [{"language": "en", "text": name}],
                    "definition": [{"language": "en", "text": "Synthetic choices"}],
                    "dataType": "STRING",
                    "valueList": {
                        "valueReferencePairs": [
                            {"value": value, "valueId": ref(f"urn:example:{value}")}
                            for value in ("Z", "C", "T", "A", "H")
                        ]
                    },
                },
            }
        ],
    }


def package(*concepts, xml=False):
    data = {
        "submodels": [
            {
                "modelType": "Submodel",
                "kind": "Template",
                "id": "urn:test:part",
                "idShort": "Part",
                "submodelElements": [
                    {
                        "modelType": "Property",
                        "valueType": "xs:string",
                        "idShort": "Pick",
                        "semanticId": ref("urn:test:concept"),
                        "value": "A",
                    }
                ],
            }
        ],
        "conceptDescriptions": list(concepts),
    }
    if xml:
        return _package(
            xmlization.to_str(jsonization.environment_from_jsonable(data)).encode()
        )
    return _package(json.dumps(data).encode(), part="aasx/data.json")


def chosen(choices, index):
    return {
        "metadata": {
            "conceptSelections": {
                c["key"]: c["options"][index]["sha256"] for c in choices
            }
        },
        "elements": {"Pick": {"value": "Z"}},
    }


@pytest.mark.parametrize("xml", [True, False])
@pytest.mark.parametrize("repeat", [True, False])
def test_conflict_review_counts_source_list_entries_before_grouping(xml, repeat):
    owner = definition("Vocabulary")
    content = owner["embeddedDataSpecifications"][0]["dataSpecificationContent"]
    pairs = content["valueList"]["valueReferencePairs"]
    identifier = "urn:example:C"
    if repeat:
        pairs.insert(3, pairs[1])
    other = definition("Unrelated", "urn:example:other")
    specification = other["embeddedDataSpecifications"][0]["dataSpecificationContent"]
    specification["valueList"]["valueReferencePairs"][1]["valueId"] = ref(identifier + "2")
    first = definition("Alpha", identifier)
    second = definition("Beta", identifier)
    for variant in (first, second):
        variant["embeddedDataSpecifications"][0]["dataSpecificationContent"].pop("valueList")
    data = package(owner, other, first, second, xml=xml)
    schema = ParserService().parse_aasx_to_ui_schema(data)
    assert not schema.get("incompleteSource")
    group, = schema["conceptChoices"]
    expected = digest(json.dumps(owner, sort_keys=True, separators=(",", ":")))
    assert group["valueListUses"] == [{
        "conceptId": owner["id"],
        "definitionSha256": expected,
        "specification": 1,
        "positions": [2, 4] if repeat else [2],
    }]
    assert group["key"] == digest(identifier)
    form = chosen([group], 1)
    result = json.loads(HydratorService().hydrate_to_json(data, form))
    assert next(cd for cd in result["conceptDescriptions"] if cd["id"] == owner["id"]) == owner
    assert next(cd for cd in result["conceptDescriptions"] if cd["id"] == identifier) == second


@pytest.mark.parametrize("xml", [True, False])
def test_conflicting_definitions_need_a_source_bound_decision(xml, monkeypatch):
    data = package(definition("First"), definition("Second"), xml=xml)

    class Fetcher:
        async def fetch_template_aasx(self, path):
            return data

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Fetcher)
    api = TestClient(app)
    schema = api.get("/api/editor/templates/pinned/schema").json()
    assert len(schema["conceptChoices"]) == 1
    group = schema["conceptChoices"][0]
    assert group["key"] == digest("urn:test:concept")
    assert "valueListUses" not in group
    assert [option["definition"]["idShort"] for option in group["options"]] == [
        "First",
        "Second",
    ]
    empty = {"elements": {"Pick": {"value": "A"}}}
    refused = api.post("/api/export/pinned?format=json", json=empty)
    assert refused.status_code == 422
    assert "concept_selection" in refused.text
    with pytest.raises(ValueError, match="conflicting"):
        HydratorService().hydrate_to_json(data, empty)
    actual = chosen([group], 1)
    assert api.post("/api/editor/validate/pinned", json=actual).json()["valid"]
    result = api.post("/api/export/pinned?format=json", json=actual)
    assert result.status_code == 200, result.text[:520]
    assert result.json()["conceptDescriptions"] == [definition("Second")]
    for fmt in ("aasx", "aasx-xml"):
        response = api.post("/api/export/pinned?format=" + fmt, json=actual)
        assert response.status_code == 200, response.text[:440]
        with ZipFile(BytesIO(response.content)) as archive:
            if fmt == "aasx":
                model = json.loads(archive.read("aasx/data.json"))
            else:
                model = jsonization.to_jsonable(
                    xmlization.environment_from_str(
                        archive.read("aasx/data.xml").decode()
                    )
                )
        assert model["conceptDescriptions"] == [definition("Second")]


@pytest.mark.parametrize(
    "selection", [{"old": "bad"}, {"x": {}}, ["text"], False, "old", None]
)
def test_invalid_or_stale_approval_does_not_authorise_a_different_definition(selection):
    data = package(definition("Old"), definition("Next"))
    schema = ParserService().parse_aasx_to_ui_schema(data)
    form = {"metadata": {"conceptSelections": selection}}
    errors, _ = validate_form_data(schema, form)
    assert errors[0].code == "concept_selection"
    with pytest.raises(ValueError):
        HydratorService().hydrate_to_json(data, form)


def test_identical_repeats_are_reported_and_order_is_preserved_once():
    cd = definition("Only")
    raw = package(cd, cd)
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    assert "conceptChoices" not in schema
    assert any("identical" in msg for msg in schema["readWarnings"])
    assert json.loads(HydratorService().hydrate_to_json(raw, {}))[
        "conceptDescriptions"
    ] == [cd]


@pytest.mark.parametrize("xml", [True, False])
def test_new_identity_restores_a_concept_previously_shadowed_by_the_submodel(xml):
    cd = definition("PartConcept", "urn:test:part")
    raw = package(cd, xml=xml)
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    assert any("different kind" in message for message in schema["readWarnings"])
    model = json.loads(
        HydratorService().hydrate_to_json(
            raw, {"metadata": {"submodelId": "urn:test:new"}}
        )
    )
    assert model["conceptDescriptions"] == [cd]
    assert model["submodels"][0]["id"] == "urn:test:new"
    with pytest.raises(ValueError, match="shares an identifier"):
        HydratorService().hydrate_to_json(raw, {}, output_kind="template")


def test_concurrent_reads_never_merge_definitions_or_change_their_digests():
    def read(n):
        raw = package(
            definition("One"), definition("Option" + str(n % 4)), xml=n % 2 == 0
        )
        return ParserService().parse_aasx_to_ui_schema(raw)["conceptChoices"][0][
            "options"
        ]

    with ThreadPoolExecutor(max_workers=4) as executor:
        values = list(executor.map(read, range(16)))
    assert all(v == values[i % 4] for i, v in enumerate(values))
    assert len({v[0]["sha256"] for v in values}) == 1
    assert len({v[1]["sha256"] for v in values}) == 4


@pytest.mark.parametrize("xml", [True, False])
@pytest.mark.parametrize("rename", [True, False])
def test_shell_references_retain_source_order_and_the_selected_target(xml, rename):
    names = ("Third", "First", "Second", "Fourth", "Zero")
    ids = ["urn:test:" + name for name in names]
    data = {
        "assetAdministrationShells": [
            {
                "modelType": "AssetAdministrationShell",
                "id": "urn:test:shell",
                "assetInformation": {
                    "assetKind": "Instance",
                    "globalAssetId": "urn:test:asset",
                },
                "submodels": [
                    {
                        "type": "ModelReference",
                        "keys": [{"type": "Submodel", "value": key}],
                    }
                    for key in ids
                ],
            }
        ],
        "submodels": [
            {"modelType": "Submodel", "id": "urn:test:" + name, "idShort": name}
            for name in names
        ],
    }
    raw = (
        _package(
            xmlization.to_str(jsonization.environment_from_jsonable(data)).encode()
        )
        if xml
        else _package(json.dumps(data).encode(), part="aasx/data.json")
    )
    form = {"metadata": {"submodelId": "urn:test:replacement"}} if rename else {}
    doc = json.loads(
        HydratorService().hydrate_to_json(
            raw, form, output_kind="instance" if rename else "template"
        )
    )
    # The editor selects the first shell's lowest ID (First), at source index 1.
    refs = doc["assetAdministrationShells"][0]["submodels"]
    assert [ref["keys"][0]["value"] for ref in refs] == (
        [ids[0], "urn:test:replacement", *ids[2:]] if rename else ids
    )


def extension_links(identifier, order):
    part = {"type": "Submodel", "value": identifier}
    keys = {
        "part": [part],
        "pick": [part, {"type": "Property", "value": "Pick"}],
        "concept": [{"type": "ConceptDescription", "value": "urn:test:concept"}],
    }
    return {
        "name": "context",
        "refersTo": [{"type": "ModelReference", "keys": keys[k]} for k in order],
    }


@pytest.mark.parametrize("xml", [True, False])
@pytest.mark.parametrize("order", list(permutations(("part", "pick", "concept"))))
def test_extension_links_keep_source_order_across_read_and_rename(xml, order):
    cd = definition("Original")
    cd["extensions"] = [extension_links("urn:test:part", order)]
    raw = package(cd, xml=xml)
    assert not ParserService().parse_aasx_to_ui_schema(raw).get("incompleteSource")
    form = {"metadata": {"submodelId": "urn:test:delivery"}}
    result = json.loads(HydratorService().hydrate_to_json(raw, form))
    expected = extension_links("urn:test:delivery", order)
    assert result["conceptDescriptions"] == [dict(cd, extensions=[expected])]


@pytest.mark.parametrize("xml", [True, False])
def test_collapsed_extension_links_still_block_export(xml):
    cd = definition("Original")
    cd["extensions"] = [extension_links("urn:test:part", ("pick", "part", "pick"))]
    raw = package(cd, xml=xml)
    assert ParserService().parse_aasx_to_ui_schema(raw)["incompleteSource"]
    with pytest.raises(ValueError, match="concept description"):
        HydratorService().hydrate_to_json(raw, {})
