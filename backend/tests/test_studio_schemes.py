"""Security definition names, combinations and custom mechanisms for IDTA 02017."""

from copy import deepcopy

import pytest

from app.services.studio import delivery
from app.services.studio.models import field, nodes

from .studio_checks import _errors, _member
from .test_studio_published import _item, _plan_field, fill, product

AID = "02017@1.2.2"


@pytest.mark.parametrize("release", ["1.0.1", "1.1.2", "1.2.2"])
@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("name", ["basic_sc", "basic_sc_01"])
def test_arbitrary_definition_name_cannot_change_the_mechanism(release, fmt, name):
    """The name in securityDefinitions is a local reference target, not a type."""
    payload = product("02017@" + release, fmt)
    env = payload["environment"]
    sm = env["submodels"][0]
    http = field(sm, "InterfaceTemplateForHTTP")
    sm["submodelElements"] = [http]
    definitions = _member(_member(http, "EndpointMetadata"), "securityDefinitions")
    builtin = _member(definitions, "nosec_sc")
    definitions["value"] = [builtin]
    builtin["idShort"] = name
    for _, node in nodes(http):
        if node.get("idShort") == "security":
            node["value"][0]["value"]["keys"][-1]["value"] = name
    original = deepcopy(env)
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]
    assert env == original

    # A name collision must not make a mismatched declared mechanism acceptable.
    _member(builtin, "scheme")["value"] = "basic"
    report, data = delivery.review(payload, set())
    assert not report["ready"] and data is None
    assert any("scheme" in issue["message"].lower() for issue in report["issues"])


def test_protocol_identifier_is_unambiguous_and_combo_dependencies_are_acyclic():
    env = product(AID)["environment"]
    sm = env["submodels"][0]
    http = field(sm, "InterfaceTemplateForHTTP")
    http["supplementalSemanticIds"].append(
        field(sm, "InterfaceTemplateForMQTT")["supplementalSemanticIds"][0]
    )
    assert any("protocol binding" in m for m in _errors(env))
    http["supplementalSemanticIds"].pop()
    assert not _errors(env)
    definitions = _item(env, "securityDefinitions")
    combo = _member(definitions, "combo_sc")
    a = _member(combo, "oneOf")
    b = deepcopy(combo)
    b["idShort"] = "CorporateAccess"
    definitions["value"].append(b)
    a["value"][0]["value"]["keys"][-1]["value"] = b["idShort"]
    assert not _errors(env)
    _member(b, "oneOf")["value"][0]["value"]["keys"][-1]["value"] = "combo_sc"
    assert any("cycle" in m for m in _errors(env))
    definitions["value"].remove(b)
    a["value"].pop(0)
    assert any("minimum 2" in m for m in _errors(env))
    a["value"][0]["value"]["keys"][-1]["value"] = "combo_sc"
    assert any("different scheme" in m for m in _errors(env))
    combo["value"].append(fill(_plan_field(AID, "allOf")))
    assert any("only one" in m for m in _errors(env))


def test_unbound_vendor_metadata_cannot_break_the_scheme_graph():
    env = product(AID)["environment"]
    sm = env["submodels"][0]
    vendor = deepcopy(field(sm, "InterfaceTemplateForHTTP"))
    vendor["idShort"] = "SpecialEndpoint"
    vendor["supplementalSemanticIds"][0]["keys"][0]["value"] = "urn:vendor:interface"
    sm["submodelElements"].append(vendor)
    assert not _errors(env)
    definitions = _item(env, "securityDefinitions")
    combo = _member(definitions, "combo_sc")
    unnamed = deepcopy(combo)
    del unnamed["idShort"]
    del unnamed["semanticId"]
    definitions["value"].append(unnamed)
    # The AAS checks handle invalid naming separately. Check declared schemes
    # even with additional, unnamed collections in an imported environment.
    _member(combo, "oneOf")["value"][0]["value"]["keys"][-1]["value"] = "combo_sc"
    assert any("different scheme" in m for m in _errors(env))


