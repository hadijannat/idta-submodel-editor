# SPDX-License-Identifier: MPL-2.0
import asyncio
import copy
import json
from pathlib import Path

import pytest

from app.services.studio.product_checks import read_product
from app.services.semantic.project_index import ProjectIndex

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "p402"
ECL = "0173-1#02-AAO677#004"
IEC = "0112//2///61360_7#CBA031#001"
FID = "urn:example:fictional:cd:width"


def env(name):
    return read_product((FIX / name).read_bytes(), "aasx", "3.1").environment


def run(c):
    return asyncio.run(c)


def ls(x):
    return list(x.values()) if isinstance(x, dict) else list(x or [])


def walk(o):
    if isinstance(o, dict):
        if o.get("modelType") and o.get("semanticId"):
            yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def hits(e, sid):
    return [
        n
        for n in walk(ls(e.get("submodels")))
        if any(k.get("value") == sid for k in n["semanticId"].get("keys", []))
    ]


def cd(cid=FID, specs=None, **extra):
    c = {"id": cid, "modelType": "ConceptDescription", **extra}
    if specs is not None:
        c["embeddedDataSpecifications"] = [
            {
                "dataSpecificationContent": {
                    "modelType": "DataSpecificationIec61360",
                    **s,
                }
            }
            for s in specs
        ]
    return c


@pytest.fixture(scope="module")
def envs():
    return env("five-json.aasx"), env("five-xml.aasx")


def test_summaries_and_digests(envs):
    sums = [ProjectIndex(e).summary() for e in envs]
    for s in sums:
        assert s["concepts"] == 130
        assert s["byDictionary"] == {"ECLASS": 54, "IEC CDD": 32, "other": 44}
    assert sums[0]["digest"] == sums[1]["digest"]
    rev = copy.deepcopy(envs[0])
    rev["conceptDescriptions"] = list(reversed(ls(rev["conceptDescriptions"])))
    assert ProjectIndex(rev).summary()["digest"] == sums[0]["digest"]


def test_cited_concepts(envs):
    for e in envs:
        h = hits(e, ECL)
        assert h and all(
            n["modelType"] == "Property" and n.get("valueType") == "xs:string"
            for n in h
        )
        h2 = hits(e, IEC)
        assert h2 and all(n["modelType"] == "MultiLanguageProperty" for n in h2)
        for nodes, sid in ((h, ECL), (h2, IEC)):
            for n in nodes:
                ref = n["semanticId"]
                assert ref["type"] == "ExternalReference"
                assert ref["keys"] == [{"type": "GlobalReference", "value": sid}]


def test_typed_projection_no_mutation(envs):
    e = envs[0]
    before = json.dumps(e, sort_keys=True, default=str)
    idx = ProjectIndex(e)
    out = run(idx.lookup(identifier=ECL))
    assert out["entry"]["sourceKind"] == "embedded"
    assert out["entry"]["dictionary"] == "ECLASS"
    assert json.dumps(e, sort_keys=True, default=str) == before
    multi = copy.deepcopy(e)
    multi["conceptDescriptions"] = [
        cd(
            specs=[
                {
                    "preferredName": [
                        {"language": "en", "text": "Fictional width"},
                        {"language": "de", "text": "Fiktive Breite"},
                    ]
                }
            ]
        )
    ]
    ent = ProjectIndex(multi)._entries[0]
    assert ent["preferredName"] == {"en": "Fictional width", "de": "Fiktive Breite"}
    dump = json.dumps(
        run(ProjectIndex(multi).lookup(identifier=FID))["entry"], ensure_ascii=False
    )
    assert "Fiktive Breite" in dump or "Fictional width" in dump


def test_synthetic_value_list_and_unit():
    unit = {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": "urn:example:unit:mm"}],
    }
    c = cd(
        specs=[
            {
                "preferredName": [{"language": "en", "text": "Fictional width"}],
                "dataType": "INTEGER_MEASURE",
                "unit": "mm",
                "unitId": unit,
                "valueList": {
                    "valueReferencePairs": [
                        {
                            "value": "A",
                            "valueId": {
                                "type": "ExternalReference",
                                "keys": [
                                    {
                                        "type": "GlobalReference",
                                        "value": "urn:example:v:a",
                                    }
                                ],
                            },
                        }
                    ]
                },
            }
        ]
    )
    e = run(ProjectIndex({"conceptDescriptions": [c]}).lookup(identifier=FID))["entry"]
    assert e["unitId"] == unit
    assert e["allowedValues"][0]["value"] == "A"
    assert e["sourceKind"] == "embedded" and e["dictionary"] == "other"


