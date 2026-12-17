"""Receive the exact supplier file against terms held by the buyer."""

import base64
import io
import json
from copy import deepcopy
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import delivery, handoff, inspection, reader
from app.services.studio.models import catalogue, compact, field, issue, nodes
from app.services.studio.package import Part, archive
from app.services.studio.safety import digest
from .studio_buyer import guide, request_v2, rule
from .studio_checks import _member
from .test_studio import REVIEW, SVG, buyer, submit
from .test_studio_buyer_transfer import supplier, transfer

INSPECT = "/api/studio/inspect"


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def receive(client, original, product, filename="valve.aasx", *, status=200):
    raw = original if isinstance(original, bytes) else compact(original)
    response = client.post(
        INSPECT, files={"original": ("order.json", raw), "file": (filename, product)}
    )
    assert response.status_code == status, response.text[:300]
    if status == 200:
        assert response.headers["cache-control"] == "no-store"
        result = response.json()
        assert result["input"]["sha256"] == digest(product)
        assert result["original"] == {"sha256": digest(raw), "size": len(raw)}
        return result
    return response.text


def parts(binary):
    with ZipFile(io.BytesIO(binary)) as z:
        return {key: z.read(key) for key in z.namelist()}


def alternative_package(raw):
    # Same model and file parts, different ZIP layout, bytes and digest.
    out = io.BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        for name, value in reversed(parts(raw).items()):
            z.writestr(name, value)
        z.comment = b"Original from procurement"
    assert out.getvalue() != raw
    return out.getvalue()


@pytest.mark.parametrize("fmt", ["aasx-json", "aasx-xml", "json", "xml"])
def test_inspect_valid_bare_and_zip_with_reformatted_original(client, fmt):
    data = supplier()
    profile = data["buyer"]
    aasx = fmt.startswith("aasx-")
    profile.update(format=fmt, require=["reader"] if aasx else [])
    args, zip_bytes = transfer(client, data)
    name = "product." + fmt.split("-")[0]
    content = parts(zip_bytes)[name]
    chosen = json.dumps(profile, indent=2, sort_keys=True).encode()
    assert digest(chosen) != args["expectedBuyerSha256"]
    for filename, blob, enclosed in [
        (name, content, False),
        ("valve.zip", zip_bytes, True),
    ]:
        result = receive(client, chosen, blob, filename)
        assert result["studioInspection"] == 1 and result["passed"]
        assert result["input"] == {
            "kind": "zip" if enclosed else "product",
            "size": len(blob),
            "sha256": digest(blob),
        }
        assert result["requestMatch"] == ("matched" if enclosed else "bare")
        assert result["buyer"] == profile
        assert result["enclosed"] == (profile if enclosed else None)
        assert result["buyerSha256"] == args["expectedBuyerSha256"]
        assert result["size"] == len(content)
        assert result["sha256"] == digest(content) == args["expectedSha256"]
        assert result["format"] == fmt and result["target"] == "3.1"
        assert result["targetBasis"] == (
            "xml-namespace"
            if fmt.endswith("xml")
            else "delivery-report"
            if enclosed
            else "buyer-request"
        )
        assert result["reader"]["status"] == ("passed" if aasx else "not-tested")
        assert result["requirements"][0]["rules"][0]["passed"]
        assert (
            not {
                "roundtrip",
                "ready",
                "environment",
                "data",
                "history",
                "citations",
                "sourceRow",
            }
            & result.keys()
        )
        assert all("data" not in p for p in result["parts"])


def test_incoming_reader_gets_original_archive_without_export(client, monkeypatch):
    data = supplier()
    raw = base64.b64decode(submit(client, data)["data"])
    received = alternative_package(raw)
    read = reader.independent
    seen = []

    def record(data, obj, parts):
        seen.append(data)
        return read(data, obj, parts)

    def no_export(*args, **kwargs):
        pytest.fail("A receipt must never be measured on a regenerated product")

    monkeypatch.setattr(reader, "independent", record)
    for name in ("serialize", "review", "pack"):
        monkeypatch.setattr(delivery, name, no_export)
    result = receive(client, data["buyer"], received)
    assert seen == [received] and result["passed"]
    assert result["reader"]["modelMatches"] and result["sha256"] == digest(received)
    assert result["sha256"] != digest(raw)


