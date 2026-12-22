# SPDX-License-Identifier: MPL-2.0
"""The part type against the published Catena-X schema, for a pump and a battery."""

import copy
import hashlib
import io
import json
import zipfile
from collections import Counter
from pathlib import Path

import jsonschema
import pytest

from app.services.studio.part_type import (
    READABLE,
    SEMANTIC_ID,
    differences,
    part_type,
)
from app.services.studio.safety import StudioError

from .studio_battery import build

FIX = Path(__file__).parent / "fixtures"
OFFICIAL = FIX / "part-type"
SCHEMA = json.loads((OFFICIAL / "PartType-schema.json").read_text())
TYPE = "urn:uuid:5f2c1a34-9b0e-4d57-8a61-0c3d7e9f4b20"  # fictional
HASHES = {
    "PartType-schema.json": "8b117055df77ccccfb4cf2ee20413c0df9c9795c36a4877d9fb85da85c5b5071",
    "PartType.json": "dab7b7639f3ff02680030d3e45cfdc2fb663d3127e8e41999283d91747a6f607",
    "PartType.ttl": "a976ce7ca3368347f680f1dc0686ba7fa294518eff2ac57bf7b7c714fdfd29a6",
}


def problems(payload):
    checker = jsonschema.Draft4Validator(SCHEMA)
    return [e.message for e in checker.iter_errors(payload)]


@pytest.fixture
def pump():
    package = zipfile.ZipFile(io.BytesIO((FIX / "p402/five-json.aasx").read_bytes()))
    env = json.loads(package.read("aasx/data.json"))
    env["assetAdministrationShells"][0]["assetInformation"]["assetType"] = TYPE
    return env


def general(env):
    (sm,) = [s for s in env["submodels"] if s["idShort"] == "TechnicalData"]
    return sm["submodelElements"][0]["value"]


def element(env, name):
    return next(e for e in general(env) if e["idShort"] == name)


def reasons(result):
    assert result["payload"] is None
    return {u["target"]: u["reason"] for u in result["unresolved"]}


def test_the_published_files_are_unchanged_and_agree_on_the_aspect():
    for name, want in HASHES.items():
        assert hashlib.sha256((OFFICIAL / name).read_bytes()).hexdigest() == want
    assert SCHEMA["x-samm-aspect-model-urn"] == SEMANTIC_ID
    assert ":PartType a samm:Aspect" in (OFFICIAL / "PartType.ttl").read_text()
    assert READABLE == (SEMANTIC_ID, SEMANTIC_ID + "Information")


def test_the_published_schema_accepts_its_example_and_refuses_damage():
    jsonschema.Draft4Validator.check_schema(SCHEMA)
    example = json.loads((OFFICIAL / "PartType.json").read_text())
    assert problems(example) == []
    for damage in (
        lambda p: p.pop("globalAssetId"),
        lambda p: p.update(globalAssetId="https://example.com/assets/pump-402"),
        lambda p: p["partTypeInformation"].pop("manufacturerPartId"),
        lambda p: p["partTypeInformation"].update(nameAtManufacturer=402),
        lambda p: p["partSitesInformationAsPlanned"][0].update(siteId="BPNL1"),
    ):
        bad = copy.deepcopy(example)
        damage(bad)
        assert problems(bad)


def test_a_pump_becomes_a_valid_part_type(pump):
    before = copy.deepcopy(pump)
    got = part_type(pump)
    assert got["payload"] == {
        "partTypeInformation": {
            "nameAtManufacturer": "Centrifugal pump P-402",
            "manufacturerPartId": "P-402",
        },
        "globalAssetId": TYPE,
    }
    assert problems(got["payload"]) == []
    assert got["semanticId"] == SEMANTIC_ID
    assert [m["semanticId"] for m in got["mapped"]] == [
        "",
        "0173-1#02-AAW338#003",
        "0173-1#02-AAO676#005",
    ]
    assert pump == before
    assert differences(got["payload"], pump) == []


def test_everything_left_out_is_listed(pump):
    paths = [x["path"] for x in part_type(pump)["notCarried"]]
    assert len(paths) == len(set(paths))
    # Every stated value but the two that were mapped. The fifth guide is empty.
    assert paths[0] == "assetAdministrationShells[0].assetInformation.globalAssetId"
    assert Counter(p.split(".")[0] for p in paths) == {
        "assetAdministrationShells[0]": 1,
        "submodels[0]": 10,
        "submodels[1]": 2,
        "submodels[2]": 14,
        "submodels[3]": 1,
    }
    general(pump)[0]["value"] = ""  # the manufacturer's name
    assert len(part_type(pump)["notCarried"]) == len(paths) - 1


