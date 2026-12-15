"""Release-specific obligations from IDTA 02017, 02067, 02075 and 02076."""

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import delivery, plant
from app.services.studio.models import field, nodes, template_checks
from app.services.studio.safety import AML_MEDIA, StudioError, verify_media

from .test_studio import buyer, submit, unit, upload
from .test_studio_published import HOST, OWNER, PLANT, _item, _plan_field, fill, product

AID = "02017@1.2.2"
CALENDAR = "02067@1.0.2"
ICS = (
    b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Calendar test//EN\r\n"
    b"BEGIN:VEVENT\r\nUID:item-1@example.org\r\nDTSTAMP:20261010T130000Z\r\n"
    b"DTSTART:20261011T150000Z\r\nSUMMARY:Schicht \xc3\r\n \xa4\r\n"
    b"END:VEVENT\r\nEND:VCALENDAR\r\n"
)


def _errors(env: dict) -> list[str]:
    return [i["message"] for i in template_checks(env) if i["severity"] == "error"]


def _member(parent: dict, name: str) -> dict:
    return next(row for row in parent["value"] if row["idShort"] == name)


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


def test_flexibility_numeric_constraints_are_lexical_and_bounded():
    env = product("02076@1.0.3")["environment"]
    for name in ("regenerationDuration", "voltageLevel"):
        row = _item(env, name)
        for value in ("-1e-500", "-1", "INF", "NaN", "-"):
            row["value"] = value
            assert any("non-negative" in m for m in _errors(env))
        for value in ("-0", "1e-8", "+3.5"):
            row["value"] = value
            assert not _errors(env)
    loss = _item(env, "energyLoss")
    for value in ("0", "100"):
        loss["value"] = value
        assert not _errors(env)
    for value in ("0.1", "2.0", "1_0", "1E1"):
        loss["value"] = value
        assert _errors(env)
    loss["value"] = "101"
    assert any("between 0 and 100" in m for m in _errors(env))


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"BEGIN:VCALENDAR\r\nEND:VCALENDAR",
        ICS.replace(b"2.0", b"1.0"),
        ICS.replace(b"PRODID:", b"X-PRODID:"),
        ICS.replace(b"VERSION:", b"VERSION:2.0\r\nVERSION:"),
        ICS.replace(b"END:VEVENT", b"END:VTODO"),
        ICS.replace(b"BEGIN:VEVENT", b"BEGIN:VCALENDAR"),
        ICS.replace(b"\xc3", b"\x00"),
        ICS.replace(b"\xc3", b"\xff"),
        ICS + b"X-OUTSIDE:1",
        ICS.replace(b"BEGIN:VEVENT", b"BEGIN:VEVENT\r\n" * 17).replace(
            b"END:VEVENT", b"END:VEVENT\r\n" * 17
        ),
    ],
)
def test_invalid_calendar_envelopes_fail(bad):
    with pytest.raises(StudioError):
        verify_media(bad, "work.ics")


def test_calendar_names_and_optional_file_round_trip():
    client = TestClient(app)
    assert verify_media(ICS.replace(b"\r\n", b"\n"), "plan.ics") == "text/calendar"
    payload = product(CALENDAR)
    env = payload["environment"]
    sub = env["submodels"][0]
    calendar = _item(env, "calendar")
    sub["submodelElements"].remove(calendar)
    assert not _errors(env)
    sub["submodelElements"].append(calendar)
    part = upload(client, "plan.ics", ICS, "attachment").json()
    assert part["media"] == "text/calendar"
    calendar.update(value=part["path"], contentType=part["media"])
    payload["files"] = [part]
    report, data = delivery.review(payload, set())
    assert report["ready"] and data and report["reader"]["status"] == "passed"
    assert delivery.inspect(data, "aasx")["files"] == [part]
    calendar["contentType"] = "text/plain"
    assert any("text/calendar" in m for m in _errors(env))
    calendar["contentType"] = "text/calendar"
    rows = _item(env, "specificationExtensionVariables")["value"]
    rows.reverse()
    assert not _errors(env)
    extra = deepcopy(rows[0])
    rows.append(extra)
    name = _member(extra, "variableName")
    assert any("once" in m for m in _errors(env))
    name["value"] = "X_LOCAL"
    assert not _errors(env)
    _member(rows[0], "variableName")["value"] = "X_TEST"
    assert any("X_MAINTENANCE" in m for m in _errors(env))


def _xml(version="3.0"):
    attrs = "".join(
        f'<Attribute Name="{name}" />' for name in sorted(plant.property_names())
    )
    return (
        f'<CAEXFile xmlns="http://www.dke.de/CAEX" SchemaVersion="{version}" FileName="test.aml">'
        f'<InstanceHierarchy Name="Equipment"><InternalElement ID="{HOST}" Name="Plant">'
        f'<InternalElement ID="{OWNER}" Name="Transfer">{attrs}</InternalElement>'
        "</InternalElement></InstanceHierarchy></CAEXFile>"
    ).encode()