def test_nested_product_digest_is_computed_once_and_reused(client, monkeypatch):
    data = supplier()
    _, binary = transfer(client, data)
    product = parts(binary)["product.aasx"]
    seen = []

    def record(raw):
        if raw == product:
            seen.append(digest(raw))
        return digest(raw)

    monkeypatch.setattr(inspection, "digest", record)
    monkeypatch.setattr(handoff, "digest", record)
    result = receive(client, data["buyer"], binary, "delivery.zip")
    assert result["passed"] and seen == [result["sha256"]] == [digest(product)]


def test_newer_supplier_profile_cannot_replace_the_original(client):
    data = supplier()
    _, zip_bytes = transfer(client, data)
    entries = parts(zip_bytes)
    receipt = json.loads(entries["checks.json"])
    sender = receipt["report"]
    # Matching name, revision and internal digest, but different terms.
    sender["buyer"]["guides"][0]["rules"][0]["note"] = "Substituted by sender"
    entries["buyer.request.json"] = compact(sender["buyer"])
    sender["buyerSha256"] = digest(entries["buyer.request.json"])
    entries["checks.json"] = compact(receipt)
    report = receive(client, data["buyer"], archive(entries), "received.zip")
    assert report["buyer"] == data["buyer"] and report["enclosed"] == sender["buyer"]
    assert not report["passed"] and report["requestMatch"] == "different"
    assert report["requirements"][0]["rules"][0]["passed"]
    assert any(
        i["group"] == "buyer" and i["severity"] == "error" for i in report["issues"]
    )


def test_sender_verdict_ignored_when_product_and_digest_changed_together(client):
    data = supplier()
    original = data["buyer"]
    _, zip_bytes = transfer(client, data)
    entries = parts(zip_bytes)
    edited = supplier()
    field(edited["environment"]["submodels"][0], "SerialNumber")["value"] = "AX-009"
    edited["buyer"] = None
    content = base64.b64decode(submit(client, edited)["data"])
    receipt = json.loads(entries["checks.json"])
    receipt["report"].update(sha256=digest(content), size=len(content))
    assert receipt["report"]["requirements"][0]["rules"][0]["passed"]
    entries.update({"product.aasx": content, "checks.json": compact(receipt)})
    result = receive(client, original, archive(entries), "received.zip")
    assert result["requestMatch"] == "matched" and not result["passed"]
    assert result["sha256"] == digest(content)
    assert not result["requirements"][0]["rules"][0]["passed"]


def test_new_finding_overrides_claims_of_sender(client):
    data = supplier()
    _, binary = transfer(client, data)
    entries = parts(binary)
    receipt = json.loads(entries["checks.json"])
    receipt["report"].update(
        issues=[{"message": "stale"}], requirements=[], reader={"status": "unreadable"}
    )
    entries["checks.json"] = compact(receipt)
    report = receive(client, data["buyer"], archive(entries), "product.zip")
    assert report["passed"] and report["reader"]["status"] == "passed"
    assert report["requirements"][0]["rules"][0]["satisfied"] == 1
    assert "stale" not in str(report)
    entries["product.aasx"] += b" "
    assert "SHA-256" in receive(
        client, data["buyer"], archive(entries), "product.zip", status=422
    )


def test_v1_list_order_and_missing_request_in_zip(client):
    data = supplier()
    for profile in (buyer("reader", "serial"), None):
        data["buyer"] = profile
        report = submit(client, data)
        issued = client.post(
            REVIEW + "?kind=delivery", json=dict(data, expectedSha256=report["sha256"])
        )
        assert issued.status_code == 200
        package = base64.b64decode(issued.json()["data"])
        original = buyer("serial", "reader")
        check = receive(client, original, package, "delivery.zip")
        assert check["passed"] == (profile is not None)
        assert check["requestMatch"] == ("matched" if profile else "missing")
        assert check["buyer"] == original and check["enclosed"] == profile
        assert "requirements" not in check
        assert check["buyerSha256"] == digest(compact(check["buyer"]))


def test_bad_delivery_filename_unsupported_nested_archive_and_double_request(client):
    data = supplier()
    _, zip_bytes = transfer(client, data)
    entries = parts(zip_bytes)
    profile = data["buyer"]
    repeated = compact(profile).replace(
        b'{"schemaVersion":2,', b'{"schemaVersion":1,"schemaVersion":2,'
    )
    assert repeated != compact(profile)
    assert "repeated keys" in receive(client, repeated, zip_bytes, "ok.zip", status=422)
    receive(client, profile, zip_bytes, "bad.aasx", status=422)
    receive(client, profile, zip_bytes, "bad.backup", status=422)
    receive(
        client,
        profile,
        archive({**entries, "other.zip": zip_bytes}),
        "bad.zip",
        status=422,
    )
    entries["buyer.request.json"] = compact(dict(profile, version="3"))
    receive(client, profile, archive(entries), "bad.zip", status=422)


