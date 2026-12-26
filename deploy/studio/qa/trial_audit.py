# SPDX-License-Identifier: MPL-2.0
"""Recover the review stream for one synthetic service trial on the local host."""

from __future__ import annotations

import hashlib
import json
import os
import queue
import sqlite3
import subprocess
import tempfile
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path

from recover_audit import decode, restore

REVIEW = "/api/studio/review"
MARKER = b'{"event":"studio.request"'
CHECKPOINT_WAVES = 10


def _follow(stream, pending):
    try:
        for line in stream:
            start = line.find(MARKER)
            if start == -1:
                if b"studio.request" in line:
                    raise ValueError("Unexpected event prefix.")
                continue
            raw = line[start:]
            event = decode(raw)
            if event["route"] == REVIEW:
                pending.put(raw)
    except (ValueError, OSError):
        # Never pass fragments of the container log into diagnostics.
        pending.put(None)


class Journal:
    """Hold only synthetic review events, with a separate browser witness."""

    def __init__(self, primary: Path, backup: Path, pending: queue.Queue):
        self.sources = {"events": primary / "events", "witness": primary / "witness"}
        self.copies = {name: backup / name for name in self.sources}
        self.hashes = {name: hashlib.sha256() for name in self.sources}
        self.offsets = dict.fromkeys(self.sources, 0)
        self.pending = pending
        self.last = time.monotonic()
        self.longest = 0.0
        self.requests = self.waves = self.backups = 0

    def record(self, rows):
        # Request IDs are needed only for local reconciliation. They never enter
        # the retained trial samples, console output, or aggregate report.
        with self.sources["witness"].open("ab") as witness:
            for sample in rows:
                trace = sample.pop("request", None)
                row = {
                    "request": trace,
                    "time": int((sample["at"] + sample["ms"]) / 1000),
                    "method": "POST",
                    "route": REVIEW,
                    "status": sample["status"],
                }
                raw = (json.dumps(row, separators=(",", ":")) + "\n").encode()
                decode(raw, witness=True)
                witness.write(raw)
                self.hashes["witness"].update(raw)
        with self.sources["events"].open("ab") as events:
            for _ in rows:
                try:
                    raw = self.pending.get(timeout=5)
                except queue.Empty:
                    raise RuntimeError("The audit collector fell behind.") from None
                if raw is None:
                    raise RuntimeError("The audit collector refused a record.")
                events.write(raw)
                self.hashes["events"].update(raw)
                self.requests += 1
        self.waves += 1
        if self.waves % CHECKPOINT_WAVES == 0:
            self.checkpoint()

    def checkpoint(self):
        for key, source in self.sources.items():
            with source.open("rb") as stream, self.copies[key].open("ab") as target:
                stream.seek(self.offsets[key])
                target.write(stream.read())
                target.flush()
                os.fsync(target.fileno())
                self.offsets[key] = stream.tell()
        now = time.monotonic()
        self.longest = max(self.longest, now - self.last)
        self.last = now
        self.backups += 1

    def rebuild(self, directory: Path, users: int) -> dict:
        if any(source.exists() for source in self.sources.values()):
            raise RuntimeError("The primary journal must be offline before recovery.")
        db = directory / "requests.sqlite"
        start = time.monotonic()
        report = restore(
            self.copies["events"],
            self.copies["witness"],
            db,
            events_sha256=self.hashes["events"].hexdigest(),
            witness_sha256=self.hashes["witness"].hexdigest(),
            incident=int(time.time()),
        )
        with closing(
            sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as conn:
            distribution = conn.execute(
                "SELECT count(*) FROM requests GROUP BY actor"
            ).fetchall()
        if (
            report["requestsMatched"] != self.requests
            or report["distinctPseudonyms"] != users
            or sorted(distribution) != [(self.waves,)] * users
        ):
            raise RuntimeError("Missing or unexpected review activity after restore.")
        return {
            **report,
            "scope": "Same host, private temporary files. Review route only. Browser IDs and outcomes compared with service events. No identity-store, site or off-host recovery.",
            "primaryJournalOffline": True,
            "checkpoints": self.backups,
            "longestCheckpointIntervalSeconds": round(self.longest, 3),
            "verifiedSeconds": round(time.monotonic() - start, 3),
            "reviewsPerPseudonym": self.waves,
        }


@contextmanager
def archive(web: str, primary: Path, backup: Path):
    pending = queue.Queue()
    with subprocess.Popen(
        ["docker", "logs", "--follow", web],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as process:
        reader = threading.Thread(
            target=_follow, args=(process.stdout, pending), daemon=True
        )
        reader.start()
        journal = Journal(primary, backup, pending)
        try:
            yield journal
            if not journal.requests or process.poll() is not None:
                raise RuntimeError("The live audit stream is incomplete.")
            journal.checkpoint()
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            reader.join(timeout=5)
        if reader.is_alive() or not pending.empty():
            raise RuntimeError("The audit collector has unmatched events.")


def audited_trial(measure, lab, image, plan, samples, users):
    with (
        tempfile.TemporaryDirectory() as backup,
        tempfile.TemporaryDirectory() as fresh,
    ):
        with (
            tempfile.TemporaryDirectory() as primary,
            archive(lab.web, Path(primary), Path(backup)) as journal,
        ):
            report = measure(lab, image, plan, samples, journal)
        proof = journal.rebuild(Path(fresh), users)
        report["auditRecovery"] = proof
        report["thresholdsMet"] = (
            report["thresholdsMet"]
            and proof["longestCheckpointIntervalSeconds"] <= 900
            and proof["verifiedSeconds"] <= 14_400
        )
        return report
