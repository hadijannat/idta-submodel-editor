# SPDX-License-Identifier: MPL-2.0
"""No incomplete Classic downloads. Repair only exact, referenced parts in memory."""

import base64
import hashlib
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.dependencies import get_fetcher
from app.main import app
from app.schemas.form_data import SubmodelFormData
from app.services import classic_uploads
from app.services.classic_files import PackageFileError, check_package_files
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from tests.test_classic_xml import _change
from tests.test_hydrator_supplementary_files import (
    MIXED_CASE_PART,
    PNG_BYTES,
    THUMBNAIL_PART,
    _assert_conformant,
    _build_aasx,
    _supplementary_targets,
)

NEW = "/aasx/files/Drawing-01.png"
ORIGINAL = {
    "elements": {
        "Name": {"value": "product"},
        "TitleImage": {"value": MIXED_CASE_PART, "contentType": "image/png"},
    }
}
FORMATS = ["aasx", "aasx-xml"]


def _image(fmt="PNG"):
    data = BytesIO()
    Image.new("RGB", (4, 3), "white").save(data, format=fmt)
    return data.getvalue()


def _file(path=NEW, kind="image/png", data=None):
    if data is None:
        data = _image()
    return {
        "path": path,
        "contentType": kind,
        "sha256": hashlib.sha256(data).hexdigest(),
        "dataBase64": base64.b64encode(data).decode(),
    }


def _form(part=None):
    part = part or _file()
    return {
        "elements": {
            "Name": {"value": "product"},
            "TitleImage": {"value": part["path"], "contentType": part["contentType"]},
        },
        "attachments": [part],
    }


def _missing():
    return _change(
        _build_aasx(),
        "aasx/data.xml",
        lambda b: b.replace(THUMBNAIL_PART.encode(), NEW.encode()),
    )


@pytest.fixture
def client(monkeypatch):
    class Source:
        async def fetch_template_aasx(self, path):
            return _missing() if path == "published/Incomplete" else _build_aasx()

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Source)
    return TestClient(app)


@pytest.mark.parametrize("fmt", FORMATS)
def test_missing_thumbnail_detected_and_repaired_without_mutating_the_template(
    client, fmt
):
    schema = ParserService().parse_aasx_to_ui_schema(_missing())
    assert schema["fileIssues"] == [
        {"path": NEW, "expectedTypes": ["image/png"], "storedType": None}
    ]
    url = f"/api/export/Incomplete?format={fmt}"
    missing = client.post(url, json=ORIGINAL)
    assert missing.status_code == 422 and NEW in missing.json()["message"]
    report = {"template_name": "Incomplete", "format_name": fmt, "form_data": ORIGINAL}
    check = client.post("/api/conformance/check/form", json=report)
    assert check.status_code == 200 and not check.json()["passed"]
    assert NEW in check.json()["errors"][0]["message"]
    form = {**ORIGINAL, "attachments": [_file()]}
    result = client.post(url, json=form)
    assert result.status_code == 200, (
        result.text[:300] if result.status_code != 200 else ""
    )
    with ZipFile(BytesIO(result.content)) as archive:
        assert archive.read(NEW[1:]) == _image()
        assert archive.read(MIXED_CASE_PART[1:]) == PNG_BYTES
    assert sorted(_supplementary_targets(result.content)) == sorted(
        [NEW, MIXED_CASE_PART]
    )
    retry = client.post(
        "/api/conformance/check/form", json={**report, "form_data": form}
    )
    assert retry.json()["passed"], retry.json()
    assert client.post(url, json=ORIGINAL).status_code == 422


@pytest.mark.parametrize("fmt", FORMATS)
def test_authored_regular_file_round_trips_and_replaces_only_the_reference(client, fmt):
    response = client.post(f"/api/export/Complete?format={fmt}", json=_form())
    assert response.status_code == 200
    package = response.content
    with ZipFile(BytesIO(package)) as archive:
        assert archive.read(NEW[1:]) == _image()
        assert MIXED_CASE_PART[1:] not in archive.namelist()
    assert set(_supplementary_targets(package)) == {THUMBNAIL_PART, NEW}
    if fmt == "aasx":
        _assert_conformant(package)
    reopened = ParserService().parse_aasx_to_ui_schema(package)
    assert reopened["fileIssues"] == []
    assert (
        next(e for e in reopened["elements"] if e["idShort"] == "TitleImage")["value"]
        == NEW
    )


