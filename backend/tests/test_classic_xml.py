# SPDX-License-Identifier: MPL-2.0
"""Classic XML must preserve the complete model and package, or fail before download."""

from __future__ import annotations

import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from aas_core3_1 import jsonization, xmlization
from app.dependencies import get_fetcher
from app.main import app
from app.services.classic_xml import XmlExportError, check_xml_output
from app.services.hydrator import HydratorService
from app.utils.aas_verification import v31
from basyx.aas import model
from basyx.aas.adapter import aasx
from fastapi.testclient import TestClient

from tests.test_export_batch import example, item
from tests.test_hydrator_supplementary_files import (
    MIXED_CASE_PART,
    PNG_BYTES,
    THUMBNAIL_BYTES,
    THUMBNAIL_PART,
    _build_aasx,
    _supplementary_targets,
)


@pytest.fixture
def client(monkeypatch):
    class Source:
        async def fetch_template_aasx(self, path):
            return example() if path == "published/Drive" else _build_aasx()

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Source)
    return TestClient(app)


def _environment(data):
    with ZipFile(BytesIO(data)) as archive:
        assert "aasx/data.json" not in archive.namelist()
        xml = archive.read("aasx/data.xml")
    model = xmlization.environment_from_str(xml.decode())
    assert not list(v31.verify(model))
    return jsonization.to_jsonable(model)


def test_checked_xml_keeps_the_extension_and_exact_model(client):
    form = item()["form_data"]
    response = client.post("/api/export/Drive?format=aasx-xml", json=form)
    assert response.status_code == 200, response.text[:200]
    assert (
        response.headers["content-disposition"] == 'attachment; filename="Drive.aasx"'
    )
    default = client.post("/api/export/Drive", json=form)
    assert response.headers["content-type"] == default.headers["content-type"]
    with ZipFile(BytesIO(default.content)) as archive:
        original = json.loads(archive.read("aasx/data.json"))
    original["submodels"][0].setdefault("kind", "Instance")
    model = _environment(response.content)
    assert model == original
    submodel = model["submodels"][0]
    assert submodel["submodelElements"][0]["value"] == str(2**53 + 1)
    assert (
        model["assetAdministrationShells"][0]["submodels"][0]["keys"][0]["value"]
        == submodel["id"]
    )


def test_batch_can_mix_encodings_and_remains_atomic(client):
    rows = [
        item(),
        item(2, format="aasx-xml"),
        item(3, format="aasx-xml", filename="Custom.AASX"),
    ]
    response = client.post("/api/export/batch", json=rows)
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as archive:
        assert archive.namelist() == ["Drive_0.aasx", "Drive_1.aasx", "Custom.AASX"]
        product = _environment(archive.read("Drive_1.aasx"))
        assert product["submodels"][0]["id"] == "urn:test:drive:2"
    for filename in ["Custom.aasx-xml", "Drive_0.aasx", "Custom.xml"]:
        rows[-1]["filename"] = filename
        error = client.post("/api/export/batch", json=rows)
        assert error.status_code == 422
        assert error.headers["content-type"].startswith("application/json")


@pytest.mark.parametrize("with_shell", [True, False])
def test_xml_and_supplementary_files_follow_their_relationships(with_shell):
    data = HydratorService().hydrate_submodel(
        _build_aasx(with_shell),
        {"elements": {"Name": {"value": "Füllung & 油"}}},
        write_json=False,
    )
    obj = _environment(data)
    assert obj["submodels"][0]["submodelElements"][1]["value"] == "Füllung & 油"
    expected = {MIXED_CASE_PART: PNG_BYTES}
    if with_shell:
        expected[THUMBNAIL_PART] = THUMBNAIL_BYTES
    assert set(_supplementary_targets(data)) == set(expected)
    with ZipFile(BytesIO(data)) as archive:
        for name, value in expected.items():
            assert archive.read(name[1:]) == value


@pytest.mark.parametrize("fmt", ["json", "aasx", "aasx-xml"])
def test_verify_the_actual_encoding_including_json_text(client, fmt):
    response = client.post("/api/conformance/check/form", json=item(format_name=fmt))
    assert response.status_code == 200, response.text[:500]
    report = response.json()
    assert report["format"] == fmt
    assert report["passed"] and not report["errors"], report
    if fmt == "aasx-xml":
        assert "aas-core3.1" in report["engine_version"]
        assert "BaSyx" in report["engine_version"]


def _change(data, part, transform):
    result = BytesIO()
    with ZipFile(BytesIO(data)) as original, ZipFile(result, "w") as new:
        for k in original.namelist():
            content = original.read(k)
            new.writestr(k, transform(content) if k == part else content)
    return result.getvalue()


