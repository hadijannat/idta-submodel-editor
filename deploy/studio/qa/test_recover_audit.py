# SPDX-License-Identifier: MPL-2.0
"""A complete trace set is required even if row counts and checksums agree."""

import hashlib
import io
import json
import queue
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from recover_audit import COMMON, MAX_LINE, decode, restore
from trial_audit import REVIEW, Journal, _follow, archive


def event(number, **updates):
    return {
        "event": "studio.request",
        "request": f"{number:032x}",
        "time": 1000,
        "actor": "c" * 32,
        "route": REVIEW,
        "method": "POST",
        "status": 200,
        "milliseconds": 200.1,
        **updates,
    }


def raw(row):
    return (json.dumps(row, separators=(",", ":")) + "\n").encode()


def receipt(row):
    return {key: row[key] for key in COMMON}


class RecoverAuditTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.a = self.root / "events"
        self.b = self.root / "observations"
        self.output = self.root / "new ?# index.db"
        self.rows = [event(1), event(2, status=401, actor=None), event(3, status=403)]
        self.seen = list(map(receipt, reversed(self.rows)))

    def recover(self, **kw):
        self.a.write_bytes(b"".join(map(raw, self.rows)))
        self.b.write_bytes(b"".join(map(raw, self.seen)))
        settings = {
            "events_sha256": hashlib.sha256(self.a.read_bytes()).hexdigest(),
            "witness_sha256": hashlib.sha256(self.b.read_bytes()).hexdigest(),
            "incident": 1015,
            **kw,
        }
        return restore(self.a, self.b, self.output, **settings)

    def test_complete_recovery_including_refusals(self):
        report = self.recover()
        self.assertEqual(report["requestsMatched"], 3)
        self.assertEqual(report["distinctPseudonyms"], 1)
        self.assertEqual(report["lastActivityAgeSeconds"], 15)
        self.assertEqual(self.output.stat().st_mode & 0o077, 0)
        self.assertNotIn(self.rows[0]["request"], str(report))
        self.assertNotIn(self.rows[0]["actor"], str(report))
        with closing(sqlite3.connect(self.output)) as db:
            self.assertEqual(
                db.execute(
                    "SELECT status FROM requests WHERE request=?",
                    (self.rows[1]["request"],),
                ).fetchone(),
                (401,),
            )
            self.assertEqual(
                db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall(),
                [("requests",)],
            )

    def test_sanitized_errors_and_rejection_of_unexpected_data(self):
        invalid = [
            raw(event(1))[:-1],
            b" " * MAX_LINE + b"\n",
            b"\xff\n",
            b"null\n",
            b'{"a":1,"a":2}\n',
            raw(event(1)).replace(b'"status":200', b'"status":500,"status":200'),
            raw(event(1, raw="private")),
            raw(event(1, request="../private")),
            raw(event(1, actor="private")),
            raw(event(1, method="private")),
            raw(event(1, route="/api/studio/review?token=private")),
            raw(event(1, route=["private"])),
            raw(event(1, event="private")),
            raw(event(1, time=True)),
            raw(event(1, time=-42)),
            raw(event(1, time=2**65)),
            raw(event(1, status=20)),
            raw(event(1, status="200")),
            raw(event(1, status=False)),
            raw(event(1, milliseconds=True)),
            raw(event(1, milliseconds=-2)),
            raw(event(1, milliseconds=float("inf"))),
            raw(event(1, milliseconds=float("nan"))),
        ]
        for line in invalid:
            with self.subTest(case=invalid.index(line)):
                with self.assertRaises(ValueError) as error:
                    decode(line)
                self.assertNotIn("private", str(error.exception))
        with self.assertRaises(ValueError):
            decode(raw(event(1)), witness=True)

    def test_missing_repeated_or_mismatched_independent_rows(self):
        for change in (
            lambda: self.seen.pop(),
            lambda: self.rows.append(event(4)),
            lambda: self.rows.append(event(1)),
            lambda: self.seen.append(self.seen[0]),
            lambda: self.seen[0].update(request="a" * 32),
            lambda: self.seen[0].update(route="/api/studio/open"),
            lambda: self.seen[0].update(method="GET"),
            lambda: self.seen[0].update(status=200),
            lambda: self.seen[0].update(time=969),
            lambda: self.seen[0].update(actor=None),
        ):
            rows, seen = self.rows.copy(), [x.copy() for x in self.seen]
            change()
            with self.assertRaises(ValueError):
                self.recover()
            self.assertFalse(self.output.exists())
            self.rows, self.seen = rows, seen

    def test_time_and_integrity_checks_precede_publication(self):
        for invalid in (
            {"events_sha256": "0" * 64},
            {"witness_sha256": "0" * 64},
            {"events_sha256": "private"},
            {"incident": 999},
            {"incident": 1901},
            {"max_age": 14},
            {"max_age": -1},
        ):
            with self.assertRaises(ValueError):
                self.recover(**invalid)
            self.assertFalse(self.output.exists())
            self.assertEqual(set(self.root.iterdir()), {self.a, self.b})
        self.assertEqual(self.recover(incident=1900)["lastActivityAgeSeconds"], 900)

    def test_empty_or_overwritten_result_refused(self):
        self.rows.clear()
        self.seen.clear()
        with self.assertRaises(ValueError):
            self.recover()
        self.output.write_bytes(b"retained")
        with self.assertRaises(FileExistsError):
            self.recover()
        self.assertEqual(self.output.read_bytes(), b"retained")

    def test_dangling_output_link_is_never_followed(self):
        target = self.root / "unrelated"
        self.output.symlink_to(target)
        with self.assertRaises(FileExistsError):
            self.recover()
        self.assertFalse(target.exists())

    def test_live_reader_uses_only_review_events_and_refuses_unexpected_format(self):
        pending = queue.Queue()
        content = (
            b"startup\n"
            + raw(event(1, route="/api/session"))
            + b"INFO: "
            + raw(event(2))
        )
        _follow(io.BytesIO(content), pending)
        self.assertEqual(pending.get_nowait(), raw(event(2)))
        self.assertTrue(pending.empty())
        _follow(io.BytesIO(raw(event(3, extra="private"))), pending)
        self.assertIsNone(pending.get_nowait())
        _follow(io.BytesIO(b"studio.request unknown\n"), pending)
        self.assertIsNone(pending.get_nowait())

    def test_roll_forward_and_remove_sensitive_fields(self):
        pending = queue.Queue()
        second = 1000
        with tempfile.TemporaryDirectory() as primary:
            journal = Journal(Path(primary), self.root, pending)
            for i in range(11):
                pending.put(raw(event(i)))
                samples = [
                    {
                        "request": f"{i:032x}",
                        "at": second * 1000,
                        "ms": 22.0,
                        "status": 200,
                    }
                ]
                journal.record(samples)
                self.assertNotIn("request", samples[0])
            self.assertEqual(journal.backups, 1)
            journal.checkpoint()
            with self.assertRaisesRegex(RuntimeError, "offline"):
                journal.rebuild(self.root, 1)
        with patch.object(time, "time", return_value=1015):
            result = journal.rebuild(self.root, 1)
        self.assertEqual(result["requestsMatched"], 11)
        self.assertEqual(result["reviewsPerPseudonym"], 11)
        self.assertEqual(result["checkpoints"], 2)
        self.assertTrue(result["primaryJournalOffline"])

    def test_two_collectors_preserve_each_copy_and_report_unbalanced_waves(self):
        pending = queue.Queue()
        with tempfile.TemporaryDirectory() as primary:
            journal = Journal(Path(primary), self.root, pending, replicas=2)
            for i in range(2):
                samples = []
                for j, actor in enumerate(("a" * 32, "b" * 32)):
                    n = i * 2 + j
                    _follow(
                        io.BytesIO(raw(event(n, actor=actor))),
                        pending,
                        j if i == 0 else 0,
                    )
                    samples.append(
                        {
                            "request": f"{n:032x}",
                            "at": 1000000,
                            "ms": 22.0,
                            "status": 200,
                        }
                    )
                journal.record(samples)
            journal.checkpoint()
        with patch.object(time, "time", return_value=1015):
            result = journal.rebuild(self.root, 2)
        self.assertEqual(result["reviewsByReplica"], [3, 1])
        self.assertEqual(result["requestsMatched"], 4)
        self.assertEqual(result["wavesUsingAllReplicas"], 1)

    def test_duplicate_service_streams_are_invalid(self):
        for instances in ((), ("same", "same")):
            with (
                self.assertRaises(ValueError),
                archive(instances, self.root, self.root),
            ):
                self.fail("A duplicate service cannot count twice.")

    def test_role_rehearsal_matches_verbatim_traces_and_preserves_no_identifiers(self):
        from types import SimpleNamespace

        from rehearse import check_audit

        log = b"".join(b"INFO: " + raw(row) for row in self.rows).decode()
        with patch.object(time, "time", return_value=1015):
            result = check_audit(SimpleNamespace(users={}), log, self.seen)
            self.assertEqual(result["recovery"]["requestsMatched"], 3)
            self.assertEqual(result["selectedStatuses"]["403"], 1)
            self.assertNotIn(self.rows[0]["request"], str(result))
            with self.assertRaisesRegex(RuntimeError, "count mismatch"):
                check_audit(SimpleNamespace(users={}), log, self.seen[:-1])
            self.seen[0]["request"] = "0" * 32
            with self.assertRaisesRegex(ValueError, "independent record"):
                check_audit(SimpleNamespace(users={}), log, self.seen)
            with self.assertRaisesRegex(RuntimeError, "Unexpected audit"):
                check_audit(SimpleNamespace(users={}), log + "studio.request malformed")

    def test_partial_checkpoint_is_held_even_if_the_primary_disappears(self):
        pending = queue.Queue()
        with tempfile.TemporaryDirectory() as primary:
            journal = Journal(Path(primary), self.root, pending)
            for i in range(11):
                pending.put(raw(event(i)))
                journal.record(
                    [{"request": f"{i:032x}", "at": 1000000, "ms": 10, "status": 200}]
                )
            self.assertEqual(journal.backups, 1)
        with (
            patch.object(time, "time", return_value=1015),
            self.assertRaisesRegex(ValueError, "approved digest"),
        ):
            journal.rebuild(self.root, 1)
        self.assertFalse((self.root / "requests.sqlite").exists())