def test_wrong_product_kind_or_model_version_always_blocks(client):
    data = supplier()
    original = data["buyer"]
    data["buyer"] = None
    xml = base64.b64decode(submit(client, {**data, "format": "xml"})["data"])
    wrong = receive(client, original, xml, "file.xml")
    assert wrong["format"] == "xml" and wrong["targetBasis"] == "xml-namespace"
    assert not wrong["passed"] and wrong["reader"]["status"] == "not-tested"
    assert any(
        i["severity"] == "error" and i["path"] == "format" for i in wrong["issues"]
    )
    other = receive(
        client, dict(original, format="xml", target="3.0", require=[]), xml, "file.xml"
    )
    assert not other["passed"] and other["target"] == "3.1"
    assert any(
        i["severity"] == "error" and i["path"] == "target" for i in other["issues"]
    )
    raw = base64.b64decode(submit(client, {**data, "format": "json"})["data"])
    json_order = dict(original, format="json", target="3.1", require=[])
    received = receive(client, json_order, raw, "file.json")
    assert received["passed"] and received["targetBasis"] == "buyer-request"


def test_recommended_rule_keeps_delivery_and_reader_failure_blocks_when_required(
    client, monkeypatch
):
    data = supplier()
    product = base64.b64decode(submit(client, data)["data"])
    recommended = request_v2(
        guide("02006", rule("SerialNumber", "equals", "AX-009", severity="recommended"))
    )
    initial = receive(client, recommended, product)
    assert initial["passed"]
    assert not initial["requirements"][0]["rules"][0]["passed"]
    assert any(
        i["severity"] == "warning" and i["group"] == "buyer" for i in initial["issues"]
    )
    monkeypatch.setattr(
        reader,
        "independent",
        lambda *a: {"status": "unreadable", "reason": "simulated"},
    )
    for required in (True, False):
        terms = dict(recommended, require=["reader"] if required else [])
        checked = receive(client, terms, product)
        assert checked["passed"] is not required
        assert checked["reader"]["status"] == "unreadable"
        assert any(
            i["severity"] == ("error" if required else "warning")
            and i["group"] == ("buyer" if required else "reader")
            for i in checked["issues"]
        )


def test_do_not_send_a_broken_attachment_to_independent_reader(client, monkeypatch):
    data = supplier()
    product = base64.b64decode(submit(client, data)["data"])

    def abort(*a):
        pytest.fail("A failed package must never reach the reader")

    monkeypatch.setattr(reader, "independent", abort)
    package = parts(product)
    package["unexpected.svg"] = b"<svg/>"
    receive(client, data["buyer"], archive(package), status=422)
    package.pop("unexpected.svg")
    package["aasx/_rels/data.json.rels"] = (
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Type="http://admin-shell.io/aasx/relationships/aas-suppl" Target="/aasx/missing.pdf" Id="extra"/>'
        b"</Relationships>"
    )
    result = receive(client, data["buyer"], archive(package))
    assert not result["passed"] and any(i["group"] == "files" for i in result["issues"])


