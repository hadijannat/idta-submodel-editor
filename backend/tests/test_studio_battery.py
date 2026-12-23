# SPDX-License-Identifier: MPL-2.0
"""A complete eight-guide order through issuance, delivery and buyer inspection."""

from __future__ import annotations

import json
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pdfplumber
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import handoff
from app.services.studio.inspection import inspect_receipt
from app.services.studio.models import compact, definitions_for
from app.services.studio.package import archive as repack
from app.services.studio.safety import StudioError, digest

from .studio_battery import (
    CASES,
    FIXTURES,
    ORIGINAL,
    build,
    exercise,
    post,
)
from .test_studio_published import combined_product

CODES = (
    ["02035-1@1.0.1"] + [f"02035-{i}@1.0.2" for i in range(2, 8)] + ["02099-1@1.0.2"]
)
ASSETS = ["serial-label.svg", "handover.pdf", "loopline-logo.svg", "pack-outline.svg"]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as service:
        yield service


def test_one_shell_and_explicit_definition_choices_are_independent_of_merge_order(
    client,
):
    env = build()["environment"]
    (shell,) = env["assetAdministrationShells"]
    links = [ref["keys"][0]["value"] for ref in shell["submodels"]]
    assert links == [sm["id"] for sm in env["submodels"]]
    assert len(set(links)) == 8
    definitions = {cd["id"]: cd for cd in env["conceptDescriptions"]}
    assert len(definitions) == len(env["conceptDescriptions"]) == 190
    expected = {
        "0173-1#02-AAO099#004": CODES[1],
        "urn:samm:io.admin-shell.idta.batterypass.technical_data:1.0.0#manufacturerIdentifier": CODES[
            0
        ],
    }
    other, conflicts = combined_product(list(reversed(CODES)))
    env = other["environment"]
    opposite = {cd["id"]: cd for cd in env["conceptDescriptions"]}
    assert conflicts == set(expected)
    for key, code in expected.items():
        assert definitions[key] != opposite[key]
        assert definitions[key] in definitions_for(code)
    # Rebuild from the last guide first, leaving the buyer's own order intact.
    payload = build(*CASES[0], reverse=True)
    merged = payload["environment"]["conceptDescriptions"]
    assert {cd["id"]: cd for cd in merged} == definitions
    _, _, _, _, inspected = exercise(client, *CASES[0], payload=payload)
    assert inspected["definitions"] == 190
    assert inspected["templates"] == [code.split("@")[0] for code in reversed(CODES)]
    assert sum(r["passed"] for g in inspected["requirements"] for r in g["rules"]) == 18


def assert_raw_model(package, target, fmt):
    """Read the physical XML or JSON directly, independent of Studio's codecs."""
    env = build(target, fmt)["environment"]
    if fmt == "aasx-json":
        assert json.loads(package.read("aasx/data.json")) == env
        return
    root = ET.fromstring(package.read("aasx/data.xml"))
    ns = {"": "https://admin-shell.io/aas/3/1"}
    shells = root.findall("assetAdministrationShells/assetAdministrationShell", ns)
    (shell,) = shells
    assert (
        shell.findtext("id", namespaces=ns) == env["assetAdministrationShells"][0]["id"]
    )
    expected = env["submodels"]
    links = shell.findall("submodels/reference/keys/key/value", ns)
    assert [link.text for link in links] == [sm["id"] for sm in expected]
    rows = root.findall("submodels/submodel", ns)
    assert len(rows) == 8
    for index, field, expected_value in [
        (0, "SerialNumber", "LL48-0007"),
        (7, "digitalProductPassportId", "urn:example:dpp:ll48-0007"),
    ]:
        properties = rows[index].findall("submodelElements/property", ns)
        (item,) = (
            el for el in properties if el.findtext("idShort", namespaces=ns) == field
        )
        assert item.findtext("value", namespaces=ns) == expected_value
    for row, source in zip(rows, expected, strict=True):
        assert row.findtext("id", namespaces=ns) == source["id"]
        keys = row.findall("semanticId/keys/key/value", ns)
        assert [k.text for k in keys] == [
            k["value"] for k in source["semanticId"]["keys"]
        ]


