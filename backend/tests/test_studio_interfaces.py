"""Protocol bindings and CAN forms for IDTA 02017."""

from copy import deepcopy

import pytest

from app.services.studio import delivery
from app.services.studio.guide_bindings import same_target
from app.services.studio.models import field, nodes

from .studio_checks import _errors, _member
from .test_studio_published import _item, _plan_field, fill, product

AID = "02017@1.2.2"


def test_binding_target_keeps_all_keys_in_order():
    sm = {"type": "Submodel", "value": "urn:demo:plant"}
    rate = {"type": "Property", "value": "Rate"}
    target = {"type": "ModelReference", "keys": [sm, rate]}
    annotation = {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": "urn:demo:flow"}],
    }
    assert same_target({**target, "referredSemanticId": annotation}, target)
    assert not same_target({**target, "type": "ExternalReference"}, target)
    for keys in (
        [sm],
        [rate, sm],
        [sm, {**rate, "value": "Speed"}],
        [sm, {**rate, "type": "File"}],
    ):
        assert not same_target({**target, "keys": keys}, target)
    empty = {**target, "keys": []}
    assert not same_target(empty, empty)
    assert not same_target(None, target)


@pytest.mark.parametrize("release", ["1.0.1", "1.1.2", "1.2.2"])
def test_endpoint_uses_one_or_more_protocols_and_its_own_schemes(release):
    env = product("02017@" + release)["environment"]
    sm = env["submodels"][0]
    http = field(sm, "InterfaceTemplateForHTTP")
    sm["submodelElements"] = [http]
    endpoint = _member(http, "EndpointMetadata")
    schemes = _member(endpoint, "securityDefinitions")
    definition = _member(schemes, "nosec_sc")
    schemes["value"] = [definition]
    assert not _errors(env)
    first = _member(endpoint, "security")["value"][0]
    original = deepcopy(first["value"])
    first["value"]["keys"][1]["value"] = "InterfaceTemplateForMQTT"
    assert any("on this interface" in m for m in _errors(env))
    first["value"] = deepcopy(original)
    first["value"]["keys"][3]["type"] = "Property"
    assert any("on this interface" in m for m in _errors(env))
    first["value"] = deepcopy(original)
    definition["idShort"] = "PublicEndpoint"
    first["value"]["keys"][-1]["value"] = "PublicEndpoint"
    http["idShort"] = "DataService"
    first["value"]["keys"][1]["value"] = "DataService"
    # The form-specific override must also follow both renames.
    assert any("on this interface" in m for m in _errors(env))
    for _, node in nodes(_member(http, "InteractionMetadata")):
        if node.get("idShort") == "security":
            node["value"][0]["value"] = deepcopy(first["value"])
    assert not _errors(env)
    _member(endpoint, "security")["value"].append(deepcopy(first))
    assert any("only once" in m for m in _errors(env))
    schemes["value"] = []
    assert any("at least one" in m for m in _errors(env))
    sm["submodelElements"] = []
    assert any("at least one" in m for m in _errors(env))


@pytest.mark.parametrize("release", ["1.0.1", "1.1.2", "1.2.2"])
@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize(
    "name", ["InterfaceTemplateForMQTT", "InterfaceTemplateForMQTT_01"]
)
def test_unique_interface_name_does_not_determine_protocol(release, fmt, name):
    """Table 3 allows any unique idShort, even another protocol's example."""
    payload = product("02017@" + release, fmt)
    env = payload["environment"]
    sm = env["submodels"][0]
    http = field(sm, "InterfaceTemplateForHTTP")
    mqtt = field(sm, "InterfaceTemplateForMQTT")
    sm["submodelElements"] = [http]
    http["idShort"] = name
    for _, node in nodes(http):
        if node["modelType"] == "ReferenceElement":
            ref = node.get("value", {})
            if ref.get("type") == "ModelReference":
                ref["keys"][1]["value"] = name
    original = deepcopy(env)
    report, data = delivery.review(payload, set())
    assert report["ready"] and data, report["issues"][:4]
    assert env == original

    http["supplementalSemanticIds"].append(mqtt["supplementalSemanticIds"][0])
    assert any("protocol binding" in m for m in _errors(env))
    http["supplementalSemanticIds"].clear()
    assert _errors(env)


def _annotate(reference):
    reference["referredSemanticId"] = {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": "urn:example:expected-type"}],
    }


