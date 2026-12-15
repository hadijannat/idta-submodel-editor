"""Engineering data tests for IDTA 02067, 02075 and 02076."""

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import delivery, plant
from app.services.studio.models import field
from app.services.studio.safety import AML_MEDIA, StudioError, verify_media

from .studio_checks import _errors, _member
from .test_studio import buyer, submit, unit, upload
from .test_studio_published import HOST, OWNER, PLANT, _item, product

CALENDAR = "02067@1.0.2"
ICS = (
    b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Calendar test//EN\r\n"
    b"BEGIN:VEVENT\r\nUID:item-1@example.org\r\nDTSTAMP:20261010T130000Z\r\n"
    b"DTSTART:20261011T150000Z\r\nSUMMARY:Schicht \xc3\r\n \xa4\r\n"
    b"END:VEVENT\r\nEND:VCALENDAR\r\n"
)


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
