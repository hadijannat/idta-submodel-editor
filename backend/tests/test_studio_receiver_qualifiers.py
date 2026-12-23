# SPDX-License-Identifier: MPL-2.0
import copy

import pytest

from scripts.studio_readback import restore_qualifier_defaults

CQ = {"kind": "ConceptQualifier"}


def q(t="ex:q", v="1", **kw):
    return {"type": t, "valueType": "xs:string", "value": v, **kw}


def cq(base):
    return {**base, **CQ}


def env(quals, nested=None):
    inner = {"idShort": "Inner", "modelType": "Property", "qualifiers": nested or []}
    coll = {
        "idShort": "Coll",
        "modelType": "SubmodelElementCollection",
        "qualifiers": quals,
        "value": [inner],
    }
    return {"submodels": [{"idShort": "SM", "submodelElements": [coll]}]}


def run(expected, restored):
    before = copy.deepcopy(expected)
    n = restore_qualifier_defaults(expected, restored)
    assert expected == before
    return n


def test_removes_inserted_kind_top_and_nested():
    exp = env([q()], [q("ex:n")])
    got = env([cq(q())], [cq(q("ex:n"))])
    assert run(exp, got) == 2
    assert got == exp


def test_named_alignment_without_reordering():
    a = {"idShort": "A", "modelType": "Property", "qualifiers": [q("a")]}
    b = {"idShort": "B", "modelType": "Property", "qualifiers": [q("b")]}
    exp = {"submodels": [{"idShort": "SM", "submodelElements": [a, b]}]}
    got = {
        "submodels": [
            {
                "idShort": "SM",
                "submodelElements": [
                    {**b, "qualifiers": [cq(q("b"))]},
                    {**a, "qualifiers": [cq(q("a"))]},
                ],
            }
        ]
    }
    snapshot = copy.deepcopy(got)
    assert run(exp, got) == 0
    assert got == snapshot


def test_unrelated_kind_fields_untouched():
    exp = env([q()])
    exp["submodels"][0]["kind"] = "Instance"
    exp["submodels"][0]["submodelElements"][0]["extensions"] = [q()]
    got = copy.deepcopy(exp)
    coll = got["submodels"][0]["submodelElements"][0]
    coll["extensions"] = [cq(q())]
    coll["qualifiers"] = [cq(q())]
    assert run(exp, got) == 1
    assert coll["extensions"] == [cq(q())]
    assert coll["qualifiers"] == [q()]
    assert got["submodels"][0]["kind"] == "Instance"


def test_idempotent():
    exp = env([q()], [q("ex:n")])
    got = env([cq(q())], [cq(q("ex:n"))])
    assert run(exp, got) == 2
    snapshot = copy.deepcopy(got)
    assert run(exp, got) == 0
    assert got == snapshot == exp


def test_missing_kind_never_added():
    exp = env([cq(q())], [cq(q("ex:n"))])
    got = env([q()], [q("ex:n")])
    snapshot = copy.deepcopy(got)
    assert run(exp, got) == 0
    assert got == snapshot


def test_only_exact_entry_removed_in_mixed_list():
    exp = env([q("a"), q("b")])
    got = env([cq(q("a")), q("b", kind="ValueQualifier")])
    assert run(exp, got) == 1
    quals = got["submodels"][0]["submodelElements"][0]["qualifiers"]
    assert quals == [q("a"), q("b", kind="ValueQualifier")]


@pytest.mark.parametrize(
    "exp_q, got_q",
    [
        ([q(kind="ConceptQualifier")], [q(kind="ConceptQualifier")]),
        ([q(kind=None)], [q(kind="ConceptQualifier")]),
        ([q()], [q(kind="conceptQualifier")]),
        ([q()], [{**q(), "Kind": "ConceptQualifier"}]),
        ([q()], [q(kind="ValueQualifier")]),
        ([q()], [q(kind="TemplateQualifier")]),
        ([q()], [cq(q(v="2"))]),
        ([q()], [cq(q(t="ex:other"))]),
        ([q()], [cq({**q(), "valueType": "xs:int"})]),
        ([q(v=True)], [cq(q(v=1))]),
        ([q(v=1)], [cq(q(v=True))]),
        ([q(v=False)], [cq(q(v=0))]),
        ([q("a"), q("b")], [cq(q("b")), cq(q("a"))]),
        ([q()], [cq(q()), cq(q("x"))]),
        ([q(), q("b")], [cq(q())]),
    ],
    ids=[
        "explicit",
        "explicit-null",
        "lowercase",
        "key-case",
        "value-kind",
        "template-kind",
        "value",
        "type",
        "valuetype",
        "bool-int",
        "int-bool",
        "false-zero",
        "reordered",
        "longer",
        "shorter",
    ],
)
def test_preserves_non_default_differences(exp_q, got_q):
    for exp, got in ((env(exp_q), env(got_q)), (env([], exp_q), env([], got_q))):
        snapshot = copy.deepcopy(got)
        assert run(exp, got) == 0
        assert got == snapshot