@pytest.mark.parametrize(
    "specs,msg",
    [
        (None, "no IEC 61360"),
        ([], "no IEC 61360"),
        ([{"dataType": "STRING"}, {"dataType": "STRING"}], "multiple IEC"),
    ],
)
def test_spec_warnings(specs, msg):
    c = cd(specs=specs, idShort="fictionalWidth")
    if specs == []:
        c["embeddedDataSpecifications"] = [
            {"dataSpecificationContent": {"modelType": "Other"}}
        ]
    w = ProjectIndex({"conceptDescriptions": [c]})._entries[0]["warnings"]
    assert any(msg in x for x in w)


@pytest.mark.parametrize(
    "bad",
    [
        [cd(specs=[{"preferredName": {"en": "x"}}])],
        [cd(specs=[{"preferredName": [{"language": "en"}]}])],
        [
            cd(
                specs=[
                    {
                        "preferredName": [
                            {"language": "en", "text": "a"},
                            {"language": "en", "text": "b"},
                        ]
                    }
                ]
            )
        ],
        [cd(specs=[{"valueList": {"valueReferencePairs": "x"}}])],
        [cd(), cd()],
    ],
)
def test_rejections(bad):
    with pytest.raises(ValueError):
        ProjectIndex({"conceptDescriptions": bad})


def _named(text):
    return {
        "conceptDescriptions": [
            cd(specs=[{"preferredName": [{"language": "en", "text": text}]}])
        ]
    }


def test_same_id_concurrent_isolation():
    a, b = ProjectIndex(_named("Alpha width")), ProjectIndex(_named("Beta width"))

    async def both():
        return await asyncio.gather(a.lookup(identifier=FID), b.lookup(identifier=FID))

    ra, rb = run(both())
    assert "Alpha" in json.dumps(ra["entry"]) and "Beta" not in json.dumps(ra["entry"])
    assert "Beta" in json.dumps(rb["entry"]) and "Alpha" not in json.dumps(rb["entry"])
    assert ra["summary"]["digest"] != rb["summary"]["digest"]


def test_no_inference_by_label():
    out = run(
        ProjectIndex(_named("Fictional width")).lookup(identifier="Fictional width")
    )
    assert out["entry"] is None and out["preview"] is None


def test_preview_provenance_json_xml(envs):
    digests = set()
    for e in envs:
        out = run(
            ProjectIndex(e).lookup(
                identifier=ECL, element_type="Property", value_type="xs:string"
            )
        )
        p = out["preview"]
        assert p["semanticId"] == ECL
        assert p["provenance"] == {
            "provider": "project",
            "sourceKind": "embedded",
            "conceptId": ECL,
            "conceptDigest": out["entry"]["conceptDigest"],
            "verified": False,
        }
        assert len(p["warnings"]) == len(set(p["warnings"]))
        assert set(out["entry"]["warnings"]) <= set(p["warnings"])
        digests.add(p["provenance"]["conceptDigest"])
    assert len(digests) == 1


def test_missing_datatype_no_inference():
    p = run(ProjectIndex(_named("Fictional width")).lookup(identifier=FID))["preview"]
    assert p["valueType"] is None
    assert p["warnings"].count("dataType missing") == 1
    assert p["provenance"]["verified"] is False


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), object()])
def test_digest_rejects_non_json(bad):
    with pytest.raises((ValueError, TypeError)):
        ProjectIndex({"conceptDescriptions": [cd(extra=bad)]})


@pytest.mark.parametrize("ident", [" " + FID, FID + " ", FID.upper(), FID[:-1]])
def test_exact_identifier_only(ident):
    out = run(ProjectIndex(_named("Fictional width")).lookup(identifier=ident))
    assert out["entry"] is None and out["preview"] is None


def _many():
    return {
        "conceptDescriptions": [
            cd(
                f"urn:example:cd:{i}",
                specs=[{"preferredName": [{"language": "en", "text": f"Width {i}"}]}],
                category=cat,
            )
            for i, cat in enumerate(["VALUE", "VALUE", "PROPERTY", "VALUE"])
        ]
    }


def test_kind_filter():
    out = run(ProjectIndex(_many()).lookup(query="Width", kind="value", limit=100))
    assert out["results"] and all(r["kind"] == "value" for r in out["results"])
    assert out["total"] == 3


def test_pagination():
    idx = ProjectIndex(_many())
    a = run(idx.lookup(query="Width", limit=2, offset=0))
    b = run(idx.lookup(query="Width", limit=2, offset=2))
    ids_a = [r["canonicalId"] for r in a["results"]]
    ids_b = [r["canonicalId"] for r in b["results"]]
    assert len(ids_a) == 2 and not set(ids_a) & set(ids_b)
    assert a["total"] == b["total"] == 4
