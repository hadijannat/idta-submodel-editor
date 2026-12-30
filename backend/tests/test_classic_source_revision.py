# SPDX-License-Identifier: MPL-2.0
"""A selection must cover the exact package used for validation and export."""

import hashlib
from io import BytesIO
from zipfile import ZipFile

import pytest
from app.dependencies import get_fetcher, get_pdf_service
from app.routers import export
from app.main import app
from fastapi.testclient import TestClient

from tests.test_export_batch import example, item

FORMATS = ["json", "json-3.1", "aasx", "aasx-json-3.1", "aasx-xml"]


@pytest.fixture
def reviewed(monkeypatch):
    class Source:
        content = example()

        async def fetch_template_aasx(self, path):
            assert path == "published/Drive/1.0"
            return self.content

        async def describe_template(self, path):
            return {"name": "Drive", "status": "published", "version": "1.0"}

    source = Source()
    monkeypatch.setitem(app.dependency_overrides, get_fetcher, lambda: source)
    client = TestClient(app)
    schema = client.get("/api/editor/templates/Drive/schema?version=1.0")
    assert schema.status_code == 200
    digest = schema.json()["templateSha256"]
    assert digest == hashlib.sha256(source.content).hexdigest()
    form = {**item()["form_data"], "templateSha256": digest}
    return client, source, form


def replace_package(source):
    archive = BytesIO(source.content)
    with ZipFile(archive, "a") as package:
        package.comment = b"Same release, same fields, different verified package"
    source.content = archive.getvalue()


def held(response):
    assert response.status_code == 422
    assert "source package changed" in response.text.lower()
    assert "Classic-Form-Version" not in response.headers
    assert "content-disposition" not in response.headers


@pytest.mark.parametrize("fmt", FORMATS)
def test_same_version_cannot_replace_the_reviewed_package(reviewed, fmt):
    client, source, form = reviewed
    url = f"/api/export/Drive?version=1.0&format={fmt}"
    accepted = client.post(url, json=form, headers={"Origin": "http://localhost:5173"})
    assert accepted.status_code == 200, accepted.text[:250]
    assert accepted.headers.get("Classic-Form-Version") == "1"
    exposed = accepted.headers["Access-Control-Expose-Headers"].lower().split(",")
    assert "classic-form-version" in {key.strip() for key in exposed}
    assert form["templateSha256"].encode() not in accepted.content
    replace_package(source)
    held(client.post(url, json=form))
    form["templateSha256"] = hashlib.sha256(source.content).hexdigest()
    assert client.post(url, json=form).status_code == 200


@pytest.mark.parametrize("url", [
    "/api/editor/validate/Drive?version=1.0",
    "/api/editor/hydrate/Drive?version=1.0",
    "/api/editor/hydrate/Drive/json?version=1.0",
    "/api/export/Drive?version=1.0&format=pdf",
])
def test_reviewed_input_checked_before_parsing_or_pdf_generation(reviewed, url):
    client, source, form = reviewed
    source.content = b"Different package"
    held(client.post(url, json=form))


def test_conformance_and_batch_use_the_same_source_check(reviewed):
    client, source, form = reviewed
    request = item(format="aasx-xml", form_data=form)
    replace_package(source)
    held(client.post(
        "/api/conformance/check/form",
        json={**request, "template_version": "1.0", "format_name": "aasx-xml"},
    ))
    result = client.post("/api/export/batch?version=1.0", json=[item(2), request])
    held(result)
    assert result.json()["detail"]["row"] == 2


@pytest.mark.parametrize("bad", ["", " " * 64, "a" * 63, "a" * 65, "A" * 64, True, 2, ["a" * 64]])
def test_invalid_source_digest_stops_submission(reviewed, bad):
    client, _, form = reviewed
    result = client.post("/api/export/Drive?version=1.0", json={**form, "templateSha256": bad})
    assert result.status_code == 422
    assert "content-disposition" not in result.headers


@pytest.mark.parametrize("operation", ["validation", "conformance", "batch", "pdf"])
def test_each_successful_form_result_confirms_the_same_contract(reviewed, operation, monkeypatch):
    client, _, form = reviewed
    request = item(format="aasx-xml", form_data=form)
    if operation == "validation":
        result = client.post("/api/editor/validate/Drive?version=1.0", json=form)
    elif operation == "conformance":
        result = client.post(
            "/api/conformance/check/form",
            json={**request, "template_version": "1.0", "format_name": "aasx-xml"},
        )
    elif operation == "batch":
        result = client.post("/api/export/batch?version=1.0", json=[request])
    else:
        class Report:
            def generate_pdf_from_form(self, template, data, **options):
                return b"%PDF-checked"

        monkeypatch.setitem(app.dependency_overrides, get_pdf_service, Report)
        monkeypatch.setattr(export.get_settings(), "pdf_enabled", True)
        result = client.post("/api/export/Drive?version=1.0&format=pdf", json=form)
    assert result.status_code == 200, result.text[:250]
    assert result.headers.get("Classic-Form-Version") == "1"


def test_an_existing_client_can_still_send_an_unpinned_form(reviewed):
    client, _, _ = reviewed
    assert client.post("/api/export/Drive?version=1.0", json=item()["form_data"]).status_code == 200