@pytest.mark.parametrize(
    "suffix,kind,data",
    [
        ("jpg", "image/jpeg", _image("JPEG")),
        ("pdf", "application/pdf", _image("PDF")),
        ("txt", "text/plain", "Überprüfung ✓".encode()),
        ("csv", "text/csv", b"name,value\npump,100\n"),
        ("json", "application/json", b'{"revision":3,"parts":[] }\n'),
        ("xml", "text/xml", b"<Unit/>"),
        ("aml", "application/xml", b'<CAEXFile SchemaVersion="3.0"/>'),
    ],
)
def test_supported_files_preserve_exact_bytes(suffix, kind, data):
    path = "/aasx/files/Notice." + suffix
    package = HydratorService().hydrate_submodel(
        _build_aasx(), _form(_file(path, kind, data))
    )
    with ZipFile(BytesIO(package)) as archive:
        assert archive.read(path[1:]) == data


@pytest.mark.parametrize(
    "suffix,kind,data",
    [
        ("png", "image/png", _image("JPEG")),
        ("jpg", "image/jpeg", _image("JPEG")[:-3]),
        ("jpg", "image/png", _image()),
        ("pdf", "application/pdf", b"%PDF-1.6\n%%EOF"),
        ("exe", "text/plain", b"x"),
        ("txt", "text/plain", b"x\x00y"),
        ("txt", "text/plain", b"\xff"),
        ("json", "application/json", b'{"field":NaN}'),
        ("xml", "application/xml", b"<!DOCTYPE Reference><Reference/>"),
        ("aml", "text/plain", b"<Reference/>"),
    ],
)
def test_reject_incomplete_or_mislabelled_uploads(suffix, kind, data):
    with pytest.raises(PackageFileError):
        HydratorService().hydrate_submodel(
            _build_aasx(), _form(_file("/aasx/files/example." + suffix, kind, data))
        )


@pytest.mark.parametrize(
    "path",
    [
        "document.png",
        "/../file.png",
        "/a/./b.png",
        "/a//b.png",
        "/a\\b.png",
        "/a/%2e/file.png",
        "/a/b?.png",
        "/a/b#.png",
        "/a/b\x00.png",
        "/a/_rels/title.png",
        "/aasx/data.xml",
        "/aasx/Data.JSON",
        "https://example.test/a.png",
        THUMBNAIL_PART,
        THUMBNAIL_PART.lower(),
        MIXED_CASE_PART,
    ],
)
def test_reject_ambiguous_names_control_parts_and_replacements(path):
    with pytest.raises(ValueError):
        HydratorService().hydrate_submodel(_build_aasx(), _form(_file(path)))


@pytest.mark.parametrize("change", ["extra", "type", "duplicate", "encoding", "digest"])
def test_failed_batch_has_a_row_and_no_partial_zip(client, change, caplog):
    bad = _form()
    first = bad["attachments"][0]
    if change == "extra":
        bad["attachments"].append(_file("/aasx/orphan.png"))
    elif change == "type":
        bad["elements"]["TitleImage"]["contentType"] = "image/jpeg"
    elif change == "duplicate":
        bad["attachments"].append(first)
    elif change == "encoding":
        first["dataBase64"] = "sensitive ?invalid"
    else:
        first["sha256"] = "a" * 64
    response = client.post(
        "/api/export/batch",
        json=[
            {"template_name": "Complete", "filename": "one.aasx", "form_data": _form()},
            {"template_name": "Complete", "filename": "two.aasx", "form_data": bad},
        ],
    )
    assert response.status_code == 422
    assert response.json()["detail"]["row"] == 2
    assert first["dataBase64"] not in response.text + caplog.text
    assert "content-disposition" not in response.headers


def test_corrupt_json_based_aasx_is_detected():
    h = HydratorService()
    objects, files = h.hydrate_to_stores(_build_aasx(), _form())
    result = h.serialize_stores_to_aasx(objects, files)
    altered = _change(result, NEW[1:], lambda b: b + b"!")
    with pytest.raises(PackageFileError, match="changed an attachment"):
        check_package_files(altered, objects, files)


