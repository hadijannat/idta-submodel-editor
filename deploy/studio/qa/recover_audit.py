# SPDX-License-Identifier: MPL-2.0
"""Rebuild a private Studio audit index from two independently retained exports.

The application event export is JSON Lines. Its witness is the gateway or client
view of those same completed requests. The two file digests and incident time
must come from the operator's separately protected record. Nothing is published
until the complete sets agree and the reopened SQLite database passes checks.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

ROUTES = frozenset(
    {
        "/api/session/config",
        "/api/session",
        "/api/studio/templates",
        "/api/studio/guides/{code}",
        "/api/studio/requirements/schema",
        "/api/studio/requirements/fields/{code}",
        "/api/studio/catalogue",
        "/api/studio/requirements/validate",
        "/api/studio/requirements/issue",
        "/api/studio/inspect",
        "/api/studio/inspect-quantities",
        "/api/studio/review",
        "/api/studio/open",
        "/api/studio/part-type",
        "/ops/metrics",
        "other",
    }
)
COMMON = frozenset({"request", "time", "method", "route", "status"})
FIELDS = COMMON | {"event", "actor", "milliseconds"}
TRACE = re.compile("[a-f0-9]{32}")
MAX_LINE = 1024
MAX_SKEW = 30  # seconds between gateway/client and service clocks at response


def _fields(pairs):
    item = dict(pairs)
    if len(item) != len(pairs):
        raise ValueError("Duplicate audit field.")
    return item


def decode(raw: bytes, *, witness: bool = False) -> dict:
    """Refuse extra fields, raw paths, credentials, non-finite times and ambiguous JSON."""
    if len(raw) > MAX_LINE or not raw.endswith(b"\n"):
        raise ValueError("Incomplete or oversized audit record.")
    try:
        row = json.loads(raw.decode("utf-8"), object_pairs_hook=_fields)
        if (
            not isinstance(row, dict)
            or set(row) != (COMMON if witness else FIELDS)
            or not TRACE.fullmatch(row["request"])
            or row["route"] not in ROUTES
            or row["method"] not in {"GET", "POST", "other"}
            or type(row["time"]) is not int
            or not 0 < row["time"] < 2**63
            or type(row["status"]) is not int
            or not 100 <= row["status"] <= 599
        ):
            raise ValueError
        if not witness:
            elapsed = row["milliseconds"]
            if (
                row["event"] != "studio.request"
                or (row["actor"] is not None and not TRACE.fullmatch(row["actor"]))
                or type(elapsed) not in (int, float)
                or not math.isfinite(elapsed)
                or not 0 <= elapsed <= 86_400_000
            ):
                raise ValueError
        return row
    except (ValueError, TypeError, RecursionError, OverflowError):
        # A decoder exception can include untrusted field contents.
        raise ValueError("Unexpected audit shape or value.") from None


def _read(source: Path, expected: str, *, witness: bool):
    if not re.fullmatch("[a-f0-9]{64}", expected):
        raise ValueError("Supply the approved SHA-256 for each input.")
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        while raw := stream.readline(MAX_LINE + 1):
            digest.update(raw)
            yield decode(raw, witness=witness)
    if digest.hexdigest() != expected:
        raise ValueError("An export differs from its approved digest.")


def _load(db, events, witnesses, incident, max_age):
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA temp_store=MEMORY")
    db.execute(
        """CREATE TABLE requests (
        request TEXT PRIMARY KEY NOT NULL, time INTEGER NOT NULL,
        method TEXT NOT NULL, route TEXT NOT NULL, status INTEGER NOT NULL,
        actor TEXT, milliseconds REAL NOT NULL) WITHOUT ROWID"""
    )
    db.execute(
        """CREATE TEMP TABLE observed (
        request TEXT PRIMARY KEY NOT NULL, time INTEGER NOT NULL,
        method TEXT NOT NULL, route TEXT NOT NULL, status INTEGER NOT NULL) WITHOUT ROWID"""
    )
    try:
        db.executemany(
            "INSERT INTO requests VALUES (:request,:time,:method,:route,:status,:actor,:milliseconds)",
            events,
        )
        db.executemany(
            "INSERT INTO observed VALUES (:request,:time,:method,:route,:status)",
            witnesses,
        )
    except sqlite3.IntegrityError:
        raise ValueError("Repeated request ID in an export.") from None
    count, actors, latest = db.execute(
        "SELECT count(*), count(DISTINCT actor), max(time) FROM requests"
    ).fetchone()
    observed, last_seen = db.execute(
        "SELECT count(*), max(time) FROM observed"
    ).fetchone()
    if not count or count != observed:
        raise ValueError("Empty or unequal request sets.")
    mismatch = db.execute(
        """SELECT 1 FROM requests r LEFT JOIN observed o USING (request)
        WHERE o.request IS NULL OR r.route != o.route OR r.method != o.method
        OR r.status != o.status OR abs(r.time-o.time) > ? LIMIT 1""",
        (MAX_SKEW,),
    ).fetchone()
    if mismatch:
        raise ValueError("Recovered requests differ from the independent record.")
    age = incident - min(latest, last_seen)
    if max(latest, last_seen) > incident:
        raise ValueError("The export contains activity after the incident cutoff.")
    if age > max_age:
        raise ValueError("The last recovered activity is too old for this target.")
    db.execute("CREATE INDEX request_time ON requests(time)")
    db.commit()
    return {
        "requestsMatched": count,
        "distinctPseudonyms": actors,
        "cutoffEpochSeconds": incident,
        "latestEventEpochSeconds": latest,
        "latestWitnessEpochSeconds": last_seen,
        "lastActivityAgeSeconds": age,
        "maxActivityAgeSeconds": max_age,
    }


def restore(
    events: Path,
    witness: Path,
    output: Path,
    *,
    events_sha256: str,
    witness_sha256: str,
    incident: int,
    max_age: int = 900,
) -> dict:
    """Restore only into a new file, inside an approved private directory."""
    if (
        type(incident) is not int
        or incident <= 0
        or type(max_age) is not int
        or max_age < 0
    ):
        raise ValueError("Use an incident epoch and a nonnegative freshness target.")
    if output.exists() or output.is_symlink():
        raise FileExistsError("Choose a new private output file.")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        db_file = Path(tmp) / "restored.sqlite"
        db_file.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(db_file)) as db:
            report = _load(
                db,
                _read(events, events_sha256, witness=False),
                _read(witness, witness_sha256, witness=True),
                incident,
                max_age,
            )
        # Re-read through a new connection before exposing a searchable index.
        with closing(
            sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            if (
                db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or db.execute("SELECT count(*) FROM requests").fetchone()[0]
                != report["requestsMatched"]
            ):
                raise ValueError("The rebuilt index did not pass its integrity check.")
        # On the same filesystem link is atomic and never replaces an existing name.
        os.link(db_file, output)
    return {
        **report,
        "integrity": "ok",
        "rebuildSeconds": round(time.monotonic() - start, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, required=True)
    parser.add_argument("--witness", type=Path, required=True)
    parser.add_argument("--events-sha256", required=True)
    parser.add_argument("--witness-sha256", required=True)
    parser.add_argument(
        "--incident", type=int, required=True, help="Unix time in seconds."
    )
    parser.add_argument(
        "--max-age", type=int, default=900, help="Seconds since latest activity."
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="A fresh, private SQLite file."
    )
    args = parser.parse_args()
    try:
        report = restore(**vars(args))
    except (OSError, sqlite3.Error):
        parser.exit(1, "Restore stopped. Check storage, permissions and fresh paths.\n")
    except ValueError as exc:
        parser.exit(1, f"Restore stopped. {exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
