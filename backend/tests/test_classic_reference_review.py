# SPDX-License-Identifier: MPL-2.0
"""A form may remove or replace a missing part from the original source."""

import hashlib

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_fetcher
from app.main import app
from tests.test_classic_files import _file
from tests.test_classic_repair import _template
from tests.test_classic_xml import _change
from tests.test_hydrator_supplementary_files import THUMBNAIL_PART

INHERITED = "/aasx/files/Source.png"
SHIFTED = "/aasx/files/Revision.jpg"
API = "/api/editor/validate/Parts"


@pytest.fixture
def package(monkeypatch):
    data = _template(THUMBNAIL_PART, "image/png", other_path=INHERITED)

    tag = b"<aas:idShort>TitleImage</aas:idShort>"
    optional = (
        b"<aas:qualifiers><aas:qualifier><aas:kind>TemplateQualifier</aas:kind>"
        b"<aas:type>SMT/Cardinality</aas:type><aas:valueType>xs:string</aas:valueType>"
        b"<aas:value>ZeroToOne</aas:value></aas:qualifier></aas:qualifiers>"
    )
    data = _change(data, "aasx/data.xml", lambda raw: raw.replace(tag, tag + optional))

    class Source:
        async def describe_template(self, path):
            return {"name": "Parts", "version": "1.0", "status": "published"}

        async def fetch_template_aasx(self, path):
            assert path == "published/Parts/1.0"
            return data

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Source)
    return TestClient(app), hashlib.sha256(data).hexdigest()


def test_reference_review_is_opt_in_and_bound_to_the_source(package):
    client, digest = package
    schema = client.get("/api/editor/templates/Parts/schema?version=1.0").json()
    assert schema["fileIssues"][0]["fromEditedSubmodel"] is True
    payload = {"elements": {"Name": {"value": "product"}}}
    response = client.post(API + "?version=1.0", json=payload)
    assert response.status_code == 200 and "fileReview" not in response.json()
    params = {"version": "1.0", "inspect_files_for": "0" * 64}
    mismatch = client.post(API, params=params, json=payload)
    assert mismatch.status_code == 422 and "source" in mismatch.json()["message"]
    params["inspect_files_for"] = digest
    response = client.post(API, params=params, json=payload)
    assert response.status_code == 200 and response.json()["valid"]
    report = response.json()["fileReview"]
    assert report["templateSha256"] == digest
    assert [issue["path"] for issue in report["issues"]] == [INHERITED]
    assert INHERITED in response.text and "dataBase64" not in response.text


@pytest.mark.parametrize(
    ("path", "media", "block"),
    [
        ("", "image/png", None),
        ("https://example.invalid/sheet.jpg", "image/jpeg", None),
        (SHIFTED, "image/jpeg", None),
        (SHIFTED, "image/png", "media"),
        ("not-a-part.jpg", "image/jpeg", "path"),
    ],
)
def test_current_file_review_tracks_changed_paths_and_types(
    package, path, media, block
):
    client, digest = package
    payload = {
        "elements": {
            "Name": {"value": "product"},
            "TitleImage": {"value": path, "contentType": media},
        }
    }
    params = {"version": "1.0", "inspect_files_for": digest}
    checked = client.post(API, params=params, json=payload)
    assert checked.status_code == 200 and checked.json()["valid"]
    issues = checked.json()["fileReview"]["issues"]
    assert INHERITED not in checked.text
    if not path or path.startswith("https:"):
        assert not issues
    else:
        assert len(issues) == 1
        assert issues[0]["path"] == path and issues[0]["expectedTypes"] == [media]
        assert issues[0].get("uploadBlock") == block


def test_preview_does_not_read_attachments_or_claim_invalid_forms_are_clear(package):
    client, digest = package
    params = {"version": "1.0", "inspect_files_for": digest}
    payload = {"elements": {}, "attachments": [_file()]}
    assert client.post(API, params=params, json=payload).status_code == 422
    invalid = {"elements": {}, "metadata": {"acceptThumbnailTypeFor": digest}}
    response = client.post(API, params=params, json=invalid)
    assert response.status_code == 200 and not response.json()["valid"]
    assert "fileReview" not in response.json()