@pytest.mark.parametrize("target,fmt", CASES)
def test_issue_review_deliver_reopen_and_independently_inspect(client, target, fmt):
    original, product, archive, review, report = exercise(client, target, fmt)
    buyer = json.loads(original)
    assert [g["guide"] for g in buyer["guides"]] == CODES
    assert (FIXTURES / "buyer.request.json").read_bytes() == ORIGINAL
    assert buyer == dict(json.loads(ORIGINAL), target=target, format=fmt)
    assert report["enclosed"] == report["buyer"] == buyer
    assert report["input"]["sha256"] == digest(archive)
    assert report["buyerSha256"] == review["buyerSha256"]
    assert report["templates"] == [code.split("@")[0] for code in CODES]
    assert [
        s["number"] + "@" + s["version"] for s in report["templateSources"]
    ] == CODES

    # Compare independently retained files to both the physical AASX and
    # the reported hashes, even if a supplier changes its own manifest.
    files = {f"/aasx/files/{n}": (FIXTURES / n).read_bytes() for n in ASSETS}
    expected = {name: digest(raw) for name, raw in files.items()}
    assert len(set(expected.values())) == 4
    with ZipFile(BytesIO(archive)) as delivery:
        assert json.loads(delivery.read("buyer.request.json")) == buyer
        assert delivery.read("product.aasx") == product
    with ZipFile(BytesIO(product)) as z:
        assert_raw_model(z, target, fmt)
        assert {p: z.read(p.lstrip("/")) for p in files} == files
    with pdfplumber.open(BytesIO(files["/aasx/files/handover.pdf"])) as pdf:
        (page,) = pdf.pages
        text = page.extract_text()
        assert all(
            term in text for term in ("LL48-HO-07", "LL48-0007", "Fictional document")
        )

    bare = inspect_receipt(product, "aasx", original)
    assert bare["requestMatch"] == "bare"
    for got in [report, bare]:
        assert got["passed"] and got["sha256"] == digest(product)
        assert got["original"]["sha256"] == digest(original)
        assert (got["format"], got["target"]) == (fmt, target)
        assert got["definitions"] == 190
        assert got["reader"]["status"] == "passed"
        assert got["reader"]["attachments"] == 4
        for match in ("attachmentsMatch", "identifiersMatch", "modelMatches"):
            assert got["reader"][match]
        assert {part["path"]: part["sha256"] for part in got["parts"]} == expected
        groups = got["requirements"]
        assert [g["guide"] for g in groups] == CODES
        assert all(g["matches"] == 1 for g in groups)
        rules = [r for g in groups for r in g["rules"]]
        assert len(rules) == 18 and all(r["passed"] and r["checked"] for r in rules)
        assert {i["severity"] for i in got["issues"]} == {"warning"}
        assert {i["path"] for i in got["issues"]} == {"submodels[4]", "submodels[5]"}
        assert "stateOfCharge" in str(got["issues"])
        assert "MaterialComposition" in str(got["issues"])

    # Use a separately supplied original, never the terms found in the ZIP.
    buyer["guides"][-1]["rules"][0]["values"] = ["urn:example:dpp:other"]
    mismatch = inspect_receipt(archive, "zip", compact(buyer))
    assert not mismatch["passed"] and mismatch["requestMatch"] == "different"
    assert not mismatch["requirements"][-1]["rules"][0]["passed"]


@pytest.mark.parametrize("i", range(4))
def test_review_rejects_missing_file(client, i):
    payload = build()
    path = payload["files"].pop(i)["path"]
    body = post(client, "review", payload)
    assert not body["ready"] and "data" not in body
    assert any(
        item["severity"] == "error"
        and item["group"] == "files"
        and path in item["message"]
        for item in body["issues"]
    )


CONFLICT = "conflicting original definitions"
OMITTED = "omitted definitions"


@pytest.mark.parametrize(
    "guide,msg",
    [
        ([0, 3], CONFLICT),
        ([1, 3], CONFLICT),
        (list(range(8)), CONFLICT),
        ([4], OMITTED),
        ([5], OMITTED),
    ],
)
def test_issue_rejects_bad_definitions(client, guide, msg):
    order = json.loads(ORIGINAL)
    order["guides"] = [order["guides"][i] for i in guide]
    order["require"].append("definitions")
    before = compact(order)
    for endpoint in ("validate", "issue"):
        response = client.post(f"/api/studio/requirements/{endpoint}", json=order)
        assert response.status_code == 422 and msg in response.text
    with pytest.raises(StudioError, match=msg):
        handoff.deliver(build() | {"buyer": order}, set())
    assert compact(order) == before


@pytest.mark.parametrize("i", range(8), ids=CODES)
def test_missing_submodel_blocks_even_when_the_shell_links_are_consistent(client, i):
    payload = build()
    env = payload["environment"]
    env["submodels"].pop(i)
    env["assetAdministrationShells"][0]["submodels"].pop(i)
    report = post(client, "review", payload)
    assert not report["ready"] and "data" not in report
    assert any(
        issue["group"] == "buyer"
        and issue["severity"] == "error"
        and issue["path"] == CODES[i]
        for issue in report["issues"]
    )


