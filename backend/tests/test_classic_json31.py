# SPDX-License-Identifier: MPL-2.0
"""Explicit AAS 3.1 JSON checks must apply to the actual downloadable bytes."""

import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from aas_core3_1 import jsonization
from app.services.hydrator import HydratorService
from app.utils.aas_verification import v31

from tests import test_export_batch as batch_cases
from tests.test_classic_xml import _change
from tests.test_export_batch import example, item
from tests.test_hydrator_supplementary_files import (
    MIXED_CASE_PART,
    PNG_BYTES,
    THUMBNAIL_BYTES,
    THUMBNAIL_PART,
    _build_aasx,
)

endpoint = batch_cases.endpoint
FORMATS = ("json-3.1", "aasx-json-3.1")


@pytest.mark.parametrize("fmt", FORMATS)
def test_checked_json_routes_verify_the_selected_encoding(endpoint, fmt, monkeypatch):
    client, _ = endpoint

    def unexpected(*args):
        pytest.fail("The AAS 3.0 CLI cannot check a 3.1 selection")

    monkeypatch.setattr("app.routers.conformance.run_conformance_check", unexpected)
    verify = client.post("/api/conformance/check/form", json=item(format_name=fmt))
    assert verify.status_code == 200, verify.text[:400]
    result = verify.json()
    assert result["format"] == fmt and result["passed"] and not result["errors"]
    assert "aas-core3.1" in result["engine_version"]
    is_package = fmt.startswith("aasx")
    assert ("BaSyx" in result["engine_version"]) == is_package
    form = item()["form_data"]
    response = client.post("/api/export/Drive", params={"format": fmt}, json=form)
    assert response.status_code == 200, response.text[:400]
    ext = "aasx" if is_package else "json"
    assert (
        response.headers["content-disposition"] == f'attachment; filename="Drive.{ext}"'
    )
    raw = response.content
    if is_package:
        with ZipFile(BytesIO(raw)) as archive:
            assert "aasx/data.xml" not in archive.namelist()
            raw = archive.read("aasx/data.json")
    else:
        assert response.headers["content-type"] == "application/json"
    doc = json.loads(raw)
    legacy = client.post("/api/export/Drive?format=json", json=form)
    assert doc == legacy.json()
    assert not list(v31.verify(jsonization.environment_from_jsonable(doc)))
    assert doc["submodels"][0]["submodelElements"][0]["value"] == str(2**53 + 1)


def test_batch_keeps_user_extensions_and_all_or_none(endpoint):
    client, _ = endpoint
    entries = [
        item(format="json-3.1"),
        item(2, format="aasx-json-3.1"),
        item(3, format="json-3.1", filename="Model.JSON"),
        item(4, format="aasx-xml"),
    ]
    reply = client.post("/api/export/batch", json=entries)
    assert reply.status_code == 200, reply.text[:200]
    with ZipFile(BytesIO(reply.content)) as archive:
        assert archive.namelist() == [
            "Drive_0.json",
            "Drive_1.aasx",
            "Model.JSON",
            "Drive_3.aasx",
        ]
        with ZipFile(BytesIO(archive.read("Drive_1.aasx"))) as inner:
            record = json.loads(inner.read("aasx/data.json"))
            assert record["submodels"][0]["id"] == "urn:test:drive:2"
    entries[2]["filename"] = "Invalid.json-3.1"
    error = client.post("/api/export/batch", json=entries)
    assert error.status_code == 422 and error.headers["content-type"].startswith(
        "application/json"
    )


@pytest.mark.parametrize("fmt", FORMATS)
def test_aas31_verification_is_a_gate_for_export_form_and_batch(
    endpoint, monkeypatch, fmt
):
    client, _ = endpoint
    original = v31.verify
    seen = []

    def issues(model):
        seen.append(model)
        yield from original(model)
        for _ in range(10):
            yield type(
                "Issue",
                (),
                {"path": "submodels[0].id_short", "cause": "Example failure"},
            )()

    monkeypatch.setattr(v31, "verify", issues)
    result = client.post("/api/conformance/check/form", json=item(format_name=fmt))
    assert result.status_code == 200, result.text[:300]
    assert not result.json()["passed"]
    assert "Example failure" in result.json()["errors"][0]["message"]
    single = client.post(
        "/api/export/Drive", params={"format": fmt}, json=item()["form_data"]
    )
    assert single.status_code == 422 and "Example failure" in single.text
    assert single.text.count("Example failure") <= 5
    batch = client.post("/api/export/batch", json=[item(), item(2, format=fmt)])
    assert batch.status_code == 422 and batch.json()["detail"]["row"] == 2
    assert len(seen) == 3
    for legacy in ("json", "aasx"):
        assert (
            client.post(
                "/api/export/Drive", params={"format": legacy}, json=item()["form_data"]
            ).status_code
            == 200
        )
    assert len(seen) == 3


@pytest.mark.parametrize("shell", [False, True])
def test_actual_files_and_reference_model_are_checked(shell):
    from app.services.classic_json import JsonExportError, check_json_package

    service = HydratorService()
    form = {"elements": {"Name": {"value": "Füllung & 油"}}}
    objects, files = service.hydrate_to_stores(_build_aasx(shell), form)
    data = service.serialize_stores_to_aasx(objects, files, verify_json=True)
    reference = service.serialize_stores_to_json(objects)
    with ZipFile(BytesIO(data)) as archive:
        assert archive.read(MIXED_CASE_PART[1:]) == PNG_BYTES
        if shell:
            assert archive.read(THUMBNAIL_PART[1:]) == THUMBNAIL_BYTES
    for part in [MIXED_CASE_PART, *([THUMBNAIL_PART] if shell else [])]:
        changed = _change(data, part[1:], lambda b: b + b"!")
        with pytest.raises(JsonExportError, match="changed an attachment"):
            check_json_package(changed, reference, objects, files)
    altered = json.loads(reference)
    altered["submodels"][0]["submodelElements"][1]["value"] = "Changed"
    changed = _change(data, "aasx/data.json", lambda _: json.dumps(altered).encode())
    with pytest.raises(JsonExportError, match="differs"):
        check_json_package(changed, reference, objects, files)


@pytest.mark.parametrize(
    "alter", ["lost", "duplicate", "invalid", "idShort", "unreadable"]
)
def test_checked_model_refuses_loss_and_invalid_inputs(alter):
    from app.services.classic_json import JsonExportError, check_json_output

    source = HydratorService().hydrate_to_json(example(), item()["form_data"])
    doc = json.loads(source)
    if alter == "lost":
        doc["submodels"][0]["undocumented"] = "must not disappear"
    elif alter == "idShort":
        doc["submodels"][0]["idShort"] = "X"
    elif alter == "invalid":
        doc["submodels"][0]["kind"] = "not-a-kind"
    text = json.dumps(doc)
    if alter == "duplicate":
        text = '{"submodels":[],' + text[1:]
    if alter == "unreadable":
        text = "{"
    with pytest.raises(JsonExportError) as failure:
        check_json_output(text)
    if alter == "idShort":
        assert "id_short" in str(failure.value)


def test_strict_package_reopens_even_without_supplementary_files(monkeypatch):
    from app.services.classic_files import PackageFileError
    from app.services.classic_json import JsonExportError

    def unreadable(*args, **kwargs):
        raise PackageFileError(
            "The AASX reader could not recover all model identifiers."
        )

    monkeypatch.setattr("app.services.classic_json.check_package_files", unreadable)
    with pytest.raises(JsonExportError, match="model identifiers"):
        HydratorService().hydrate_submodel(
            example(), item()["form_data"], verify_json=True
        )
