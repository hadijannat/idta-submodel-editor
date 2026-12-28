# SPDX-License-Identifier: MPL-2.0
"""UTC timestamps for existing offset-free editor records."""

from datetime import UTC, datetime


def stored_utc_now() -> datetime:
    """Preserve the UTC representation used by earlier files, API responses and SQLite."""
    return datetime.now(UTC).replace(tzinfo=None)
