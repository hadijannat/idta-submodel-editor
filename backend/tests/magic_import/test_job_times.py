# SPDX-License-Identifier: MPL-2.0
"""Keep import retention and ordering correct across timestamp representations."""

import json
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services.magic_import import job_manager


@pytest.fixture
def manager(tmp_path, monkeypatch):
    settings = SimpleNamespace(magic_import_cache_dir=tmp_path, magic_import_job_ttl_hours=24)
    monkeypatch.setattr(job_manager, "get_settings", lambda: settings)
    return job_manager.JobManager()


def _saved_job(manager, instant):
    job = manager.create_job(b"sample", "test.pdf", "Nameplate")
    path = manager.jobs_dir / f"{job.job_id}.json"
    record = json.loads(path.read_text())
    record["created_at"] = instant
    path.write_text(json.dumps(record))
    return job.job_id


def test_newest_first_compares_instants_and_preserves_input_offsets(manager):
    # The first local date is the newest on paper but the oldest in UTC.
    oldest = _saved_job(manager, "2026-03-30T01:00:00+05:30")
    middle = _saved_job(manager, "2026-03-29T20:00:00")
    newest = _saved_job(manager, "2026-03-29T18:45:00-03:00")
    jobs = manager.list_jobs(limit=2)
    assert [job.job_id for job in jobs] == [newest, middle]
    assert jobs[0].created_at.utcoffset() == timedelta(hours=-3)
    assert manager.get_job(oldest).created_at.utcoffset() == timedelta(hours=5, minutes=30)


def test_cleanup_respects_utc_age_across_both_sides_of_the_cutoff(manager):
    now = datetime.now(UTC)
    east = timezone(timedelta(hours=5, minutes=30))
    west = timezone(-timedelta(hours=3))
    old = now - timedelta(hours=25)
    recent = now - timedelta(hours=23)
    expired = [
        _saved_job(manager, old.astimezone(east).isoformat()),
        _saved_job(manager, old.isoformat().replace("+00:00", "Z")),
        _saved_job(manager, old.replace(tzinfo=None).isoformat()),
    ]
    kept = [
        _saved_job(manager, recent.astimezone(west).isoformat()),
        _saved_job(manager, recent.replace(tzinfo=None).isoformat()),
    ]
    assert manager.cleanup_expired_jobs() == len(expired)
    for job_id in expired:
        assert manager.get_job(job_id) is None
        assert not (manager.pdfs_dir / f"{job_id}.pdf").exists()
    for job_id in kept:
        assert manager.get_job(job_id) is not None
        assert (manager.pdfs_dir / f"{job_id}.pdf").read_bytes() == b"sample"
    assert manager.cleanup_expired_jobs() == 0


def test_retention_keeps_the_exact_boundary_and_expires_older_records(manager, monkeypatch):
    cutoff = datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
    retained = _saved_job(manager, "2026-10-25T02:30:00+01:00")
    expired = _saved_job(manager, "2026-10-25T03:29:59.999999+02:00")

    class Clock:
        # Give both implementations the same instant at the retention boundary.
        @staticmethod
        def utcnow():
            return (cutoff + timedelta(hours=24)).replace(tzinfo=None)

        @staticmethod
        def now(tz):
            assert tz == UTC
            return cutoff + timedelta(hours=24)

    monkeypatch.setattr(job_manager, "datetime", Clock)
    assert manager.cleanup_expired_jobs() == 1
    assert manager.get_job(retained) is not None
    assert manager.get_job(expired) is None


def test_new_jobs_and_audit_entries_keep_the_existing_utc_format(manager):
    before = datetime.now(UTC)
    job = manager.create_job(b"sample", "test.pdf", "Nameplate")
    manager.update_job_status(job.job_id, job.status)
    manager.append_to_audit_log(job.job_id, "checked")
    saved = manager.get_job(job.job_id)
    entry = manager.load_artifact(job.job_id, "audit_log")[0]
    after = datetime.now(UTC)
    for value in (saved.created_at, saved.updated_at, datetime.fromisoformat(entry["timestamp"])):
        assert value.tzinfo is None
        assert before <= value.replace(tzinfo=UTC) <= after
