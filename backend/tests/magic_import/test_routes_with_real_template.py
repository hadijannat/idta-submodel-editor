"""The routes run the real template and job code inside a request.

Only the template download and the LLM call are replaced. Tests that replace
``resolve_hints`` itself cannot see that it needs an event loop of its own.
"""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.schemas.magic_import import (
    JobStatus,
    LLMCandidateResponse,
    LLMExtractionResponse,
    LLMFieldExtraction,
)
from app.services.fetcher import TemplateFetcherService
from app.services.magic_import.extractor import Extractor
from app.services.magic_import.job_manager import JobManager
from app.services.magic_import.tasks import process_magic_import_job

TEMPLATE = (
    Path(__file__).parents[1] / "fixtures" / "aasx" / "digital-nameplate-filled.aasx"
)
FORM = {"template_name": "Digital Nameplate", "template_status": "published"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "magic_import_enabled", True)
    monkeypatch.setattr(settings, "magic_import_ocr_enabled", False)
    monkeypatch.setattr(settings, "magic_import_cache_dir", tmp_path / "jobs")
    monkeypatch.setattr(settings, "settings_storage_dir", tmp_path / "settings")

    async def template(self, template_path, *args, **kwargs):
        return TEMPLATE.read_bytes()

    llm_calls = []

    async def candidates(self, hints, snippets):
        llm_calls.append(len(hints))
        return LLMCandidateResponse(candidate_sets=[], model="test")

    async def fields(self, hints, snippets):
        return LLMExtractionResponse(
            model="test",
            extractions=[
                LLMFieldExtraction(
                    path=hint.path,
                    value="ACME GmbH",
                    evidence_quote="ACME GmbH",
                    confidence=0.9,
                )
                for hint in hints
            ],
        )

    queued_in_event_loop = []

    def no_broker(*args, **kwargs):
        queued_in_event_loop.append(asyncio._get_running_loop() is not None)
        raise ConnectionError("no broker")

    monkeypatch.setattr(TemplateFetcherService, "fetch_template_aasx", template)
    monkeypatch.setattr(Extractor, "generate_candidates_async", candidates)
    monkeypatch.setattr(Extractor, "extract_fields_async", fields)
    monkeypatch.setattr(process_magic_import_job, "delay", no_broker)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        test_client.queued_in_event_loop = queued_in_event_loop
        test_client.llm_calls = llm_calls
        yield test_client


@pytest.fixture
def pdf():
    fitz = pytest.importorskip("pymupdf")
    with fitz.open() as document:
        document.new_page().insert_text((72, 72), "Manufacturer name: ACME GmbH")
        return {"file": ("datasheet.pdf", document.tobytes(), "application/pdf")}


def test_preview_reads_the_template(client, pdf):
    response = client.post("/api/magic-import/jobs/preview", files=pdf, data=FORM)

    assert response.status_code == 200, response.text
    assert any(
        "ACME GmbH" in snippet["text"] for snippet in response.json()["snippets"]
    )


def test_job_runs_without_a_worker_and_a_field_can_be_read_again(client, pdf):
    created = client.post("/api/magic-import/jobs", files=pdf, data=FORM)
    assert created.status_code == 200, created.text
    # An unreachable queue blocks for many seconds. The server must keep answering.
    assert client.queued_in_event_loop == [False]
    job_id = created.json()["job_id"]
    job = JobManager().get_job(job_id)
    assert job.status == JobStatus.DONE, job.error_message

    path = JobManager().load_artifact(job_id, "hints")[0]["path"]
    response = client.post(
        f"/api/magic-import/jobs/{job_id}/reextract", json={"paths": [path]}
    )

    assert response.status_code == 200, response.text
    values = {
        item["path"]: item["value_raw"] for item in response.json()["extractions"]
    }
    assert values[path] == "ACME GmbH"


@pytest.mark.parametrize("mode", ["warn", "strict", "off"])
def test_reading_a_field_again_follows_the_validation_mode(
    client, pdf, monkeypatch, mode
):
    """The page cannot apply any value while the result has an error."""
    monkeypatch.setattr(get_settings(), "magic_import_validation_mode", mode)
    job_id = client.post("/api/magic-import/jobs", files=pdf, data=FORM).json()["job_id"]

    # The answer "ACME GmbH" is not a date.
    response = client.post(
        f"/api/magic-import/jobs/{job_id}/reextract",
        json={"paths": ["DateOfManufacture"]},
    )

    assert response.status_code == 200, response.text
    result = response.json()["validation_result"]
    found = {
        kind: ("DateOfManufacture", "type_mismatch")
        in [(item["path"], item["code"]) for item in result[kind]]
        for kind in ("errors", "warnings")
    }
    assert found == {"errors": mode == "strict", "warnings": mode == "warn"}
    assert bool(result["errors"]) is (mode == "strict")
    assert result["is_valid"] is (mode != "strict")
    assert result["skipped"] is (mode == "off")


def test_same_file_twice_without_a_queue_is_processed_once(client, pdf, monkeypatch):
    """The second upload arrives while the first still waits for the queue."""
    first_waits, second_waits = threading.Event(), threading.Event()
    in_event_loop = []

    def slow_queue(*args, **kwargs):
        in_event_loop.append(asyncio._get_running_loop() is not None)
        if not first_waits.is_set():
            first_waits.set()
            assert second_waits.wait(20)
        second_waits.set()
        raise ConnectionError("no broker")

    monkeypatch.setattr(process_magic_import_job, "delay", slow_queue)

    def upload():
        return client.post("/api/magic-import/jobs", files=pdf, data=FORM)

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(upload)
        assert first_waits.wait(20)
        second = pool.submit(upload)
        answers = [first.result(), second.result()]

    assert [answer.status_code for answer in answers] == [200, 200]
    assert len({answer.json()["job_id"] for answer in answers}) == 1
    assert JobManager().get_job(answers[0].json()["job_id"]).status == JobStatus.DONE
    assert len(client.llm_calls) == 1
    assert in_event_loop == [False, False]


@pytest.mark.parametrize("route", ["jobs", "jobs/preview"])
@pytest.mark.parametrize("status", ["local", "published/../x"])
def test_unknown_template_status_is_refused(client, pdf, route, status):
    data = {**FORM, "template_status": status}
    response = client.post(f"/api/magic-import/{route}", files=pdf, data=data)

    assert response.status_code == 422, response.text