def test_wrong_release_pin_blocks_issue_and_reinspection(client):
    order = json.loads(ORIGINAL)
    order["guides"][2]["releaseHash"] = "0" * 64
    response = client.post("/api/studio/requirements/issue", json=order)
    assert response.status_code == 422 and "version and hash" in response.text
    _, _, archive, _, _ = exercise(client, *CASES[0])
    with pytest.raises(StudioError, match="version and hash"):
        inspect_receipt(archive, "zip", compact(order))


def test_changed_serial_and_stale_review_cannot_be_delivered(client):
    payload = build()
    review = post(client, "review", payload)
    payload.update(
        expectedSha256=review["sha256"], expectedBuyerSha256=review["buyerSha256"]
    )
    fields = payload["environment"]["submodels"][0]["submodelElements"]
    serial = next(el for el in fields if el["idShort"] == "SerialNumber")
    serial["value"] = "LL48-0008"
    refusal = post(client, "review", payload)
    assert not refusal["ready"] and "data" not in refusal
    assert any("SerialNumber" in issue["message"] for issue in refusal["issues"])
    serial["value"] = "LL48-0007"
    # Same valid order, different product bytes after the review.
    payload["environment"]["assetAdministrationShells"][0]["idShort"] = "RevisedPack"
    assert post(client, "review", payload)["ready"]
    with pytest.raises(StudioError, match="reviewed file has changed"):
        handoff.deliver(payload, set())


def test_legacy_30_xml_request_remains_intact_and_cannot_be_fulfilled(client):
    payload = build("3.0", "aasx-xml")
    buyer = payload["buyer"]
    assert post(client, "requirements/validate", buyer) == buyer
    response = client.post("/api/studio/requirements/issue", json=buyer)
    assert response.status_code == 422 and "BaSyx" in response.text
    report = post(client, "review", payload)
    assert report["buyer"] == buyer
    assert not report["ready"] and "data" not in report
    assert report["reader"]["status"] == "unreadable"
    assert any(
        issue["group"] == "buyer" and "BaSyx" in issue["message"]
        for issue in report["issues"]
    )


@pytest.fixture(scope="module", params=CASES)
def received(client, request):
    order, _, archive, _, _ = exercise(client, *request.param)
    return order, archive


def test_original_formatting_and_ambiguous_request_are_distinct(received):
    original, archive = received
    alternate = compact(json.loads(original)) + b"\n\n"
    assert digest(alternate) != digest(original)
    report = inspect_receipt(archive, "zip", alternate)
    assert report["passed"] and report["requestMatch"] == "matched"
    assert report["original"]["sha256"] == digest(alternate)
    duplicate = b'{"schemaVersion":2,' + alternate[1:]
    with pytest.raises(StudioError, match="repeated keys"):
        inspect_receipt(archive, "zip", duplicate)


def _members(data):
    with ZipFile(BytesIO(data)) as z:
        return {name: z.read(name) for name in z.namelist()}


@pytest.mark.parametrize("change", ["missing", "wrong-media", "wrong-serial"])
def test_buyer_rechecks_even_when_sender_recalculates_product_hash(received, change):
    original, archive = received
    outside = _members(archive)
    inside = _members(outside["product.aasx"])
    document = "aasx/files/handover.pdf"
    if change == "missing":
        del inside[document]
    elif change == "wrong-media":
        inside[document] = inside["aasx/files/serial-label.svg"]
    else:
        path = "aasx/data.xml" if "aasx/data.xml" in inside else "aasx/data.json"
        assert b"LL48-0007" in inside[path]
        inside[path] = inside[path].replace(b"LL48-0007", b"LL48-0008")
    product = repack(inside)
    receipt = json.loads(outside["checks.json"])
    assert receipt["report"]["ready"]
    receipt["report"].update(sha256=digest(product), size=len(product))
    parts = receipt["report"]["parts"]
    # The receipt lists supplementary files only. The model is covered by
    # the product digest above, with no separate JSON/XML entry to amend.
    assert {row["path"] for row in parts} == {"/aasx/files/" + name for name in ASSETS}
    (part,) = (record for record in parts if record["path"] == "/" + document)
    if change == "missing":
        parts.remove(part)
    elif change == "wrong-media":
        part.update(sha256=digest(inside[document]), size=len(inside[document]))
    altered = repack(
        outside | {"product.aasx": product, "checks.json": compact(receipt)}
    )
    if change == "wrong-media":
        with pytest.raises(StudioError, match="complete PDF"):
            inspect_receipt(altered, "zip", original)
        return
    report = inspect_receipt(altered, "zip", original)
    assert report["requestMatch"] == "matched" and not report["passed"]
    assert report["sha256"] == digest(product)
    reason = "handover.pdf" if change == "missing" else "SerialNumber"
    assert any(
        reason in issue["message"] and issue["severity"] == "error"
        for issue in report["issues"]
    )