def test_inspection_requires_two_bounded_multipart_files(client):
    data = supplier()
    profile = compact(data["buyer"])
    raw = base64.b64decode(submit(client, data)["data"])
    file = ("file", ("motor.aasx", raw))
    original = ("original", ("request.json", profile))
    assert client.post(INSPECT, json={}).status_code == 415
    for files in (
        [file],
        [original],
        [file, file],
        [original, original],
        [file, ("chosen", original[1])],
    ):
        assert client.post(INSPECT, files=files).status_code == 422
    assert client.post(INSPECT, files=[file, original, file]).status_code == 400
    assert (
        client.post(
            INSPECT, files=[file, original], data={"terms": "hidden"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            INSPECT, files=[file, ("original", ("order.json", b"x" * 65537))]
        ).status_code
        == 413
    )
    assert (
        client.post(
            INSPECT, files=[file, ("original", ("order.json", b""))]
        ).status_code
        == 422
    )
    schema = app.openapi()["paths"][INSPECT]["post"]["requestBody"]
    assert set(schema["content"]["multipart/form-data"]["schema"]["required"]) == {
        "file",
        "original",
    }


def test_repeated_markings_and_embedded_bytes_are_checked_on_receipt(client):
    data = supplier()
    sm = data["environment"]["submodels"][0]
    group = deepcopy(
        field(catalogue()["02006"]["environment"]["submodels"][0], "Markings")
    )
    sm["submodelElements"].append(group)
    row = group["value"][0]
    row.pop("idShort", None)
    for _, node in nodes(group):
        node.pop("qualifiers", None)
    _member(row, "TypeOfConformityRegulation")["value"] = "Example"
    mark = Part("/aasx/files/mark.svg", "image/svg+xml", SVG)
    _member(row, "MarkingFile").update(value=mark.path, contentType=mark.media)
    data["files"] = [mark.as_json()]
    other = deepcopy(row)
    _member(other, "MarkingFile").update(
        value="https://example.org/b.pdf", contentType="application/pdf"
    )
    group["value"].append(other)
    raw = base64.b64decode(submit(client, data)["data"])
    probe = rule("Markings[].MarkingFile", "mediaTypes", "image/svg+xml")
    request = request_v2(guide("02006", probe))
    blocked = receive(client, request, raw)
    outcome = blocked["requirements"][0]["rules"][0]
    assert not blocked["passed"] and not outcome["passed"]
    assert outcome["checked"] == 2 and outcome["satisfied"] == 1
    assert ".value[1].value[" in outcome["path"]
    probe["scope"] = "any"
    passed = receive(client, request, raw)
    assert passed["passed"] and passed["reader"]["attachments"] == 1
    assert passed["parts"][0]["sha256"] == digest(SVG)
    entries = parts(raw)
    entries[mark.path.lstrip("/")] = b"This is not an SVG."
    receive(client, request, archive(entries), status=422)


def test_late_blocking_finding_remains_visible_and_skips_reader(client, monkeypatch):
    data = supplier()
    raw = base64.b64decode(submit(client, data)["data"])
    warnings = [issue("files", "Advice", warning=True)] * 160
    failure = issue("identity", "Late error")
    monkeypatch.setattr(inspection, "evaluate_product", lambda *a: warnings + [failure])
    result = receive(client, data["buyer"], raw)
    assert result["issues"][0] == failure and not result["passed"]
    assert result["omittedIssues"] == 11 and len(result["issues"]) == 150
    assert result["reader"]["status"] == "not-tested"


def test_reject_ambiguous_request_or_receipt_metadata(client):
    data = supplier()
    _, binary = transfer(client, data)
    entries = parts(binary)
    receive(
        client,
        dict(buyer(), name=" Extra spaces "),
        entries["product.aasx"],
        status=422,
    )
    for field_name in ("studioDelivery", "size"):
        receipt = json.loads(entries["checks.json"])
        if field_name == "studioDelivery":
            receipt[field_name] = True
        else:
            receipt["report"][field_name] = float(receipt["report"][field_name])
        edited = archive({**entries, "checks.json": compact(receipt)})
        receive(client, data["buyer"], edited, "bad.zip", status=422)


def test_mismatched_xml_namespace_in_zip_and_dangling_links(client):
    data = supplier()
    data["buyer"].update(format="xml", require=[])
    _, binary = transfer(client, data)
    entries = parts(binary)
    receipt = json.loads(entries["checks.json"])
    report = receipt["report"]
    report["target"] = report["buyer"]["target"] = "3.0"
    entries["buyer.request.json"] = compact(report["buyer"])
    report["buyerSha256"] = digest(entries["buyer.request.json"])
    entries["checks.json"] = compact(receipt)
    assert "reported version" in receive(
        client, data["buyer"], archive(entries), "edited.zip", status=422
    )
    env = data["environment"]
    env["assetAdministrationShells"][0]["submodels"][0]["keys"][0]["value"] = (
        "urn:example:missing"
    )
    result = receive(client, buyer(), compact(env), "received.json")
    assert not result["passed"] and any(
        i["group"] == "identity" for i in result["issues"]
    )


@pytest.mark.asyncio
async def test_excess_original_stops_before_reading_any_product_bytes():
    from fastapi import HTTPException, Request
    from app.routers.studio import _uploads

    count = 0

    async def stream():
        nonlocal count
        count += 1
        assert count == 1, "Do not spool the rest after an oversize original."
        return {
            "type": "http.request",
            "body": (
                b'--limit\r\nContent-Disposition: form-data; name="original"; filename="order.json"\r\n\r\n'
                + b"x" * 66000
            ),
            "more_body": True,
        }

    req = Request(
        {
            "type": "http",
            "headers": [(b"content-type", b"multipart/form-data; boundary=limit")],
        },
        stream,
    )
    with pytest.raises(HTTPException) as exc:
        await _uploads(req, {"original": 65536, "file": 200000})
    assert exc.value.status_code == 413 and count == 1
