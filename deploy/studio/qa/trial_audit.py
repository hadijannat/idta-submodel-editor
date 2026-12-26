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
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

from recover_audit import decode, restore

REVIEW = "/api/studio/review"
MARKER = b'{"event":"studio.request"'
CHECKPOINT_WAVES = 10


def _follow(stream, pending, replica=None):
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
                pending.put(raw if replica is None else (replica, raw))
    except (ValueError, OSError):
        # Never pass fragments of the container log into diagnostics.
        pending.put(None)


class Journal:
    """Hold only synthetic review events, with a separate browser witness."""

    def __init__(
        self, primary: Path, backup: Path, pending: queue.Queue, replicas: int = 1
    ):
        self.sources = {"events": primary / "events", "witness": primary / "witness"}
        self.copies = {name: backup / name for name in self.sources}
        self.hashes = {name: hashlib.sha256() for name in self.sources}
        self.offsets = dict.fromkeys(self.sources, 0)
        self.pending = pending
        self.totals = [0] * replicas
        self.balanced_waves = 0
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
        counts = [0] * len(self.totals)
        with self.sources["events"].open("ab") as events:
            for _ in rows:
                try:
                    raw = self.pending.get(timeout=5)
                except queue.Empty:
                    raise RuntimeError("The audit collector fell behind.") from None
                if raw is None:
                    raise RuntimeError("The audit collector refused a record.")
                replica, raw = raw if isinstance(raw, tuple) else (0, raw)
                counts[replica] += 1
                self.totals[replica] += 1
                events.write(raw)
                self.hashes["events"].update(raw)
                self.requests += 1
        self.balanced_waves += int(all(counts))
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
            "reviewsByReplica": self.totals,
            "wavesUsingAllReplicas": self.balanced_waves,
        }


@contextmanager
def _collector(web: str, pending: queue.Queue, replica: int):
    with subprocess.Popen(
        ["docker", "logs", "--follow", web],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as process:
        reader = threading.Thread(
            target=_follow, args=(process.stdout, pending, replica), daemon=True
        )
        reader.start()
        try:
            yield
            if process.poll() is not None or not reader.is_alive():
                raise RuntimeError("The live audit stream is incomplete.")
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            reader.join(timeout=5)
        if reader.is_alive():
            raise RuntimeError("The audit collector did not stop.")


@contextmanager
def archive(instances: tuple[str, ...], primary: Path, backup: Path):
    if not instances or len(set(instances)) != len(instances):
        raise ValueError("Each service instance needs its own audit stream.")
    pending = queue.Queue()
    with ExitStack() as stack:
        for index, web in enumerate(instances):
            stack.enter_context(_collector(web, pending, index))
        journal = Journal(primary, backup, pending, len(instances))
        yield journal
        if not journal.requests:
            raise RuntimeError("No reviews were recorded.")
        journal.checkpoint()
    if not pending.empty():
        raise RuntimeError("The audit collector has unmatched events.")


def audited_trial(measure, lab, image, plan, samples, users):
    instances = (lab.web, lab.peer) if lab.peer else (lab.web,)
    with (
        tempfile.TemporaryDirectory() as backup,
        tempfile.TemporaryDirectory() as fresh,
    ):
        with (
            tempfile.TemporaryDirectory() as primary,
            archive(instances, Path(primary), Path(backup)) as journal,
        ):
            report = measure(lab, image, plan, samples, journal)
        proof = journal.rebuild(Path(fresh), users)
        report["auditRecovery"] = proof
        report["thresholdsMet"] = (
            report["thresholdsMet"]
            and proof["longestCheckpointIntervalSeconds"] <= 900
            and proof["verifiedSeconds"] <= 14_400
            and proof["wavesUsingAllReplicas"] == report["waves"]
            and sum(proof["reviewsByReplica"]) == report["summary"]["count"]
        )
        return report