@pytest.mark.parametrize(
    "filename,content", [("plan.ics", ICS), ("project.aml", _xml())]
)
def test_engineering_files_cannot_satisfy_an_artwork_requirement(filename, content):
    client = TestClient(app)
    payload = unit()
    part = upload(client, filename, content, "attachment").json()
    payload.update(files=[part], buyer=buyer("logo", "embedded"))
    field(payload["environment"]["submodels"][0], "CompanyLogo").update(
        value=part["path"], contentType=part["media"]
    )
    result = submit(client, payload)
    assert not result["ready"]
    assert any(
        i["group"] == "buyer" and i["path"] == "CompanyLogo" for i in result["issues"]
    )


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml"])
def test_02075_index_binding_case_and_attached_project_are_verified(fmt):
    client = TestClient(app)
    raw = _xml()
    part = upload(client, "project.aml", raw, "attachment").json()
    assert part["media"] == AML_MEDIA
    project = upload(client, "project.aml", raw, "plant").json()
    assert project["version"] == "2"
    assert len(project["elements"][1]["attributes"]) == 21
    assert project["elements"][0]["id"] == HOST
    payload = product(PLANT, fmt)
    sub = payload["environment"]["submodels"][0]
    file, version, marker, items = sub["submodelElements"]
    file.pop("contentType")
    assert not _errors(payload["environment"])
    file["contentType"] = "image/png"
    assert any("AutomationML" in m for m in _errors(payload["environment"]))
    file.update(value=part["path"], contentType=part["media"])
    payload["files"] = [part]
    report, data = delivery.review(payload, set())
    assert not data and any("version 2" in i["message"] for i in report["issues"])
    version["value"] = "2"
    report, data = delivery.review(payload, set())
    assert report["ready"] and data and report["reader"]["status"] == "passed", report[
        "issues"
    ][:4]
    assert delivery.inspect(data, "aasx")["files"] == [part]
    rows = items["value"]
    rows.reverse()
    assert not _errors(payload["environment"])
    report, data = delivery.review(payload, set())
    assert not data and any("index" in i["message"] for i in report["issues"])
    for i, member in enumerate(rows):
        rel = member["value"][1]
        rel["second"]["keys"][2]["value"] = str(i)
    rel["first"], rel["second"] = rel["second"], rel["first"]
    report, data = delivery.review(payload, set())
    assert report["ready"] and data
    article = next(
        e["value"][1] for e in rows if e["value"][0]["idShort"] == "ArticleNumber"
    )
    article["second"]["keys"][3]["value"] = "articleNumber"
    article["first"]["keys"][2]["value"] = "AML/" + HOST + ".ArticleNumber"
    marker["value"]["keys"][2]["value"] = "AML/00000000-0000-4000-8000-000000000001"
    report, data = delivery.review(payload, set())
    assert not data
    assert len([i for i in report["issues"] if "ArticleNumber" in i["message"]]) == 2
    assert any("element to its ID" in i["message"] for i in report["issues"])
    rows.append(deepcopy(rows[-1]))
    assert any("number of entries" in m for m in _errors(payload["environment"]))
    rows[-1]["value"].append(rows[0]["value"][0])
    assert any("exactly one" in m for m in _errors(payload["environment"]))


def test_large_project_picker_stops_at_its_bound_but_review_checks_later_ids():
    client = TestClient(app)

    def element(index):
        return f'<InternalElement ID="f490a7ef-d76c-42d1-891b-{index:012d}" Name="Device"/>'.encode()

    def project_file(extra):
        return _xml().replace(b"</InstanceHierarchy>", extra + b"</InstanceHierarchy>")

    rows = b"".join(element(i) for i in range(1998))
    page = upload(client, "large.aml", project_file(rows), "plant")
    assert len(page.json()["elements"]) == 2000
    past = rows + element(1998)
    manual = project_file(past)
    assert len(plant.project(manual).elements) == 2001
    assert upload(client, "large.aml", manual, "attachment").status_code == 200
    invalid = project_file(past + element(1998))
    response = upload(client, "large.aml", invalid, "plant")
    assert response.status_code == 422 and "2,000 elements" in response.text
    with pytest.raises(StudioError, match="unambiguous"):
        plant.project(invalid)


def test_plant_project_checks_only_direct_names_and_a_bounded_envelope():
    client = TestClient(app)
    raw = _xml("2.15")
    for media in ("text/plain", "application/xml", AML_MEDIA):
        assert verify_media(raw, "machine.aml", declared=media) == media
    assert verify_media(b"raw text", "unrelated.txt", declared="text/plain") is None
    assert plant.project(raw).version == "1"
    multi = raw.replace(
        b'<Attribute Name="onOff" />', b'<Attribute Name="onOff" />' * 2
    )
    assert "onOff" not in plant.project(multi).options()["elements"][1]["attributes"]
    for bad in (
        b"<project/>",
        b"<!DOCTYPE CAEXFile>" + raw,
        _xml("1.0"),
        raw.replace(OWNER.encode(), HOST.encode()),
    ):
        assert upload(client, "plant.aml", bad, "plant").status_code == 422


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
