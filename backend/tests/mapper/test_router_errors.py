"""Answers of the Smart Mapper routes when a file cannot be read."""

import io
import json
import logging
import zipfile

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference

from app.config import get_settings
from app.dependencies import get_mapper_service
from app.main import app
from app.services.fetcher import TemplateFetcherService
from app.services.hydrator import HydratorService
from app.services.mapper import MapperService
from app.services.parser import ParserService

SHEET = "xl/worksheets/sheet1.xml"


@pytest.fixture
def mapper(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "mapper_cache_dir", tmp_path)
    service = MapperService(
        fetcher=TemplateFetcherService(),
        parser=ParserService(),
        hydrator=HydratorService(),
    )
    app.dependency_overrides[get_mapper_service] = lambda: service
    yield service
    app.dependency_overrides.pop(get_mapper_service)


def _workbook(change=None, part=SHEET) -> bytes:
    plain, result = io.BytesIO(), io.BytesIO()
    workbook = Workbook()
    workbook.active.append(["Name"])
    workbook.active.append(["Motor"])
    workbook.save(plain)
    with zipfile.ZipFile(plain) as source, zipfile.ZipFile(result, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            target.writestr(name, change(data) if change and name == part else data)
    return result.getvalue()


def _with_entity(sheet: bytes) -> bytes:
    declaration = b'<!DOCTYPE worksheet [<!ENTITY a "text">]>'
    return declaration + sheet[sheet.index(b"<worksheet"):]


def _as_word_document(types: bytes) -> bytes:
    return types.replace(b"spreadsheetml.sheet.main", b"wordprocessingml.document.main")


def _run_request(profile_id: str) -> dict:
    return {
        "profile_id": profile_id,
        "template_name": "any",
        "output_format": "form",
        "recipe": {
            "name": "any",
            "template": {"name": "any"},
            "source_profile": {"format": "xlsx"},
            "mappings": [],
        },
    }


@pytest.mark.parametrize(
    ("name", "content", "form"),
    [
        ("entity.xlsx", _workbook(_with_entity), {}),
        ("cut-sheet.xlsx", _workbook(lambda sheet: sheet[:-60]), {}),
        ("cut-archive.xlsx", _workbook()[:-200], {}),
        ("word.xlsx", _workbook(_as_word_document, "[Content_Types].xml"), {}),
        ("no-such-sheet.xlsx", _workbook(), {"sheet": "Missing"}),
        ("latin-1.csv", "Name,Größe\nMotor,1\n".encode("latin-1"), {}),
    ],
)
def test_unreadable_upload_is_a_bad_request(mapper, tmp_path, caplog, name, content, form):
    with caplog.at_level(logging.WARNING):
        response = TestClient(app).post(
            "/api/mapper/profile", files={"file": (name, content)}, data=form
        )

    assert response.status_code == 400
    body = response.json()
    assert body["message"].startswith("The file could not be read.")
    assert body["detail"] is None
    assert str(tmp_path) not in response.text
    assert any(record.exc_info for record in caplog.records)


def test_chart_sheet_does_not_make_a_workbook_unreadable(mapper):
    content = io.BytesIO()
    workbook = Workbook()
    workbook.active.append(["Name"])
    chart = BarChart()
    chart.add_data(Reference(workbook.active, min_col=1, min_row=1))
    workbook.create_chartsheet("Chart", 0).add_chart(chart)
    workbook.save(content)

    response = TestClient(app).post(
        "/api/mapper/profile", files={"file": ("chart.xlsx", content.getvalue())}
    )

    assert response.status_code == 200
    assert [sheet["name"] for sheet in response.json()["sheets"]] == ["Sheet"]
    assert response.json()["columns"][0]["name_original"] == "Name"


def test_run_answers_the_same_for_an_unreadable_file(mapper):
    client = TestClient(app)
    profile = client.post(
        "/api/mapper/profile", files={"file": ("a.xlsx", _workbook())}
    ).json()
    stored = mapper.upload_dir / f"{profile['profile_id']}.xlsx"
    stored.write_bytes(_workbook(_with_entity))

    response = client.post("/api/mapper/run", json=_run_request(profile["profile_id"]))

    assert response.status_code == 400
    assert str(mapper.upload_dir) not in response.text


def test_server_fault_keeps_its_reason_in_the_log(mapper, caplog):
    client = TestClient(app)
    profile = client.post(
        "/api/mapper/profile", files={"file": ("a.xlsx", _workbook())}
    ).json()
    (mapper.upload_dir / f"{profile['profile_id']}.xlsx").unlink()

    with caplog.at_level(logging.ERROR):
        response = client.post(
            "/api/mapper/run", json=_run_request(profile["profile_id"])
        )

    assert response.status_code == 500
    assert response.json()["message"] == "Mapper run failed"
    assert profile["profile_id"] not in response.text
    assert profile["profile_id"] in caplog.text


@pytest.mark.parametrize("route", ["run", "auto-suggest"])
@pytest.mark.parametrize(
    "profile_id", ["../planted", "{folder}/planted", "0" * 5000, "0" * 32 + "\n", "\0", ""]
)
def test_profile_id_cannot_name_another_file(mapper, tmp_path, route, profile_id):
    """A profile names the file that is read, so only our own profiles may be used."""
    secret = tmp_path / "secret.csv"
    secret.write_text("Password\nhidden\n")
    (tmp_path / "planted.json").write_text(
        json.dumps({"file_path": str(secret), "file_type": "csv", "columns": []})
    )

    response = TestClient(app, raise_server_exceptions=False).post(
        f"/api/mapper/{route}",
        json=_run_request(profile_id.format(folder=tmp_path)),
    )

    assert response.status_code == 404
    assert response.json()["message"] == "Profile not found"