@pytest.mark.parametrize("release", ["1.0.1", "1.1.2", "1.2.2"])
@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_reference_metadata_preserves_protocol_and_scheme_bindings(release, fmt):
    payload = product("02017@" + release, fmt)
    env = payload["environment"]
    sm = env["submodels"][0]
    http = field(sm, "InterfaceTemplateForHTTP")
    sm["submodelElements"] = [http]
    _annotate(http["supplementalSemanticIds"][0])
    _annotate(http["semanticId"])
    _annotate(_item(env, "nosec_sc")["semanticId"])
    _annotate(_member(_item(env, "nosec_sc"), "scheme")["semanticId"])
    original = deepcopy(env)
    report, data = delivery.review(payload, set())
    assert report["ready"] and data and report["roundtrip"], report["issues"][:4]
    assert original == env

    # Annotations do not permit a different key type or a longer path.
    key = http["semanticId"]["keys"][0]
    key["type"] = "Submodel"
    assert any("protocol binding" in m for m in _errors(env))
    key["type"] = "GlobalReference"
    http["semanticId"]["keys"].append({"type": "FragmentReference", "value": "part"})
    assert any("protocol binding" in m for m in _errors(env))


@pytest.mark.parametrize("release", ["1.0.1", "1.1.2", "1.2.2"])
@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
@pytest.mark.parametrize("case", ["missing", "ambiguous", "generic"])
def test_metadata_cannot_bypass_protocol_validation(release, fmt, case):
    payload = product("02017@" + release, fmt)
    sm = payload["environment"]["submodels"][0]
    http = field(sm, "InterfaceTemplateForHTTP")
    refs = http["supplementalSemanticIds"]
    if case == "missing":
        http["value"].remove(_member(http, "EndpointMetadata"))
        _annotate(refs[0])
    elif case == "ambiguous":
        mqtt = field(sm, "InterfaceTemplateForMQTT")
        refs.append(deepcopy(mqtt["supplementalSemanticIds"][0]))
        _annotate(refs[-1])
    else:
        refs.pop(0)
        _annotate(refs[0])
    report, data = delivery.review(payload, set())
    assert not report["ready"] and data is None
    expected = "EndpointMetadata" if case == "missing" else "protocol binding"
    assert any(expected in issue["message"] for issue in report["issues"])


@pytest.mark.parametrize("release", ["1.0.1", "1.1.2", "1.2.2"])
def test_a_second_interface_cannot_hide_a_broken_binding(release):
    env = product("02017@" + release)["environment"]
    http = field(env["submodels"][0], "InterfaceTemplateForHTTP")
    # Keep the generic WoT term but remove the protocol-specific ID.
    protocol = http["supplementalSemanticIds"].pop(0)
    assert any("protocol binding" in m for m in _errors(env))
    http["supplementalSemanticIds"].append(protocol)
    assert not _errors(env)
    del http["semanticId"]
    assert any("protocol binding" in m for m in _errors(env))


def test_can_frame_limits_and_mutually_exclusive_encodings():
    env = product(AID)["environment"]
    form = next(
        n
        for _, n in nodes(env["submodels"])
        if n.get("idShort") == "forms"
        and any(item.get("idShort") == "canv_offset" for item in n["value"])
    )
    for name, value in (
        ("canv_offset", "63"),
        ("canv_length", "64"),
        ("href", "0x1FFFFFFF"),
    ):
        _member(form, name)["value"] = value
    assert not _errors(env)
    for name, value in (
        ("canv_offset", "64"),
        ("canv_length", "0"),
        ("href", "can://0x20000000"),
    ):
        item = _member(form, name)
        previous = item["value"]
        item["value"] = value
        assert _errors(env)
        item["value"] = previous
    for name in ("canv_offset", "canv_length"):
        item = _member(form, name)
        previous = item.pop("value")
        assert any("both CAN" in m for m in _errors(env))
        item["value"] = previous
    form["value"].remove(_member(form, "canv_length"))
    assert any("both CAN" in m for m in _errors(env))
    form["value"].append(fill(_plan_field(AID, "canv_payloadMapping")))
    assert any("or direct" in m for m in _errors(env))
    form["value"] = [
        r
        for r in form["value"]
        if r["idShort"]
        not in ("canv_offset", "canv_valueOffset", "canv_enumeratedValues")
    ]
    assert not _errors(env)
