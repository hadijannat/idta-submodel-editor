"""Transport bounds and early attachment rejection for incoming inspection."""

import base64

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.studio import package
from app.services.studio.models import compact
from app.services.studio.safety import StudioError
from .test_studio import submit
from .test_studio_buyer_transfer import supplier

INSPECT = "/api/studio/inspect"


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.mark.parametrize(
    "change",
    [
        {"role": "unsupported"},
        {"media": "invalid type"},
        {"role": "metadata"},
        {"path": "/files/links.rels"},
    ],
)
def test_invalid_attachment_metadata_precedes_payload_decoding(monkeypatch, change):
    def unexpected_decode(_):
        pytest.fail("Invalid attachment metadata must fail before base64 decoding.")

    monkeypatch.setattr(package, "unb64", unexpected_decode)
    item = {"path": "/files/mark.svg", "media": "image/svg+xml", "data": "eA=="}
    with pytest.raises(StudioError, match="Unsupported attachment|Incompatible OPC"):
        package.Part.from_json({**item, **change})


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
