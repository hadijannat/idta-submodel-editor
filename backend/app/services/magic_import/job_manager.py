"""
Job Manager - Manages Magic Import job state and persistence.

Handles job lifecycle: UPLOADED → INDEXING → OCR → EXTRACTING → LOCALIZING → SCORING → DONE

Supports artifact persistence for reproducibility and resume:
- pdf_index: Indexed words and pages
- tables: Extracted tables
- candidates: LLM candidates before verification
- extractions: Final extractions
- audit_log: Processing steps with timestamps
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from app.cache_time import stored_utc_now
from app.config import get_settings
from app.schemas.magic_import import (
    DocumentClassification,
    JobStatus,
    MagicImportJob,
    MagicImportResult,
    PDFIndex,
    PDFIndexInfo,
    Snippet,
)

# Version for idempotency key computation - increment when extraction logic changes
EXTRACTOR_VERSION = "1.5.0"

logger = logging.getLogger(__name__)

# Valid artifact types for type safety
ArtifactType = Literal[
    "pdf_index",
    "tables",
    "candidates",
    "extractions",
    "audit_log",
    "snippets",
    "snippet_overrides",
    "hints",
    "retrieval_diagnostics",
    "quality_metrics",
]


def _creation_instant(job: MagicImportJob) -> datetime:
    """Existing records without an offset already represent UTC."""
    value = job.created_at
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class JobManager:
    """Manages Magic Import job state and file storage."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.base_dir = self.settings.magic_import_cache_dir
        self.jobs_dir = self.base_dir / "jobs"
        self.pdfs_dir = self.base_dir / "pdfs"
        self.indices_dir = self.base_dir / "indices"
        self.results_dir = self.base_dir / "results"
        self.artifacts_dir = self.base_dir / "artifacts"

        # Ensure directories exist
        for dir_path in [self.jobs_dir, self.pdfs_dir, self.indices_dir, self.results_dir, self.artifacts_dir]:
            dir_path.mkdir(parents=True, exist_ok=True)

    def compute_idempotency_key(
        self,
        pdf_content: bytes,
        template_name: str,
        template_status: str,
        template_version: str | None,
    ) -> str:
        """
        Compute idempotency key for reproducible job identification.

        Args:
            pdf_content: Raw PDF bytes
            template_name: Template name
            template_version: Template version

        Returns:
            SHA256 hash string (first 32 chars)
        """
        hasher = hashlib.sha256()
        hasher.update(pdf_content)
        hasher.update(template_name.encode("utf-8"))
        hasher.update(template_status.encode("utf-8"))
        hasher.update((template_version or "").encode("utf-8"))
        hasher.update(EXTRACTOR_VERSION.encode("utf-8"))
        return hasher.hexdigest()[:32]

    def find_by_idempotency_key(self, idempotency_key: str) -> MagicImportJob | None:
        """
        Find an existing job by idempotency key.

        Args:
            idempotency_key: The idempotency key to search for

        Returns:
            Matching job or None
        """
        for job_path in self.jobs_dir.glob("*.json"):
            try:
                data = json.loads(job_path.read_text())
                if data.get("idempotency_key") == idempotency_key:
                    return MagicImportJob(**data)
            except Exception:
                continue
        return None

    def create_job(
        self,
        pdf_content: bytes,
        pdf_filename: str,
        template_name: str,
        template_status: str = "published",
        template_version: str | None = None,
    ) -> MagicImportJob:
        """
        Create a new Magic Import job.

        Args:
            pdf_content: Raw PDF bytes
            pdf_filename: Original filename
            template_name: Target template name
            template_status: Template status (published/deprecated)
            template_version: Optional template version

        Returns:
            Created job object
        """
        job_id = uuid.uuid4().hex
        now = stored_utc_now()

        # Compute idempotency key for reproducibility
        idempotency_key = self.compute_idempotency_key(
            pdf_content, template_name, template_status, template_version
        )

        # Save PDF file
        pdf_path = self.pdfs_dir / f"{job_id}.pdf"
        pdf_path.write_bytes(pdf_content)

        job = MagicImportJob(
            job_id=job_id,
            status=JobStatus.UPLOADED,
            template_name=template_name,
            template_status=template_status,
            template_version=template_version,
            pdf_filename=pdf_filename,
            pdf_size_bytes=len(pdf_content),
            created_at=now,
            updated_at=now,
            progress=0.0,
            progress_message="Job created",
            idempotency_key=idempotency_key,
        )

        self._save_job(job)
        logger.info("Created job %s for %s (idem_key=%s)", job_id, pdf_filename, idempotency_key[:8])
        return job

    def get_job(self, job_id: str) -> MagicImportJob | None:
        """Get a job by ID."""
        job_path = self.jobs_dir / f"{job_id}.json"
        if not job_path.exists():
            return None

        data = json.loads(job_path.read_text())
        return MagicImportJob(**data)

    def update_job_status(
        self,
        job_id: str,
        status: JobStatus,
        progress: float | None = None,
        progress_message: str | None = None,
        error_message: str | None = None,
        pdf_info: PDFIndexInfo | None = None,
        doc_classification: DocumentClassification | None = None,
    ) -> MagicImportJob:
        """
        Update job status and optional fields.

        Raises FileNotFoundError if the job was deleted, so that a cancelled
        import stops at its next step.
        """
        job = self.get_job(job_id)
        if job is None:
            raise FileNotFoundError(f"Job {job_id} was deleted")

        update_data = {"status": status, "updated_at": stored_utc_now()}
        if progress is not None:
            update_data["progress"] = progress
        if progress_message is not None:
            update_data["progress_message"] = progress_message
        if error_message is not None:
            update_data["error_message"] = error_message
        if pdf_info is not None:
            update_data["pdf_info"] = pdf_info
        if doc_classification is not None:
            update_data["doc_classification"] = doc_classification

        job = job.model_copy(update=update_data)
        # "r+" does not create the file again if the job was deleted meanwhile
        with (self.jobs_dir / f"{job_id}.json").open("r+") as job_file:
            job_file.write(job.model_dump_json(indent=2))
            job_file.truncate()

        logger.info("Updated job %s: status=%s, progress=%.2f", job_id, status, job.progress)
        return job

    def save_index(self, index: PDFIndex) -> None:
        """Save PDF index to disk."""
        index_path = self.indices_dir / f"{index.job_id}.json"
        index_path.write_text(index.model_dump_json(indent=2))
        logger.debug("Saved index for job %s", index.job_id)

    def load_index(self, job_id: str) -> PDFIndex | None:
        """Load PDF index from disk."""
        index_path = self.indices_dir / f"{job_id}.json"
        if not index_path.exists():
            return None

        data = json.loads(index_path.read_text())
        return PDFIndex(**data)

    def save_result(self, result: MagicImportResult) -> None:
        """Save extraction result to disk."""
        result_path = self.results_dir / f"{result.job_id}.json"
        result_path.write_text(result.model_dump_json(indent=2))
        logger.debug("Saved result for job %s", result.job_id)

    def load_result(self, job_id: str) -> MagicImportResult | None:
        """Load extraction result from disk."""
        result_path = self.results_dir / f"{job_id}.json"
        if not result_path.exists():
            return None

        data = json.loads(result_path.read_text())
        return MagicImportResult(**data)

    def get_pdf_path(self, job_id: str) -> Path | None:
        """Get path to PDF file for a job."""
        pdf_path = self.pdfs_dir / f"{job_id}.pdf"
        if not pdf_path.exists():
            return None
        return pdf_path

    def delete_job(self, job_id: str) -> bool:
        """Delete a job and all associated files."""
        job_path = self.jobs_dir / f"{job_id}.json"
        deleted = job_path.exists()

        # The job file goes first: without it, a running import stops.
        # Another delete may run at the same time, so files may be gone already.
        job_path.unlink(missing_ok=True)
        (self.pdfs_dir / f"{job_id}.pdf").unlink(missing_ok=True)
        (self.indices_dir / f"{job_id}.json").unlink(missing_ok=True)
        (self.results_dir / f"{job_id}.json").unlink(missing_ok=True)
        self.delete_artifacts(job_id)

        if deleted:
            logger.info("Deleted job %s", job_id)

        return deleted

    def cleanup_expired_jobs(self) -> int:
        """Remove jobs older than TTL, and old files without a job. Returns number of jobs deleted."""
        ttl_hours = self.settings.magic_import_job_ttl_hours
        cutoff = datetime.now(UTC) - timedelta(hours=ttl_hours)
        deleted_count = 0

        for job_path in self.jobs_dir.glob("*.json"):
            try:
                data = json.loads(job_path.read_text())
                job = MagicImportJob(**data)

                if _creation_instant(job) < cutoff:
                    self.delete_job(job.job_id)
                    deleted_count += 1

            except Exception as e:
                logger.warning("Failed to check job %s: %s", job_path.stem, e)

        # At least one hour, so that a job that is being created keeps its files
        oldest = time.time() - max(ttl_hours, 1) * 3600
        for folder in (self.pdfs_dir, self.indices_dir, self.results_dir, self.artifacts_dir):
            for path in list(folder.iterdir()):
                if not re.fullmatch("[0-9a-f]{32}", path.stem):
                    continue  # not from an import
                try:
                    job_path = self.jobs_dir / f"{path.stem}.json"
                    if path.stat().st_mtime < oldest and not job_path.exists():
                        self.delete_job(path.stem)
                except OSError as e:
                    logger.warning("Failed to check file %s: %s", path.name, e)

        if deleted_count > 0:
            logger.info("Cleaned up %d expired jobs", deleted_count)

        return deleted_count

    def list_jobs(
        self,
        limit: int = 50,
        status: JobStatus | None = None,
    ) -> list[MagicImportJob]:
        """List recent jobs, optionally filtered by status."""
        jobs: list[MagicImportJob] = []

        for job_path in self.jobs_dir.glob("*.json"):
            try:
                data = json.loads(job_path.read_text())
                job = MagicImportJob(**data)

                if status is None or job.status == status:
                    jobs.append(job)

            except Exception as e:
                logger.warning("Failed to load job %s: %s", job_path.stem, e)

        # Sort by created_at descending
        jobs.sort(key=_creation_instant, reverse=True)
        return jobs[:limit]

    def _save_job(self, job: MagicImportJob) -> None:
        """Save job to disk."""
        job_path = self.jobs_dir / f"{job.job_id}.json"
        job_path.write_text(job.model_dump_json(indent=2))

    # ========================================================================
    # Artifact Persistence (for reproducibility and resume support)
    # ========================================================================

    def _get_artifact_dir(self, job_id: str) -> Path:
        """Get or create artifact directory for a job."""
        artifact_dir = self.artifacts_dir / job_id
        artifact_dir.mkdir(parents=True, exist_ok=True)
        return artifact_dir

    def save_artifact(
        self,
        job_id: str,
        artifact_type: ArtifactType,
        data: Any,
    ) -> Path:
        """
        Save an intermediate artifact for reproducibility.

        Args:
            job_id: Job ID
            artifact_type: Type of artifact (pdf_index, tables, candidates, etc.)
            data: Data to save (must be JSON-serializable or Pydantic model)

        Returns:
            Path to saved artifact file
        """
        artifact_dir = self._get_artifact_dir(job_id)
        artifact_path = artifact_dir / f"{artifact_type}.json"

        # Handle Pydantic models
        if hasattr(data, "model_dump_json"):
            artifact_path.write_text(data.model_dump_json(indent=2))
        elif hasattr(data, "model_dump"):
            artifact_path.write_text(json.dumps(data.model_dump(), indent=2, default=str))
        elif isinstance(data, list) and data and hasattr(data[0], "model_dump"):
            # List of Pydantic models
            artifact_path.write_text(
                json.dumps([item.model_dump() for item in data], indent=2, default=str)
            )
        else:
            artifact_path.write_text(json.dumps(data, indent=2, default=str))

        logger.debug("Saved artifact %s for job %s", artifact_type, job_id)
        return artifact_path

    def load_snippet_overrides(self, job_id: str) -> list[Snippet] | None:
        """
        Load the text that the user reviewed, or None if there was no review.

        Raises if the file cannot be read or the import was deleted, so that the
        whole PDF is not sent to the AI instead. Call it before slow work:
        cancelling deletes the file.
        """
        path = self.artifacts_dir / job_id / "snippet_overrides.json"
        if not path.exists():
            if self.get_job(job_id) is None:  # delete_job removes the job first
                raise FileNotFoundError("The import was deleted")
            return None
        return [Snippet.model_validate(item) for item in json.loads(path.read_text())]

    def load_artifact(
        self,
        job_id: str,
        artifact_type: ArtifactType,
    ) -> Any | None:
        """
        Load an intermediate artifact if it exists.

        Args:
            job_id: Job ID
            artifact_type: Type of artifact to load

        Returns:
            Loaded data or None if not found
        """
        artifact_path = self.artifacts_dir / job_id / f"{artifact_type}.json"

        if not artifact_path.exists():
            return None

        try:
            data = json.loads(artifact_path.read_text())
            logger.debug("Loaded artifact %s for job %s", artifact_type, job_id)
            return data
        except Exception as e:
            logger.warning(
                "Failed to load artifact %s for job %s: %s",
                artifact_type,
                job_id,
                e,
            )
            return None

    def list_artifacts(self, job_id: str) -> list[str]:
        """
        List all artifacts saved for a job.

        Args:
            job_id: Job ID

        Returns:
            List of artifact type names
        """
        artifact_dir = self.artifacts_dir / job_id
        if not artifact_dir.exists():
            return []

        return [
            p.stem for p in artifact_dir.glob("*.json")
        ]

    def delete_artifacts(self, job_id: str) -> int:
        """
        Delete all artifacts for a job.

        Args:
            job_id: Job ID

        Returns:
            Number of artifacts deleted
        """
        artifact_dir = self.artifacts_dir / job_id
        if not artifact_dir.exists():
            return 0

        count = 0
        for artifact_path in artifact_dir.glob("*.json"):
            artifact_path.unlink(missing_ok=True)
            count += 1

        # Remove empty directory
        try:
            artifact_dir.rmdir()
        except OSError:
            pass  # Directory not empty or other error

        logger.debug("Deleted %d artifacts for job %s", count, job_id)
        return count

    def append_to_audit_log(
        self,
        job_id: str,
        step: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        """
        Append an entry to the job's audit log.

        Args:
            job_id: Job ID
            step: Processing step name
            details: Optional additional details
        """
        # Load existing audit log or create new
        audit_log = self.load_artifact(job_id, "audit_log") or []

        entry = {
            "timestamp": stored_utc_now().isoformat(),
            "step": step,
        }
        if details:
            entry["details"] = details

        audit_log.append(entry)
        self.save_artifact(job_id, "audit_log", audit_log)
