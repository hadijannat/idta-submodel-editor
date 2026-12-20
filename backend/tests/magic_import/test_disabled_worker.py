# SPDX-License-Identifier: MPL-2.0
"""A persisted job may arrive after an operator disables document processing."""

from unittest.mock import patch

import pytest

from app.config import Settings
from app.schemas.magic_import import JobStatus
from app.services.magic_import import tasks
from app.services.magic_import.job_manager import JobManager


@pytest.mark.parametrize("done", [True, False])
def test_disabled_job_does_not_read_pdf_or_resolve_credentials(tmp_path, done):
    settings = Settings(magic_import_enabled=False, magic_import_cache_dir=tmp_path)
    with (
        patch(
            "app.services.magic_import.job_manager.get_settings", return_value=settings
        ),
        patch.object(tasks, "get_settings", return_value=settings),
        patch(
            "app.services.settings_service.has_llm_settings", return_value=False
        ) as llm,
        patch.object(JobManager, "get_pdf_path", return_value=None) as pdf,
    ):
        manager = JobManager()
        job = manager.create_job(
            b"synthetic", "example.pdf", "Nameplate", "published", None
        )
        if done:
            manager.update_job_status(job.job_id, JobStatus.DONE)
        result = tasks.process_magic_import_job.run(job.job_id)
        llm.assert_not_called()
        pdf.assert_not_called()
        assert result["skipped"] and "disabled" in result["error"]
        saved = manager.get_job(job.job_id)
        if done:
            assert saved.status == JobStatus.DONE
        else:
            assert (
                saved.status == JobStatus.FAILED and "disabled" in saved.error_message
            )


def test_disabled_scheduled_cleanup_cannot_remove_imports():
    with (
        patch.object(
            tasks, "get_settings", return_value=Settings(magic_import_enabled=False)
        ),
        patch.object(JobManager, "cleanup_expired_jobs") as cleanup,
    ):
        result = tasks.cleanup_expired_jobs.run()
        cleanup.assert_not_called()
        assert result["skipped"] and result["deleted_count"] == 0
