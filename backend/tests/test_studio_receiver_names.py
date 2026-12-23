# SPDX-License-Identifier: MPL-2.0
import copy

import pytest

from scripts import studio_readback as rb

from .test_studio_published import product

SM = "urn:sm:1"
PDF = "application/pdf"


def env(name, *values, sm=SM):
    lst = {
        "modelType": "SubmodelElementList",
        "idShort": name,
        "value": [
            {"modelType": "File", "contentType": PDF, "value": v} for v in values
        ],
    }
    return {
        "submodels": [{"modelType": "Submodel", "id": sm, "submodelElements": [lst]}]
    }


def test_actual_guide():
    environment = product("02062@1.0")["environment"]
    assert len(rb._file_nodes(environment)) == 52


@pytest.mark.parametrize(
    "name", ["Push-in_connection", "a-b-c", "a--b", "x", "Z", "A1_b-2"]
)
def test_valid_names(name):
    nodes = rb._file_nodes(env(name, "a.pdf", "b.pdf"))
    assert set(nodes) == {(SM, f"{name}[0]"), (SM, f"{name}[1]")}
    assert nodes[(SM, f"{name}[1]")]["value"] == "b.pdf"


def test_nested_list_path():
    inner = env("Y", "n.pdf")["submodels"][0]["submodelElements"]
    e = env("x")
    e["submodels"][0]["submodelElements"] = [
        {"modelType": "SubmodelElementCollection", "idShort": "x", "value": inner}
    ]
    assert set(rb._file_nodes(e)) == {(SM, "x.Y[0]")}


@pytest.mark.parametrize(
    "name",
    [
        "a.b",
        "a[0]",
        "a]",
        "a%20",
        "a/b",
        "a!b",
        "a b",
        "a:b",
        "1a",
        "-a",
        "a-",
        "a\nb",
        "a\x01",
        "a\x7f",
        "",
        None,
    ],
)
def test_invalid_names(name):
    with pytest.raises(rb.ReadbackError):
        rb._file_nodes(env(name, "a.pdf"))


def test_align_named_children():
    published = env("Push-in_connection", "p.pdf")
    sms = published["submodels"][0]["submodelElements"]
    sms.append(env("Other", "o.pdf")["submodels"][0]["submodelElements"][0])
    received = copy.deepcopy(published)
    received["submodels"][0]["submodelElements"].reverse()
    out = rb.align_named_children(published, received)
    assert out == 1 and received == published
    nodes = rb._file_nodes(received)
    assert nodes[(SM, "Push-in_connection[0]")]["value"] == "p.pdf"
    assert nodes[(SM, "Other[0]")]["value"] == "o.pdf"
    assert {k[0] for k in nodes} == {SM}


def _child(environment):
    return environment["submodels"][0]["submodelElements"][0]["value"][0]


def test_name_128_chars_accepted():
    assert len(rb._file_nodes(env("a" * 128, "x.pdf"))) == 1


def test_name_129_chars_rejected():
    with pytest.raises(rb.ReadbackError):
        rb._file_nodes(env("a" * 129, "x.pdf"))


@pytest.mark.parametrize("raw", [None, "Valid_name"])
def test_list_child_explicit_idshort_rejected(raw):
    environment = copy.deepcopy(env("Docs", "x.pdf"))
    _child(environment)["idShort"] = raw
    with pytest.raises(rb.ReadbackError):
        rb._file_nodes(environment)


def test_list_child_unnamed_accepted():
    environment = env("Docs", "x.pdf")
    assert "idShort" not in _child(environment)
    assert len(rb._file_nodes(environment)) == 1