REF = {"type": "ExternalReference", "keys": [{"type": "GlobalReference", "value": "x"}]}


@pytest.mark.parametrize(
    "element",
    [
        {"modelType": "Range", "valueType": "xs:int", "min": "1"},
        {"modelType": "Entity", "entityType": "CoManagedEntity"},
        {"modelType": "AnnotatedRelationshipElement", "first": REF, "second": REF},
        {"modelType": "Property", "valueType": "xs:string", "valueId": REF},
        {"modelType": "Capability"},
    ],
)
def test_no_kind_of_element_is_lost_silently(pump, element):
    before = part_type(pump)["notCarried"]
    pump["submodels"][0]["submodelElements"].append({"idShort": "More"} | element)
    (more,) = [x for x in part_type(pump)["notCarried"] if x not in before]
    assert more["path"].startswith("submodels[0].submodelElements[")


def test_the_identifiers_of_the_single_product_are_listed(pump):
    asset = pump["assetAdministrationShells"][0]["assetInformation"]
    asset["specificAssetIds"] = [{"name": "serialNumber", "value": "1"}] * 2
    asset["defaultThumbnail"] = {"path": "/a.png"}
    found = {
        x["path"].split("assetInformation.")[-1] for x in part_type(pump)["notCarried"]
    }
    assert found >= {"specificAssetIds[0]", "specificAssetIds[1]", "defaultThumbnail"}


def test_the_original_pump_has_no_type_identifier(pump):
    asset = pump["assetAdministrationShells"][0]["assetInformation"]
    del asset["assetType"]
    assert reasons(part_type(pump)) == {"globalAssetId": "assetType is missing"}
    asset["assetType"] = asset["globalAssetId"]
    assert reasons(part_type(pump)) == {"globalAssetId": "assetType is no UUID"}
    asset["globalAssetId"] = TYPE  # one item, so this says nothing about the type
    assert part_type(pump)["payload"] is None
    asset["assetKind"] = "Type"
    assert part_type(pump)["payload"]["globalAssetId"] == TYPE


@pytest.mark.parametrize("bad", ["\n", " ", "x"])
def test_a_type_identifier_with_anything_after_it_is_refused(pump, bad):
    asset = pump["assetAdministrationShells"][0]["assetInformation"]
    asset["assetType"] = TYPE + bad
    assert "globalAssetId" in reasons(part_type(pump))


def test_another_kind_of_identifier_with_a_uuid_is_refused(pump):
    asset = pump["assetAdministrationShells"][0]["assetInformation"]
    asset["assetType"] = "urn:other:" + TYPE.removeprefix("urn:uuid:")
    assert "globalAssetId" in reasons(part_type(pump))


def test_the_part_number_of_a_spare_module_is_not_that_of_the_battery():
    env = build()["environment"]
    env["assetAdministrationShells"][0]["assetInformation"]["assetType"] = TYPE
    text = json.dumps(env)
    assert "LL48-SP-0101" in text and "Fictional cell module L48-M" in text
    got = part_type(env)
    assert reasons(got) == {
        "nameAtManufacturer": "not stated",
        "manufacturerPartId": "not stated",
    }
    assert len(got["notCarried"]) > 100


def test_the_same_meaning_elsewhere_does_not_count(pump):
    article = element(pump, "ManufacturerArticleNumber")
    general(pump).remove(article)
    pump["submodels"][0]["submodelElements"].append(article)
    assert reasons(part_type(pump)) == {"manufacturerPartId": "not stated"}


MISSING = {"nameAtManufacturer": "not stated", "manufacturerPartId": "not stated"}


def test_the_general_information_counts_only_at_its_own_place(pump):
    index = [s["idShort"] for s in pump["submodels"]].index("TechnicalData")

    def moved(change):
        env = copy.deepcopy(pump)
        change(env, env["submodels"][index])
        return reasons(part_type(env))

    def elsewhere(env, sm):
        env["submodels"][0]["submodelElements"].append(sm["submodelElements"].pop(0))

    def deeper(env, sm):
        section = sm["submodelElements"][0]
        more = {"modelType": "SubmodelElementCollection", "idShort": "More"}
        sm["submodelElements"][0] = more | {"value": [section]}

    def other_kind(env, sm):
        sm["submodelElements"][0]["modelType"] = "SubmodelElementList"

    def other_meaning(env, sm):
        sm["submodelElements"][0]["semanticId"]["keys"][0]["value"] = "urn:x:other"

    def unreferenced(env, sm):
        shell = env["assetAdministrationShells"][0]
        shell["submodels"] = [
            r for r in shell["submodels"] if r["keys"][-1]["value"] != sm["id"]
        ]

    for change in (elsewhere, deeper, other_kind, other_meaning, unreferenced):
        assert moved(change) == MISSING, change.__name__


