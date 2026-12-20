# SPDX-License-Identifier: MPL-2.0
import copy

import pytest

from app.services.studio.delivery import review
from scripts import studio_interop as interop
from scripts import studio_readback as rb
from scripts.studio_readback import align_named_children

from .studio_battery import build, order_bytes


def prop(name):
    return {"idShort": name, "modelType": "Property", "value": name}


def env(reverse=False):
    inner = [prop("a"), prop("b")]
    coll = {"idShort": "C", "modelType": "SubmodelElementCollection", "value": inner}
    elements = [coll, prop("P")]
    if reverse:
        inner.reverse()
        elements.reverse()
    return {
        "submodels": [
            {"id": "urn:sm", "modelType": "Submodel", "submodelElements": elements}
        ]
    }


def elems(e):
    return e["submodels"][0]["submodelElements"]


def test_reverses_both_only_restored_modified_and_idempotent():
    expected, restored = env(), env(reverse=True)
    snapshot = copy.deepcopy(expected)
    assert align_named_children(expected, restored) == 2
    assert expected == snapshot
    assert restored == expected
    assert align_named_children(expected, restored) == 0
    assert restored == expected
    assert expected == snapshot


@pytest.mark.parametrize(
    "mutate",
    [
        lambda xs: xs[0].update(idShort="Q"),
        lambda xs: xs[1].update(idShort="P"),
        lambda xs: xs[0].pop("idShort"),
        lambda xs: xs.append(prop("X")),
        lambda xs: xs.pop(0),
    ],
    ids=["wrong_name", "duplicates", "unnamed", "extra", "missing"],
)
def test_mismatches_stay_unchanged(mutate):
    expected, restored = env(), env(reverse=True)
    mutate(elems(restored))
    exp_before = copy.deepcopy(expected)
    res_before = copy.deepcopy(restored)
    assert align_named_children(expected, restored) == 0
    assert restored == res_before
    assert expected == exp_before


@pytest.mark.parametrize("order", [False, True, None])
def test_list_reorders_only_named_collection_internals(order):
    from copy import deepcopy

    def p(i, v):
        return {"idShort": i, "modelType": "Property", "value": v}

    coll = {
        "modelType": "SubmodelElementCollection",
        "value": [p("x", "1"), p("y", "2")],
    }
    lst = {
        "idShort": "L",
        "modelType": "SubmodelElementList",
        "value": [coll, p("a", "A"), p("b", "B")],
    }
    if order is not None:
        lst["orderRelevant"] = order
    exp = {"submodels": [{"id": "sm", "submodelElements": [lst]}]}
    res = deepcopy(exp)
    items = res["submodels"][0]["submodelElements"][0]["value"]
    items[0]["value"].reverse()
    items[1], items[2] = items[2], items[1]
    assert align_named_children(exp, res) == 1
    assert items[0] == coll
    assert [i["value"] for i in items[1:]] == ["B", "A"]
    assert res != exp


def test_ordinary_ordered_fields_untouched():
    from copy import deepcopy

    def n(i):
        return {
            "idShort": i,
            "modelType": "Property",
            "language": i,
            "type": "Submodel",
            "value": i,
        }

    op = {
        "idShort": "Op",
        "modelType": "Operation",
        "description": [n("en"), n("de")],
        "semanticId": {"type": "ExternalReference", "keys": [n("k1"), n("k2")]},
        "inputVariables": [{"value": n("a")}, {"value": n("b")}],
        "outputVariables": [n("c"), n("d")],
    }
    coll = {
        "idShort": "C",
        "modelType": "SubmodelElementCollection",
        "description": [n("en"), n("de")],
        "value": [op],
    }
    exp = {"submodels": [{"id": "sm", "submodelElements": [coll]}]}
    res = deepcopy(exp)
    c = res["submodels"][0]["submodelElements"][0]
    o = c["value"][0]
    c["description"].reverse()
    for k in ("description", "inputVariables", "outputVariables"):
        o[k].reverse()
    o["semanticId"]["keys"].reverse()
    before = deepcopy(res)
    assert align_named_children(exp, res) == 0
    assert res == before


def test_read_back_aligns_collection_inside_list(monkeypatch):
    body = build("3.1", "aasx-xml")
    _, data = review(body, set())
    product = rb.read_product(data, "aasx", "3.1")
    expected = product.environment
    truth = copy.deepcopy(expected)

    mutated = copy.deepcopy(expected)
    target = next(
        el
        for sm in mutated["submodels"]
        for path, el in interop.elements(sm)
        if isinstance(el, dict)
        and el.get("modelType") == "SubmodelElementCollection"
        and "[0]" in str(path)
        and len(el.get("value") or []) > 1
    )
    target["value"].reverse()
    snapshot = copy.deepcopy(mutated)

    by_path = {p.path: p for p in product.parts if p.role == "file"}
    nodes = rb._file_nodes(expected)

    class Fake:
        def attachment(self, identifier, path):
            part = by_path[nodes[identifier, path]["value"]]
            return part.content, part.media

    monkeypatch.setattr(rb, "retrieve", lambda receiver, exp: mutated)

    report, rebuilt = rb.read_back(Fake(), data, order_bytes("3.1", "aasx-xml"))

    assert mutated == snapshot
    assert report["rawExact"] is False
    assert report["restoredExact"] is True
    assert report["alignedNamedArrays"] == 1
    assert report["passed"] is True
    assert rebuilt == data
    assert rb.read_product(rebuilt, "aasx", "3.1").environment == truth