def test_refuse_changed_model_or_file_bytes():
    hydrator = HydratorService()
    objects, files = hydrator.hydrate_to_stores(_build_aasx(), {})
    expected = hydrator.serialize_stores_to_json(objects)
    data = hydrator.serialize_stores_to_aasx(objects, files, write_json=False)
    for part, transform, message in [
        (
            "aasx/data.xml",
            lambda b: b.replace(b"original", b"changed"),
            "read-back differs",
        ),
        (MIXED_CASE_PART[1:], lambda b: b + b"!", "changed an attachment"),
        (THUMBNAIL_PART[1:], lambda b: b + b"!", "changed an attachment"),
    ]:
        changed = _change(data, part, transform)
        with pytest.raises(XmlExportError, match=message):
            check_xml_output(changed, expected, objects, files)


def test_unreadable_xml_is_never_an_approved_package(client, monkeypatch):
    def failed(*args):
        raise XmlExportError("Independently reopened values differ.")

    monkeypatch.setattr("app.services.hydrator.check_xml_output", failed)
    report = client.post(
        "/api/conformance/check/form", json=item(format_name="aasx-xml")
    )
    assert report.status_code == 200
    assert report.json()["passed"] is False
    assert "reopened values" in report.json()["errors"][0]["message"]
    response = client.post(
        "/api/export/Drive?format=aasx-xml", json=item()["form_data"]
    )
    assert response.status_code == 422
    batch = client.post("/api/export/batch", json=[item(), item(2, format="aasx-xml")])
    assert batch.status_code == 422
    assert batch.json()["detail"]["row"] == 2


def _blob_stores(payload: bytes | None):
    files = aasx.DictSupplementaryFileContainer()
    path = "/aasx/files/Source.xml"
    # The attachment resembles the generated model. It must remain byte-exact.
    content = b'<blob xmlns="https://admin-shell.io/aas/3/1"><value/></blob>'
    files.add_file(path, BytesIO(content), "application/xml")
    group = model.SubmodelElementCollection(
        id_short="Readings",
        value=(
            model.Blob(id_short="Optional", content_type="application/json", value=payload),
            model.Blob(id_short="Bytes", content_type="application/octet-stream", value=b"\0\xff"),
            model.File(id_short="Original", content_type="application/xml", value=path),
        ),
    )
    sm = model.Submodel(id_="urn:test:binary", id_short="Binary", submodel_element=(group,))
    return model.DictObjectStore([sm]), files, path, content


def test_xml_omits_only_an_absent_blob_value_and_keeps_the_xml_attachment():
    objects, files, path, content = _blob_stores(None)
    service = HydratorService()
    expected = json.loads(service.serialize_stores_to_json(objects))
    expected["submodels"][0].setdefault("kind", "Instance")
    data = service.serialize_stores_to_aasx(objects, files, write_json=False)
    actual = _environment(data)
    assert actual == expected
    items = actual["submodels"][0]["submodelElements"][0]["value"]
    assert "value" not in items[0] and items[0]["contentType"] == "application/json"
    assert items[1]["value"] == "AP8="
    with ZipFile(BytesIO(data)) as archive:
        assert archive.read(path[1:]) == content
    # The standard JSON package must still contain the original JSON model.
    with ZipFile(BytesIO(service.serialize_stores_to_aasx(objects, files))) as archive:
        assert archive.read(path[1:]) == content
        assert json.loads(archive.read("aasx/data.json")) == json.loads(
            service.serialize_stores_to_json(objects)
        )


def test_xml_never_silently_converts_a_zero_byte_blob_into_an_absent_value():
    objects, files, _, _ = _blob_stores(b"")
    service = HydratorService()
    obj = json.loads(service.serialize_stores_to_json(objects))
    assert obj["submodels"][0]["submodelElements"][0]["value"][0]["value"] == ""
    with pytest.raises(XmlExportError):
        service.serialize_stores_to_aasx(objects, files, write_json=False)


def test_xml_correction_is_scoped_to_empty_values_of_aas_blobs():
    from app.utils.aas_xml_output import omit_absent_blob_values

    prefix = b'<environment xmlns="https://admin-shell.io/aas/3/1">'
    suffix = b"</environment>"
    untouched = (
        b"<property><value/></property>"
        b"<blob><value>IA==</value></blob>"
        b"<blob><value> </value></blob>"
        b'<blob><value flag="keep"/></blob>'
        b'<blob xmlns="urn:external"><value/></blob>'
        b"<blob><value><entry/></value></blob>"
    )
    before = prefix + untouched + suffix
    assert omit_absent_blob_values(before) == before
    empty = b"<blob><value/><contentType>text/plain</contentType></blob>"
    corrected = omit_absent_blob_values(prefix + empty + untouched + suffix)
    assert b"<blob><contentType>text/plain</contentType></blob>" in corrected
    assert untouched in corrected
    assert omit_absent_blob_values(corrected) == corrected