@pytest.mark.parametrize("release", ["1.0.1", "1.1.2", "1.2.2"])
@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_application_scheme_must_declare_its_mechanism_and_semantics(release, fmt):
    """The note on application-specific securityDefinitions applies in all three releases."""
    payload = product("02017@" + release, fmt)
    env = payload["environment"]
    sm = env["submodels"][0]
    http = field(sm, "InterfaceTemplateForHTTP")
    sm["submodelElements"] = [http]
    definitions = _member(_member(http, "EndpointMetadata"), "securityDefinitions")
    builtin = _member(definitions, "nosec_sc")
    custom = deepcopy(builtin)
    # An application-specific definition may share a sample name, too.
    custom_name = {
        "1.0.1": "basic_sc",
        "1.1.2": "basic_sc_01",
        "1.2.2": "WorkshopAccess",
    }[release]
    custom["idShort"] = custom_name
    custom["semanticId"]["keys"][0]["value"] = "urn:example:workshop:scheme"
    mechanism = _member(custom, "scheme")
    mechanism["value"] = "workshop"
    definitions["value"] = [custom]
    for _, node in nodes(http):
        if node.get("idShort") == "security":
            node["value"][0]["value"]["keys"][-1]["value"] = custom_name
    before = deepcopy(env)
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]
    assert delivery.inspect(data, "aasx")["environment"] == before
    assert env == before
    definitions["value"].append(builtin)
    assert not _errors(env)
    for value in (None, "\ufeff ", "nosec"):
        if value is None:
            del mechanism["value"]
        else:
            mechanism["value"] = value
        report, data = delivery.review(payload, set())
        assert not report["ready"] and data is None
        assert any("scheme" in i["message"] for i in report["issues"])
    mechanism["value"] = "workshop"
    for item in (custom, mechanism):
        prior = item.pop("semanticId")
        assert any("scheme" in i for i in _errors(env))
        item["semanticId"] = prior
    assert not _errors(env)


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("foreign", ["external", "other endpoint", "other submodel"])
@pytest.mark.parametrize("option", ["oneOf", "allOf"])
def test_vendor_links_with_a_shared_last_key_do_not_form_a_local_cycle(
    fmt, foreign, option
):
    payload = product(AID, fmt)
    env = payload["environment"]
    sm = env["submodels"][0]
    http = field(sm, "InterfaceTemplateForHTTP")
    definitions = _member(_member(http, "EndpointMetadata"), "securityDefinitions")
    custom = deepcopy(_member(definitions, "combo_sc"))
    custom["idShort"] = "WorkshopAccess"
    custom["semanticId"]["keys"][0]["value"] = "urn:example:workshop:scheme"
    _member(custom, "scheme")["value"] = "workshop"
    links = _member(custom, "oneOf")
    if option == "allOf":
        all_of = fill(_plan_field(AID, option))
        all_of["value"] = links["value"]
        custom["value"].remove(links)
        custom["value"].append(all_of)
        links = all_of
    link = links["value"][0]
    target = link["value"]
    target["keys"][-1]["value"] = custom["idShort"]
    if foreign == "external":
        link["value"] = {
            "type": "ExternalReference",
            "keys": [{"type": "GlobalReference", "value": custom["idShort"]}],
        }
    elif foreign == "other endpoint":
        target["keys"][1]["value"] = "InterfaceTemplateForMQTT"
    else:
        target["keys"][0]["value"] = "urn:example:other"
    definitions["value"].append(custom)
    original = deepcopy(env)
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]
    assert delivery.inspect(data, "aasx")["environment"] == original
    assert env == original

    # A cycle on the actual local path must still block the package.
    link["value"] = target
    target["keys"][0]["value"] = sm["id"]
    target["keys"][1]["value"] = http["idShort"]
    assert any("cycle" in message for message in _errors(env))
