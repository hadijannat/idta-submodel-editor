# SPDX-License-Identifier: MPL-2.0
import copy
import json
import socket
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import semantic, studio
from app.config import get_settings

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "p402"
ECL = "0173-1#02-AAO677#004"
FID = "urn:example:fictional:cd:width"
LOOKUP, FILE = "/api/semantic/project/lookup", "/api/semantic/project/file"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("external call")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(get_settings(), "semantic_enabled", True)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(semantic.router)
    app.state.read_model_file = studio.read_model_file
    return TestClient(app)


def cd(text, cid=FID):
    return {
        "id": cid,
        "modelType": "ConceptDescription",
        "embeddedDataSpecifications": [
            {
                "dataSpecificationContent": {
                    "modelType": "DataSpecificationIec61360",
                    "preferredName": [{"language": "en", "text": text}],
                }
            }
        ],
    }


def ok(r):
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    return r.json()


@pytest.mark.parametrize("name", ["five-json.aasx", "five-xml.aasx"])
def test_file_fixture(client, name):
    body = ok(
        client.post(
            FILE,
            params={"fmt": "aasx", "identifier": ECL},
            content=(FIX / name).read_bytes(),
        )
    )
    assert body["summary"]["concepts"] == 130
    assert body["entry"]["dictionary"] == "ECLASS"


def test_isolation_and_no_mutation(client):
    pa = {"conceptDescriptions": [cd("Alpha width")], "identifier": FID}
    pb = {"conceptDescriptions": [cd("Beta width")], "identifier": FID}
    snap = copy.deepcopy(pa)
    ra, rb = ok(client.post(LOOKUP, json=pa)), ok(client.post(LOOKUP, json=pb))
    assert pa == snap
    assert "Beta" not in json.dumps(ra) and "Alpha" not in json.dumps(rb)
    assert ra["summary"]["digest"] != rb["summary"]["digest"]


def test_unknown_id_and_warnings(client):
    c = {"id": FID, "modelType": "ConceptDescription"}
    body = ok(
        client.post(LOOKUP, json={"conceptDescriptions": [c], "identifier": "urn:none"})
    )
    assert body["entry"] is None and body["preview"] is None
    body = ok(client.post(LOOKUP, json={"conceptDescriptions": [c], "identifier": FID}))
    assert any("no IEC 61360" in w for w in body["entry"]["warnings"])


def test_disabled(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "semantic_enabled", False)
    assert client.post(LOOKUP, json={"conceptDescriptions": []}).status_code == 404
    assert client.post(FILE, params={"fmt": "json"}, content=b"{}").status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"conceptDescriptions": [cd("a"), cd("b")]},
        {"conceptDescriptions": [{**cd("a"), "embeddedDataSpecifications": "x"}]},
        {"conceptDescriptions": [], "bogus": 1},
        {"conceptDescriptions": [], "limit": 0},
        {"conceptDescriptions": [], "limit": 101},
        {"conceptDescriptions": [], "offset": 100_001},
        {"conceptDescriptions": [], "lang": "bad lang!"},
        {"conceptDescriptions": [{}] * 5001},
    ],
)
def test_rejected(client, body):
    r = client.post(LOOKUP, json=body)
    assert r.status_code in (413, 422)
    assert r.headers["cache-control"] == "no-store"
    assert "bogus" not in r.text


@pytest.mark.parametrize(
    "url,content",
    [
        (LOOKUP, b""),
        (LOOKUP, b"{not json"),
        (FILE + "?fmt=xml", b"<garbage"),
        (FILE + "?fmt=pdf", b"x"),
        (FILE + "?fmt=json&fmt=xml", b"{}"),
    ],
)
def test_bogus_inputs(client, url, content):
    r = client.post(url, content=content)
    assert r.status_code in (400, 422)
    assert r.headers["cache-control"] == "no-store"


def test_bad_length_header(client):
    r = client.post(LOOKUP, content=b"{}", headers={"content-length": "-1"})
    assert r.status_code in (400, 422)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"conceptDescriptions":[],"conceptDescriptions":[]}',
        b'{"conceptDescriptions":[],"limit":NaN}',
        b'{"conceptDescriptions":[],"offset":Infinity}',
        b'{"conceptDescriptions":[{"id":"a","id":"b"}]}',
    ],
)
def test_dup_keys_and_nan(client, raw):
    r = client.post(LOOKUP, content=raw, headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert r.headers["cache-control"] == "no-store"
    assert "NaN" not in r.text and "Infinity" not in r.text


def test_preview_provenance_unicode_no_store(client):
    text = "Bre\u0301ite \U0001f4cf"  # decomposed accent; must not be normalized
    body = ok(
        client.post(LOOKUP, json={"conceptDescriptions": [cd(text)], "identifier": FID})
    )
    assert body["preview"]["provenance"]["provider"] == "project"
    assert body["preview"]["provenance"]["verified"] is False
    assert body["preview"]["provenance"]["conceptId"] == FID
    assert text in json.dumps(body["entry"], ensure_ascii=False)
