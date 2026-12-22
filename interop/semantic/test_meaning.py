# SPDX-License-Identifier: MPL-2.0
"""Every kind of silent change to what a product means must be named, and where."""

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(Path(__file__).parent)]

import meaning  # noqa: E402
from scripts import studio_readback as rb  # noqa: E402
from scripts.studio_interop import elements  # noqa: E402
from tests import studio_battery  # noqa: E402

PUMP = ROOT / "backend/tests/fixtures/p402/five-json.aasx"
PROPERTY, TEXT = "0173-1#02-AAO677#004", "0112//2///61360_7#CBA031#001"


@pytest.fixture(scope="module")
def pump():
    return rb.read_product(PUMP.read_bytes(), "aasx", "3.1").environment


def field(env, identifier):
    for submodel in env["submodels"]:
        for path, node in elements(submodel):
            keys = (node.get("semanticId") or {}).get("keys") or [{}]
            if keys[0].get("value") == identifier:
                return f"submodel {submodel['id']} {path}", node
    raise AssertionError(identifier)


def spec(env):
    """A definition with a unit."""
    for concept in env["conceptDescriptions"]:
        for s in concept.get("embeddedDataSpecifications") or []:
            if s["dataSpecificationContent"].get("unit"):
                return f"concept {concept['id']}", s["dataSpecificationContent"]
    raise AssertionError("no unit")


def test_the_pump_keeps_both_kinds_of_field(pump):
    (number,), (text,) = (meaning.uses(pump, i) for i in (PROPERTY, TEXT))
    assert (number["element"], number["valueType"]) == ("Property", "xs:string")
    assert (text["element"], text["valueType"]) == ("MultiLanguageProperty", None)
    assert number["reference"] == text["reference"] == "ExternalReference"
    # The spelling in the published IEC list is another identifier, not a variant.
    assert meaning.uses(pump, "0112/2///61360_7#CBA031#001") == []


def test_the_order_of_records_and_of_keys_says_nothing(pump):
    other = copy.deepcopy(pump)
    for kind in meaning.ROOTS:
        other[kind].reverse()
    name = field(other, PROPERTY)[1]
    name["semanticId"] = dict(reversed(name["semanticId"].items()))
    assert meaning.changes(pump, other) == []


@pytest.mark.parametrize(
    ("identifier", "what", "change"),
    [
        (PROPERTY, "value", lambda n: n.update(value="Other Pumps")),
        (PROPERTY, "valueType", lambda n: n.update(valueType="xs:double")),
        (PROPERTY, "valueType", lambda n: n.pop("valueType")),
        (PROPERTY, "semanticId", lambda n: n.pop("semanticId")),
        (
            PROPERTY,
            "semanticId",
            lambda n: n["semanticId"].update(type="ModelReference"),
        ),
        (
            PROPERTY,
            "semanticId",
            lambda n: n["semanticId"]["keys"][0].update(type="ConceptDescription"),
        ),
        (
            PROPERTY,
            "semanticId",
            lambda n: n["semanticId"]["keys"][0].update(value="0173-1#02-AAO677#005"),
        ),
        (
            PROPERTY,
            "supplementalSemanticIds",
            lambda n: n.update(supplementalSemanticIds=[]),
        ),
        (TEXT, "value@en", lambda n: n["value"][0].update(text="Other")),
        (
            TEXT,
            "value@de",
            lambda n: n["value"].append({"language": "de", "text": "X"}),
        ),
        (TEXT, "modelType", lambda n: n.update(modelType="Property")),
        (TEXT, "qualifiers", lambda n: n.update(qualifiers=[{"type": "x"}])),
    ],
)
def test_a_changed_field_is_named(pump, identifier, what, change):
    other = copy.deepcopy(pump)
    place, node = field(other, identifier)
    change(node)
    got = meaning.changes(pump, other)
    assert f"{place}: {what}" in got
    assert all(line.startswith(place + ": ") for line in got)
    assert meaning.changes(other, pump) == got  # also in the other direction


def test_a_changed_definition_is_named():
    battery = studio_battery.build()[
        "environment"
    ]  # no definition of the pump has a unit
    for name, value in (("unit", "furlong"), ("dataType", "BLOB"), ("symbol", "x")):
        other = copy.deepcopy(battery)
        place, content = spec(other)
        content[name] = value
        got = meaning.changes(battery, other)
        assert f"{place}: whole" in got
        if name != "symbol":
            assert f"{place}: {name}[0]" in got


def test_missing_and_added_parts_are_named(pump):
    other = copy.deepcopy(pump)
    concept = other["conceptDescriptions"].pop()
    submodel = other["submodels"][0]
    first = submodel["submodelElements"].pop(0)
    submodel["submodelElements"].append({"modelType": "Capability", "idShort": "New"})
    got = meaning.changes(pump, other)
    assert f"concept {concept['id']}: missing" in got
    assert f"submodel {submodel['id']} {first['idShort']}: missing" in got
    assert f"submodel {submodel['id']} New: added" in got


def test_the_product_and_its_revision_count(pump):
    for change in (
        lambda e: e["assetAdministrationShells"][0]["assetInformation"].update(
            globalAssetId="urn:example:other"
        ),
        lambda e: e["submodels"][0].update(administration={"version": "9"}),
        lambda e: e["submodels"][0].update(kind="Template"),
    ):
        other = copy.deepcopy(pump)
        change(other)
        assert len(meaning.changes(pump, other)) == 1


def first(env):
    return env["submodels"][0]


@pytest.mark.parametrize(
    "change",
    [
        lambda e: field(e, TEXT)[1]["value"].append({"language": "en", "text": "No"}),
        lambda e: field(e, TEXT)[1]["value"].insert(
            0, {"language": "en", "text": "No"}
        ),
        lambda e: first(e)["submodelElements"].insert(
            0, first(e)["submodelElements"][0] | {"value": "wrong"}
        ),
        lambda e: e["submodels"].append(copy.deepcopy(first(e))),
        lambda e: e["conceptDescriptions"].append(e["conceptDescriptions"][0]),
        lambda e: first(e).update(description=[{"language": "en", "text": "x"}]),
        lambda e: field(e, PROPERTY)[1].update(category="PARAMETER"),
        lambda e: field(e, PROPERTY)[1].update(displayName=[]),
        lambda e: field(e, PROPERTY)[1].update(extensions=[{"name": "x"}]),
        lambda e: e["assetAdministrationShells"][0].update(derivedFrom={"keys": []}),
        lambda e: field(e, PROPERTY)[1].update(neverHeardOf=1),
    ],
)
def test_nothing_hides_behind_another_record_or_an_unknown_name(pump, change):
    other = copy.deepcopy(pump)
    change(other)
    assert meaning.changes(pump, other) and meaning.changes(other, pump)


def test_the_order_and_length_of_a_list_count():
    def product(*values, **more):
        items = [{"modelType": "Property", "value": v} for v in values]
        children = {"value": items} if items else more
        entry = {"modelType": "SubmodelElementList", "idShort": "L"} | children
        return {"submodels": [{"id": "s", "submodelElements": [entry]}]}

    assert meaning.changes(product("a", "b"), product("a", "b")) == []
    assert meaning.changes(product("a", "b"), product("b", "a")) == [
        "submodel s L[0]: value",
        "submodel s L[1]: value",
    ]
    assert meaning.changes(product("a", "b"), product("a")) == [
        "submodel s L[1]: missing"
    ]
    assert meaning.changes(product(), product(value=[])) == ["submodel s L: value"]