def test_a_value_deeper_in_the_section_does_not_count(pump):
    article = element(pump, "ManufacturerArticleNumber")
    general(pump).remove(article)
    more = {"modelType": "SubmodelElementCollection", "idShort": "More"}
    general(pump).append(more | {"value": [article]})
    assert reasons(part_type(pump)) == {"manufacturerPartId": "not stated"}


def test_two_sections_are_not_combined(pump):
    (sm,) = [s for s in pump["submodels"] if s["idShort"] == "TechnicalData"]
    second = copy.deepcopy(sm["submodelElements"][0])
    article = element(pump, "ManufacturerArticleNumber")
    general(pump).remove(article)
    second["value"] = [article]
    sm["submodelElements"].append(second)
    assert set(reasons(part_type(pump)).values()) == {"more than one general section"}


def test_a_name_without_its_meaning_does_not_count(pump):
    element(pump, "ManufacturerArticleNumber")["semanticId"]["keys"][0]["value"] = (
        "0173-1#02-AAO676#004"
    )
    assert reasons(part_type(pump)) == {"manufacturerPartId": "not stated"}


def test_two_part_numbers_are_not_decided_here(pump):
    general(pump).append(copy.deepcopy(element(pump, "ManufacturerArticleNumber")))
    assert reasons(part_type(pump)) == {"manufacturerPartId": "stated more than once"}


@pytest.mark.parametrize("empty", ["", "  ", None])
def test_an_empty_part_number_is_not_sent(pump, empty):
    element(pump, "ManufacturerArticleNumber")["value"] = empty
    assert reasons(part_type(pump)) == {"manufacturerPartId": "empty"}


def test_the_language_is_chosen_by_a_person_and_the_other_reported(pump):
    names = element(pump, "ManufacturerProductDesignation")["value"]
    names.append({"language": "de", "text": "Kreiselpumpe P-402"})
    assert reasons(part_type(pump)) == {
        "nameAtManufacturer": "choose a language: de, en"
    }
    assert reasons(part_type(pump, "fr")) == {"nameAtManufacturer": "not stated in fr"}
    got = part_type(pump, "de")
    info = got["payload"]["partTypeInformation"]
    assert info["nameAtManufacturer"] == "Kreiselpumpe P-402"
    assert [x["language"] for x in got["notCarried"] if "language" in x] == ["en"]


def test_two_names_in_one_language_are_not_decided_here(pump):
    names = element(pump, "ManufacturerProductDesignation")["value"]
    names.append({"language": "en", "text": "OTHER NAME"})
    want = {"nameAtManufacturer": "stated more than once in one language"}
    assert reasons(part_type(pump)) == reasons(part_type(pump, "en")) == want


def test_a_buyer_cannot_confirm_what_the_product_does_not_state(pump):
    sent = part_type(pump)["payload"]
    del pump["assetAdministrationShells"][0]["assetInformation"]["assetType"]
    assert differences(sent, pump) == ["globalAssetId"]


def test_a_buyer_finds_every_change(pump):
    sent = part_type(pump)["payload"]
    for change, want in (
        (lambda p: p.update(globalAssetId=TYPE[:-1] + "1"), ["globalAssetId"]),
        (lambda p: p.update(note="x"), ["note"]),
        (lambda p: p["partTypeInformation"].update(color="red"), ["color"]),
        (
            lambda p: p["partTypeInformation"].update(manufacturerPartId="P-403"),
            ["manufacturerPartId"],
        ),
    ):
        got = copy.deepcopy(sent)
        change(got)
        # The published schema lets additional fields pass, so it is not enough.
        assert problems(got) == []
        assert differences(got, pump) == want
    assert len(differences([], pump)) == 3


def test_two_shells_are_refused(pump):
    pump["assetAdministrationShells"] *= 2
    with pytest.raises(StudioError):
        part_type(pump)
