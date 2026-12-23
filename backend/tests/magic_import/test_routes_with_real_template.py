"""The routes run the real template and job code inside a request.

Only the template download and the LLM call are replaced. Tests that replace
``resolve_hints`` itself cannot see that it needs an event loop of its own.
"""

import asyncio
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.schemas.magic_import import (
    CandidateSet,
    ExtractionCandidate,
    JobStatus,
    LLMCandidateResponse,
    LLMExtractionResponse,
    LLMFieldExtraction,
)
from app.services import settings_service
from app.services.fetcher import TemplateFetcherService
from app.services.magic_import.extractor import Extractor
from app.services.magic_import.job_manager import JobManager
from app.services.magic_import.llm.anthropic_provider import AnthropicProvider
from app.services.magic_import.retriever import SnippetRetriever
from app.services.magic_import.schema_resolver import SchemaResolver
from app.services.magic_import.tasks import process_magic_import_job
from app.services.tools.builtin.magic_import_tool import MagicImportTool

TEMPLATE = (
    Path(__file__).parents[1] / "fixtures" / "aasx" / "digital-nameplate-filled.aasx"
)
ASK_IN_BATCHES = {
    name: getattr(Extractor, name)
    for name in ("generate_candidates_async", "extract_fields_async")
}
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
    answer = {"value": "ACME GmbH", "confidence": 0.9}

    async def candidates(self, hints, snippets):
        llm_calls.append(len(hints))
        return LLMCandidateResponse(candidate_sets=[], model="test")

    async def fields(self, hints, snippets):
        return LLMExtractionResponse(
            model="test",
            tokens_used=10,
            prompt_tokens=8,
            completion_tokens=2,
            extractions=[
                LLMFieldExtraction(
                    path=hint.path,
                    value=answer["value"],
                    evidence_quote=answer["value"],
                    confidence=answer["confidence"],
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
        test_client.answer = answer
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


def test_reading_a_field_again_keeps_the_details_of_the_import(client, monkeypatch):
    fitz = pytest.importorskip("pymupdf")
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "Manufacturer name: ACME GmbH")
        rows = [("Zzname", "Value"), ("Zzowner", "ACME"), ("Zzcolour", "blue")]
        for number, row in enumerate(rows):
            for column, text in enumerate(row):
                cell = fitz.Rect(0, 0, 150, 30) + (150 * column, 30 * number) * 2
                cell += (72, 150) * 2
                page.draw_rect(cell)
                page.insert_text(cell.tl + (5, 20), text)
        file = ("datasheet.pdf", document.tobytes(), "application/pdf")

    async def nothing_found(self, hints, snippets):
        return LLMCandidateResponse(
            model="test",
            tokens_used=100,
            prompt_tokens=80,
            completion_tokens=20,
            candidate_sets=[
                CandidateSet(
                    path=hint.path,
                    candidates=[
                        ExtractionCandidate(
                            path=hint.path,
                            value="NOT_FOUND",
                            llm_confidence=0.0,
                            source="llm",
                        )
                    ],
                )
                for hint in hints
            ],
        )

    monkeypatch.setattr(Extractor, "generate_candidates_async", nothing_found)
    created = client.post("/api/magic-import/jobs", files={"file": file}, data=FORM)
    job = f"/api/magic-import/jobs/{created.json()['job_id']}"
    before = client.get(f"{job}/result").json()
    assert before["mismatch_reasons"] == ["all_fields_empty", "no_evidence_localized"]
    assert [item["value"] for item in before["unmapped_findings"]] == [
        "ACME",
        "blue",
    ]

    client.answer["value"] = "ACME"
    response = client.post(f"{job}/reextract", json={"paths": ["ManufacturerName"]})

    assert response.status_code == 200, response.text
    after = response.json()
    # Nothing that the import found out gets lost.
    assert [key for key in before if before[key] and after[key] is None] == []
    assert after["llm_called"] is True
    assert (
        after["llm_tokens_used"],
        after["llm_prompt_tokens"],
        after["llm_completion_tokens"],
    ) == (
        before["llm_tokens_used"] + 10,
        before["llm_prompt_tokens"] + 8,
        before["llm_completion_tokens"] + 2,
    )
    # What depends on the fields counts the new value.
    assert after["mismatch_reasons"] == []
    assert [item["value"] for item in after["unmapped_findings"]] == ["blue"]
    old, new = (item["quality_metrics"] for item in (before, after))
    assert new["required_field_total"] == old["required_field_total"]
    assert new["required_field_extracted"] == old["required_field_extracted"] + 1
    old, new = (item["mismatch_metrics"] for item in (old, new))
    assert new["keyword_match_ratio"] == old["keyword_match_ratio"] > 0
    assert new["extraction_yield"] > old["extraction_yield"] == 0
    assert new["recommended_action"] != "proceed"
    # A reload shows the same.
    assert client.get(f"{job}/result").json() == after
    assert client.get(f"{job}/quality-metrics").json() == after["quality_metrics"]

    # Without the stored tables there is nothing to calculate from.
    tables = JobManager().artifacts_dir / created.json()["job_id"] / "tables.json"
    tables.unlink()
    again = client.post(f"{job}/reextract", json={"paths": ["ManufacturerName"]}).json()
    assert again["unmapped_findings"] == after["unmapped_findings"]


@pytest.mark.parametrize(
    ("server", "saved", "needs_review"),
    [(0.5, None, False), (0.99, None, True), (0.5, 0.99, True), (0.99, 0.5, False)],
)
def test_import_and_reading_a_field_again_use_the_saved_review_threshold(
    client, pdf, monkeypatch, server, saved, needs_review
):
    """A value that counts as ready goes into the form without a review."""
    monkeypatch.setattr(get_settings(), "magic_import_confidence_threshold", server)
    if saved is not None:
        settings_service.save_llm_settings(
            settings_service.LLMSettings(confidence_threshold=saved)
        )

    async def found(self, hints, snippets):
        candidate = ExtractionCandidate(
            path="ManufacturerName",
            value="ACME GmbH",
            evidence_quote="ACME GmbH",
            llm_confidence=0.6,
            source="llm",
        )
        return LLMCandidateResponse(
            model="test",
            tokens_used=10,
            candidate_sets=[CandidateSet(path=candidate.path, candidates=[candidate])],
        )

    monkeypatch.setattr(Extractor, "generate_candidates_async", found)
    client.answer["confidence"] = 0.6
    created = client.post("/api/magic-import/jobs", files=pdf, data=FORM)
    job = f"/api/magic-import/jobs/{created.json()['job_id']}"

    imported = client.get(f"{job}/result")
    read_again = client.post(f"{job}/reextract", json={"paths": ["ManufacturerName"]})

    for response in (imported, read_again):
        assert response.status_code == 200, response.text
        (field,) = (
            item
            for item in response.json()["extractions"]
            if item["path"] == "ManufacturerName"
        )
        assert 0.5 < field["confidence"] < 0.99
        assert field["needs_review"] is needs_review
    shown = client.get("/api/settings/llm").json()["confidence_threshold"]
    assert shown == MagicImportTool(None).get_capabilities()["confidence_threshold"]
    assert shown == (server if saved is None else saved)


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


def test_fields_that_could_not_be_read_are_named_until_they_are_read(
    client, pdf, monkeypatch
):
    """The AI gets the fields in several requests, and only some may fail."""
    failing = []

    class Provider(AnthropicProvider):
        async def extract_structured(self, hints, snippets, max_tokens=0):
            if any(hint.path in failing for hint in hints):
                raise RuntimeError("refusal")
            return LLMExtractionResponse(model="test", tokens_used=1, extractions=[])

    for name, method in ASK_IN_BATCHES.items():
        monkeypatch.setattr(Extractor, name, method)
    monkeypatch.setattr(
        "app.services.magic_import.extractor.get_provider",
        lambda: Provider(api_key="not-a-real-key", model="test"),
    )
    failing.append("ManufacturerName")
    created = client.post("/api/magic-import/jobs", files=pdf, data=FORM).json()
    job = f"/api/magic-import/jobs/{created['job_id']}"
    result = client.get(f"{job}/result").json()
    hints = [
        hint["path"] for hint in JobManager().load_artifact(created["job_id"], "hints")
    ]
    assert "ManufacturerName" in hints[:30] and len(hints) > 30
    assert result["unread_fields"] == hints[:30]
    assert JobManager().get_job(created["job_id"]).status == JobStatus.DONE
    report = client.get(f"{job}/audit-report").json()
    assert report["summary"]["fields_unread"] == 30

    # Reading one field leaves the others on the list.
    failing[:] = ["none"]
    one = client.post(f"{job}/reextract", json={"paths": ["ManufacturerName"]}).json()
    assert one["unread_fields"] == [p for p in hints[:30] if p != "ManufacturerName"]
    failing[:] = ["ManufacturerName"]
    # Without any text the AI is not asked, so nothing was read.
    with monkeypatch.context() as patch:
        patch.setattr(SnippetRetriever, "retrieve_snippets", lambda *args: [])
        rest = {"paths": one["unread_fields"]}
        response = client.post(f"{job}/reextract", json=rest).json()
        assert response["unread_fields"] == one["unread_fields"]

    monkeypatch.setattr(Extractor, "MAX_HINTS_PER_BATCH", 1)
    response = client.post(f"{job}/reextract", json={"paths": hints[:30]})

    assert response.status_code == 200, response.text
    assert response.json()["unread_fields"] == ["ManufacturerName"]
    failing.clear()
    client.post(f"{job}/reextract", json={"paths": ["ManufacturerName"]})
    assert client.get(f"{job}/result").json()["unread_fields"] == []


def test_a_field_with_a_value_does_not_count_as_unread(client, pdf, monkeypatch):
    """Fixed rules can find a value although the request to the AI failed."""

    async def one_failed(self, hints, snippets):
        found = ExtractionCandidate(
            path=hints[0].path,
            value="ACME GmbH",
            evidence_quote="ACME GmbH",
            llm_confidence=0.9,
            source="llm",
        )
        return LLMCandidateResponse(
            model="test",
            tokens_used=1,
            candidate_sets=[CandidateSet(path=found.path, candidates=[found])],
            failed_fields=[hint.path for hint in hints[:2]],
        )

    monkeypatch.setattr(Extractor, "generate_candidates_async", one_failed)
    created = client.post("/api/magic-import/jobs", files=pdf, data=FORM).json()
    hints = JobManager().load_artifact(created["job_id"], "hints")

    result = client.get(f"/api/magic-import/jobs/{created['job_id']}/result").json()

    assert result["unread_fields"] == [hints[1]["path"]]


def test_reading_a_field_again_sends_only_the_reviewed_text(client, monkeypatch):
    """The preview promises that removed text does not go to the AI."""
    fitz = pytest.importorskip("pymupdf")
    with fitz.open() as document:
        for text in ("Serial number: SN-1", "Manufacturer name: SECRET"):
            document.new_page().insert_text((72, 72), text)
        pdf = {"file": ("datasheet.pdf", document.tobytes(), "application/pdf")}
    preview = client.post("/api/magic-import/jobs/preview", files=pdf, data=FORM).json()
    reviewed = [s for s in preview["snippets"] if "SECRET" not in s["text"]]
    assert 0 < len(reviewed) < len(preview["snippets"])
    reviewed[0]["text"] += " (checked)"
    # The page does not show these words around a passage.
    reviewed[0]["context_before"] = reviewed[0]["context_after"] = "SECRET"
    # Many other passages with a higher score must not push out the right one.
    others = [
        {"text": f"other {n}", "page": 5, "start_word_idx": n, "end_word_idx": n, "score": 1.0}
        for n in range(30)
    ]
    form = {**FORM, "snippet_overrides": json.dumps(others + reviewed)}
    sent = []

    async def ask(self, hints, snippets):
        sent.extend(s.context_before + s.text + s.context_after for s in snippets)
        return LLMExtractionResponse(model="test", extractions=[])

    monkeypatch.setattr(Extractor, "extract_fields_async", ask)
    created = client.post("/api/magic-import/jobs", files=pdf, data=form).json()

    for path in ("SerialNumber", "ManufacturerName"):
        sent.clear()
        response = client.post(
            f"/api/magic-import/jobs/{created['job_id']}/reextract", json={"paths": [path]}
        )
        assert response.status_code == 200, response.text
        assert len(sent) == 20
        assert not any("SECRET" in text for text in sent)
        if path == "SerialNumber":
            assert sent[0] == reviewed[0]["text"]

    # With every passage removed, there is nothing to send.
    sent.clear()
    form["snippet_overrides"] = "[]"
    created = client.post("/api/magic-import/jobs", files=pdf, data=form).json()
    job = f"/api/magic-import/jobs/{created['job_id']}"
    response = client.post(f"{job}/reextract", json={"paths": ["SerialNumber"]})
    assert response.status_code == 200, response.text
    assert sent == []


@pytest.mark.parametrize("problem", ["unreadable", "deleted meanwhile"])
@pytest.mark.parametrize("step", ["import", "read again"])
def test_the_whole_pdf_is_never_sent_instead_of_the_reviewed_text(
    client, pdf, monkeypatch, problem, step
):
    sent = []
    files = JobManager().artifacts_dir

    async def ask(self, hints, snippets):
        sent.extend(snippet.text for snippet in snippets)
        return LLMExtractionResponse(model="test", extractions=[])

    async def candidates(self, hints, snippets):
        sent.extend(snippet.text for snippet in snippets)
        return LLMCandidateResponse(model="test", candidate_sets=[])

    def damage():
        for file in files.glob("*/snippet_overrides.json"):
            file.unlink() if problem == "deleted meanwhile" else file.write_text("[{")

    monkeypatch.setattr(Extractor, "extract_fields_async", ask)
    monkeypatch.setattr(Extractor, "generate_candidates_async", candidates)
    resolve, save = SchemaResolver.resolve_hints, JobManager.save_artifact

    def resolve_late(*args, **kwargs):  # The job is cancelled during the slow work.
        damage()
        return resolve(*args, **kwargs)

    def save_damaged(self, job_id, kind, data):
        path = save(self, job_id, kind, data)
        if kind == "snippet_overrides":
            damage()
        return path

    def break_it():
        if problem == "unreadable":
            monkeypatch.setattr(JobManager, "save_artifact", save_damaged)
            damage()
        else:
            monkeypatch.setattr(SchemaResolver, "resolve_hints", resolve_late)

    passage = {"text": "reviewed", "page": 0, "start_word_idx": 0, "end_word_idx": 1, "score": 1}
    form = {**FORM, "snippet_overrides": json.dumps([passage])}
    if step == "import":
        break_it()
    created = client.post("/api/magic-import/jobs", files=pdf, data=form).json()
    if step == "read again":
        assert sent == ["reviewed"]
        sent.clear()
        break_it()
        job = f"/api/magic-import/jobs/{created['job_id']}"
        response = client.post(f"{job}/reextract", json={"paths": ["ManufacturerName"]})
        assert response.status_code == (500 if problem == "unreadable" else 200)
    elif problem == "unreadable":
        assert JobManager().get_job(created["job_id"]).status == JobStatus.FAILED

    assert sent == ([] if problem == "unreadable" else ["reviewed"])


def test_every_group_that_is_read_again_gets_the_reviewed_text(client, pdf, monkeypatch):
    asked = []

    class Provider(AnthropicProvider):
        async def extract_structured(self, hints, snippets, max_tokens=0):
            asked.append(([h.path for h in hints], [s.text for s in snippets]))
            return LLMExtractionResponse(model="test", extractions=[])

    passage = {"text": "reviewed", "page": 0, "start_word_idx": 0, "end_word_idx": 1, "score": 1}
    form = {**FORM, "snippet_overrides": json.dumps([passage])}
    created = client.post("/api/magic-import/jobs", files=pdf, data=form).json()
    hints = JobManager().load_artifact(created["job_id"], "hints")
    paths = [hint["path"] for hint in hints]
    assert len(paths) > 30
    monkeypatch.setattr(
        Extractor, "extract_fields_async", ASK_IN_BATCHES["extract_fields_async"]
    )
    monkeypatch.setattr(
        "app.services.magic_import.extractor.get_provider",
        lambda: Provider(api_key="not-a-real-key", model="test"),
    )

    job = f"/api/magic-import/jobs/{created['job_id']}"
    response = client.post(f"{job}/reextract", json={"paths": paths})

    assert response.status_code == 200, response.text
    assert [path for group, _ in asked for path in group] == paths
    assert len(asked) > 1 and all(texts == ["reviewed"] for _, texts in asked)


def test_a_deleted_import_does_not_count_as_one_without_a_review(client, pdf):
    created = client.post("/api/magic-import/jobs", files=pdf, data=FORM).json()
    assert JobManager().load_snippet_overrides(created["job_id"]) is None

    JobManager().delete_job(created["job_id"])

    with pytest.raises(FileNotFoundError):
        JobManager().load_snippet_overrides(created["job_id"])


def files_of(job_id):
    return [path for path in JobManager().base_dir.rglob("*") if job_id in str(path)]


@pytest.mark.parametrize(
    ("owner", "step", "asked"),
    [
        (JobManager, "get_pdf_path", False),
        (SchemaResolver, "resolve_hints", False),
        (Extractor, "generate_candidates", True),
        (JobManager, "save_result", True),
    ],
)
def test_a_cancelled_import_stops_and_leaves_no_files(
    client, pdf, monkeypatch, owner, step, asked
):
    run, ask, requests = getattr(owner, step), Extractor.generate_candidates_async, []

    def cancelled(*args, **kwargs):
        for path in JobManager().jobs_dir.glob("*.json"):
            JobManager().delete_job(path.stem)
        return run(*args, **kwargs)

    async def counted(self, *args):
        requests.append(args)
        return await ask(self, *args)

    monkeypatch.setattr(Extractor, "generate_candidates_async", counted)
    monkeypatch.setattr(owner, step, cancelled)
    failures = []
    monkeypatch.setattr(
        "app.services.magic_import.tasks.record_magic_import_job",
        lambda **labels: failures.append(labels),
    )

    created = client.post("/api/magic-import/jobs", files=pdf, data=FORM).json()

    assert files_of(created["job_id"]) == []
    assert bool(requests) == asked
    assert failures == []


def test_a_status_update_does_not_bring_a_deleted_import_back(client, pdf, monkeypatch):
    job_id = client.post("/api/magic-import/jobs", files=pdf, data=FORM).json()["job_id"]
    get_job = JobManager.get_job

    def deleted_after_reading(self, job_id):
        job = get_job(self, job_id)
        self.delete_job(job_id)
        return job

    monkeypatch.setattr(JobManager, "get_job", deleted_after_reading)

    with pytest.raises(FileNotFoundError):
        JobManager().update_job_status(job_id, JobStatus.EXTRACTING)
    assert files_of(job_id) == []


def test_an_import_that_was_deleted_before_it_starts_removes_leftovers(client):
    JobManager().save_artifact("a" * 32, "audit_log", [])

    process_magic_import_job("a" * 32)

    assert files_of("a" * 32) == []


def test_two_deletes_at_the_same_time_are_no_error(client, pdf, monkeypatch):
    job_id = client.post("/api/magic-import/jobs", files=pdf, data=FORM).json()["job_id"]
    unlink = Path.unlink

    def other_delete_was_faster(self, missing_ok=False):
        unlink(self)
        unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", other_delete_was_faster)

    assert client.delete(f"/api/magic-import/jobs/{job_id}").status_code == 200
    assert files_of(job_id) == []


@pytest.mark.parametrize("retention", [24, 0])
def test_the_cleanup_finds_files_without_an_import(client, pdf, monkeypatch, retention):
    created = client.post("/api/magic-import/jobs", files=pdf, data=FORM).json()["job_id"]
    monkeypatch.setattr(get_settings(), "magic_import_job_ttl_hours", retention)
    manager = JobManager()

    def leave(folder, name, hours):
        path = folder / name
        if folder == manager.artifacts_dir:
            path.mkdir()
            (path / "audit_log.json").write_text("[]")
        else:
            path.write_text("{}")
        os.utime(path, (time.time() - hours * 3600,) * 2)
        return path

    old, new, other = [], [], []
    folders = (
        manager.pdfs_dir, manager.indices_dir, manager.results_dir, manager.artifacts_dir
    )
    for digit, folder in enumerate(folders):
        end = {manager.pdfs_dir: ".pdf", manager.artifacts_dir: ""}.get(folder, ".json")
        old.append(leave(folder, f"{digit}" * 32 + end, 25))
        new.append(leave(folder, f"{digit + 4}" * 32 + end, 0))  # Just being created
        other.append(leave(folder, "notes" + end, 25))  # Not from an import
    kept = files_of(created)
    for path in kept:  # An import that still exists is judged by its own date.
        os.utime(path, (time.time() - 25 * 3600,) * 2)

    manager.cleanup_expired_jobs()

    assert not any(path.exists() for path in old)
    assert all(path.exists() for path in new + other)
    assert files_of(created) == (kept if retention else [])