def test_partial_edit_preserves_omitted_file_but_lets_the_author_clear_it(client):
    url = "/api/export/Complete"

    def package(**fields):
        form = SubmodelFormData(elements={"TitleImage": fields})
        return HydratorService().hydrate_submodel(_build_aasx(), form.for_hydration())

    assert MIXED_CASE_PART in _supplementary_targets(package(contentType="image/png"))
    assert MIXED_CASE_PART not in _supplementary_targets(package(value=None))
    conflict = client.post(
        url,
        json={
            "elements": {
                "Name": {"value": "product"},
                "TitleImage": {"value": MIXED_CASE_PART, "contentType": "image/jpeg"},
            }
        },
    )
    assert (
        conflict.status_code == 422
        and "stored media type" in conflict.json()["message"]
    )


def test_model_only_paths_refuse_attached_bytes_and_allow_explicit_remote_links(client):
    for path in [
        "/api/export/Complete?format=json",
        "/api/export/Complete?format=pdf",
        "/api/editor/hydrate/Complete/json",
        "/api/editor/validate/Complete",
    ]:
        assert client.post(path, json=_form()).status_code == 422
    assert (
        client.post(
            "/api/conformance/check/form",
            json={
                "template_name": "Complete",
                "form_data": _form(),
                "format_name": "json",
            },
        ).status_code
        == 422
    )
    external = {
        "elements": {
            "Name": {"value": "product"},
            "TitleImage": {"value": "https://example.invalid/unavailable.png"},
        }
    }
    response = client.post("/api/export/Complete", json=external)
    assert response.status_code == 200
    assert _supplementary_targets(response.content) == [THUMBNAIL_PART]


def test_form_validation_does_not_echo_bytes_or_log_private_data(client, caplog):
    payload = _form()
    assert payload["attachments"][0]["dataBase64"] not in repr(
        SubmodelFormData(**payload)
    )
    payload["attachments"][0]["sha256"] = "invalid"
    response = client.post("/api/export/Complete", json=payload)
    assert response.status_code == 422
    assert "input" not in response.json()["detail"]["errors"][0]
    assert payload["attachments"][0]["dataBase64"] not in response.text + caplog.text


def test_aggregate_and_streaming_bounds_apply_before_processing(monkeypatch, client):
    monkeypatch.setattr(classic_uploads, "MAX_ATTACHMENT_TOTAL", len(_image()) - 1)
    result = client.post("/api/export/Complete", json=_form())
    assert result.status_code == 422 and "20 MiB" in result.json()["message"]
    monkeypatch.setattr(
        "app.routers.classic_forms.get_settings",
        lambda: SimpleNamespace(max_upload_size_mb=1),
    )
    for url in [
        "/api/export/Complete",
        "/api/export/batch",
        "/api/editor/hydrate/Complete",
        "/api/editor/validate/Complete",
        "/api/conformance/check/form",
    ]:
        response = client.post(
            url,
            headers={"content-type": "application/json"},
            content=iter((b" " * (1024 * 1024), b"{}")),
        )
        assert response.status_code == 413, (
            url,
            response.status_code,
            response.text[:120],
        )


def test_template_reader_preserves_an_unassigned_entity_and_checks_its_files():
    from tests.test_aasx_reader_templates import NS, SELF_MANAGED_ENTITY

    def add_placeholder(xml):
        node = b"</aas:submodelElements>"
        assert node in xml
        element = SELF_MANAGED_ENTITY.replace("<entity>", f'<entity xmlns="{NS}">')
        return xml.replace(node, element.encode() + node)

    source = _change(_build_aasx(), "aasx/data.xml", add_placeholder)
    package = HydratorService().hydrate_submodel(source, {}, output_kind="template")
    schema = ParserService().parse_aasx_to_ui_schema(package)
    assert "EntryNode" in [element["idShort"] for element in schema["elements"]]
    assert set(_supplementary_targets(package)) == {THUMBNAIL_PART, MIXED_CASE_PART}
    with pytest.raises(PackageFileError, match="missing"):
        HydratorService().hydrate_submodel(_missing(), {}, output_kind="template")
    with pytest.raises(PackageFileError, match="could not verify"):
        HydratorService().hydrate_submodel(source, {}, output_kind="instance")
