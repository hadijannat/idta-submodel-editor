# SPDX-License-Identifier: MPL-2.0
"""Bind a human review to its exact held preview, without storing the submission."""

from __future__ import annotations

import hashlib
import json
import re

from app.schemas.template_ops import (
    FormDataMigrationRequest,
    FormDataMigrationResult,
    MigrationReview,
    MigrationReviewGroup,
)


def crosses_major(source: str | None, target: str | None) -> bool:
    """A sparse draft may match every supplied path across incompatible major lines."""

    def major(label):
        match = re.match(r"^[vV]?([0-9]+)(?:[.\-]|$)", label or "")
        return match[1].lstrip("0") if match else None

    before, after = major(source), major(target)
    return before is not None and after is not None and before != after


class ReviewFindings:
    def __init__(self) -> None:
        self._groups: dict[str, MigrationReviewGroup] = {}

    def add(self, reason: str, path: str, index: int) -> None:
        if reason not in self._groups:
            self._groups[reason] = MigrationReviewGroup(reason=reason)
        group = self._groups[reason]
        group.paths.append(path)
        group.warning_indexes.append(index)

    def bind(
        self, request: FormDataMigrationRequest, result: FormDataMigrationResult
    ) -> MigrationReview | None:
        # A stale source, implicit version or missing package has no stable review identity.
        if (
            result.can_apply
            or not result.warnings
            or not request.source_version
            or not request.target_version
            or not result.target_sha256
            or not result.source_sha256
            or request.source_sha256 != result.source_sha256
        ):
            return None

        groups = list(self._groups.values())
        linked = {i for group in groups for i in group.warning_indexes}
        other = [i for i in range(len(result.warnings)) if i not in linked]
        if other:
            groups.append(
                MigrationReviewGroup(
                    reason="Release and package checks", warning_indexes=other
                )
            )
        # Bind the actual payload as well as each declared digest. A refusal may
        # itself be due to invalid bytes or an incorrect declared fingerprint.
        # Avoid making another copy of a potentially large Base64 submission.
        context = {
            "format": "idta-classic-held-draft-1",
            "request": request.model_dump(exclude={"attachments"}),
            "selected": [
                {
                    **part.model_dump(exclude={"dataBase64"}),
                    "encodedSha256": hashlib.sha256(
                        part.dataBase64.encode()
                    ).hexdigest(),
                }
                for part in request.attachments
            ],
            "source": result.source_sha256,
            "target": result.target_sha256,
            "verified": result.target_verified,
            "paths": [
                [move.original_path, move.migrated_path, move.match_reason]
                for move in result.value_migrations
            ],
            "warnings": result.warnings,
            "groups": [group.model_dump() for group in groups],
        }
        encoded = json.dumps(
            context, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
        return MigrationReview(
            sha256=hashlib.sha256(encoded).hexdigest(),
            selected_file_sha256s=[part.sha256 for part in request.attachments],
            groups=groups,
        )
