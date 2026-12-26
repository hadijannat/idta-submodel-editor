# SPDX-License-Identifier: MPL-2.0
"""Reproduce the two-replica report without trusting its own pass flag."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import review_trial as review
import trial
from test_trial import run_events

IMAGE = "sha256:" + "1" * 64


def samples(plan="preflight"):
    events = run_events(plan)
    header = events[0]
    with patch.object(sys, "path", [str(trial.ROOT / "backend"), *sys.path]):
        payloads = [
            {k: v for k, v in c.items() if k != "payload"} for c in trial.cases()
        ]
    header.update(
        image=IMAGE,
        identity=trial.KEYCLOAK,
        identityProfile={
            "mode": "start",
            "database": trial.POSTGRES,
            "tlsConnectionsAtStart": 2,
        },
        replicas=2,
        platform="Linux aarch64",
        routing=review.ROUTING,
        limitScope="Per replica",
        cpuLimit=2.0,
        memoryLimitBytes=1536 * 1024**2,
        payloads=payloads,
        scope=review.SCOPE,
        method=review.METHOD,
    )
    for event in events:
        if event["type"] == "sessions":
            event["elapsedMs"] = 100
        if event["type"] == "start":
            event["browser"] = "151.0.7922.34"
        if event["type"] in ("start", "finish"):
            instant = datetime.fromisoformat(event["utc"])
            event["utc"] = instant.isoformat(timespec="milliseconds").replace(
                "+00:00", "Z"
            )
    if plan == "burst":
        events.insert(8, events.pop(4))
    return events


def report(events):
    result = trial.summarize(events)
    waves = result["waves"]
    count = result["summary"]["count"]
    last = max(int((r["at"] + r["ms"]) / 1000) for r in events[-2]["rows"])
    result.update(
        identityTLSConnectionsAtEnd=5,
        auditRecovery={
            "requestsMatched": count,
            "distinctPseudonyms": result["users"],
            "cutoffEpochSeconds": last + 1,
            "latestEventEpochSeconds": last,
            "latestWitnessEpochSeconds": last,
            "lastActivityAgeSeconds": 1,
            "maxActivityAgeSeconds": 900,
            "integrity": "ok",
            "rebuildSeconds": 0.003,
            "scope": review.RECOVERY,
            "primaryJournalOffline": True,
            "checkpoints": waves // 10 + 1,
            "longestCheckpointIntervalSeconds": 75.0 if waves == 3 else 280.0,
            "verifiedSeconds": 0.004,
            "reviewsPerPseudonym": waves,
            "reviewsByReplica": [count // 2, count - count // 2],
            "wavesUsingAllReplicas": waves,
        },
    )
    return result


def lines(events):
    return "".join(json.dumps(e) + "\n" for e in events).encode()


class TrialReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = samples()
        cls.report = report(cls.events)

    def verify(self, events=None, raw=None, **options):
        return review.verify(
            lines(self.events if events is None else events),
            json.dumps(self.report if raw is None else raw).encode(),
            image=IMAGE,
            plan="preflight",
            **options,
        )

    def test_isolated_cli_reads_only_two_files(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            log = folder / "samples.jsonl"
            summary = folder / "trial.json"
            log.write_bytes(lines(self.events))
            summary.write_text(json.dumps(self.report))
            args = [
                sys.executable,
                "-I",
                "-S",
                str(Path(review.__file__).resolve()),
                "--image",
                IMAGE,
                "--plan",
                "preflight",
                "--samples",
                str(log),
                "--report",
                str(summary),
            ]

            def check(status, expected, *extra):
                proc = subprocess.run(
                    [*args, *extra], cwd=d, capture_output=True, timeout=15, check=False
                )
                self.assertEqual(proc.returncode, status, proc.stdout)
                self.assertEqual(proc.stderr, b"")
                self.assertNotIn(b"secret-marker", proc.stdout)
                self.assertEqual(json.loads(proc.stdout)["result"], expected)

            first = hashlib.sha256(log.read_bytes()).hexdigest()
            second = hashlib.sha256(summary.read_bytes()).hexdigest()
            pins = ["--samples-sha256", first, "--report-sha256", second]
            check(0, "consistent", *pins)
            check(2, "invalid", *pins[:2])
            summary.write_bytes(summary.read_bytes() + b"\n")
            check(2, "invalid", *pins)
            summary.write_text('{"extra":"secret-marker"}')
            check(2, "invalid")
            summary.write_text(json.dumps(self.report))
            log.write_bytes(
                lines(self.events).replace(
                    b'"type": "trial"', b'"type":"trial","type":"trial"'
                )
            )
            check(2, "invalid")
            log.write_bytes(b'{"type":NaN}\n')
            check(2, "invalid")
            self.assertEqual({log, summary}, set(folder.iterdir()))

    def test_valid_summary_and_digest(self):
        proof = self.verify()
        self.assertEqual(proof["summary"], self.report["summary"])
        self.assertEqual(
            proof["samplesSha256"], hashlib.sha256(lines(self.events)).hexdigest()
        )
        self.assertEqual(proof["result"], "consistent")
        self.assertNotIn("browser", proof)

    def test_burst_calculations_and_forced_renewal(self):
        entries = samples("burst")
        raw = json.dumps(report(entries)).encode()
        check = review.verify(lines(entries), raw, plan="burst", image=IMAGE)
        self.assertEqual(check["summary"]["verified"], 550)
        entries.insert(4, entries.pop(8))
        with self.assertRaises(ValueError):
            review.verify(lines(entries), raw, plan="burst", image=IMAGE)

    def test_incomplete_or_altered_samples(self):
        for change in (
            lambda es: es.pop(),
            lambda es: es.pop(4),
            lambda es: es.insert(4, es[4]),
            lambda es: es[3]["rows"].pop(),
            lambda es: es[3]["rows"].reverse(),
            lambda es: es[3]["rows"][0].update(request="private"),
            lambda es: es[3]["rows"][0].update(status=True),
            lambda es: es[3]["rows"][0].update(at=0),
            lambda es: es[3]["rows"][0].update(ms=-1),
            lambda es: es[3]["rows"][0].update(ms=float("nan")),
            lambda es: es[3]["rows"][0].update(verified=1),
            lambda es: es[3].update(wave=False),
            lambda es: es[3].update(driftMs=0.0),
            lambda es: es[3].update(overlapMs=0),
            lambda es: es[3].update(spreadMs=1),
            lambda es: es[3].update(elapsedMs=5001),
            lambda es: es[4].update(renew=1),
            lambda es: es[-1].update(elapsedMs=90000),
            lambda es: es[-1].update(utc="2022-01-01T00:00:00"),
        ):
            events = deepcopy(self.events)
            change(events)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(events)

    def test_same_wrong_profile_in_both_files(self):
        for change in (
            lambda h: h.update(image="sha256:" + "2" * 64),
            lambda h: h.update(extra="secret"),
            lambda h: h.update(replicas=1),
            lambda h: h.update(users=26),
            lambda h: h.update(memoryLimitBytes=0),
            lambda h: h.update(cpuLimit=False),
            lambda h: h.update(identity="another image"),
            lambda h: h.update(routing="retries allowed"),
            lambda h: h["identityProfile"].update(mode="start-dev"),
            lambda h: h["identityProfile"].update(tlsConnectionsAtStart=0),
            lambda h: h["identityProfile"].update(database="different"),
            lambda h: h["payloads"][0].update(size=1),
            lambda h: h["payloads"].reverse(),
        ):
            events = deepcopy(self.events)
            change(events[0])
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(events, report(events))

    def test_changed_aggregates_or_recovery_cannot_pass(self):
        for change in (
            lambda d: d.update(extra="secret"),
            lambda d: d.update(loginRounds=1),
            lambda d: d.update(waves=4),
            lambda d: d.update(maxScheduleDriftMs=True),
            lambda d: d.update(complete=1),
            lambda d: d.update(serviceErrorRate=False),
            lambda d: d.update(thresholdsMet=False),
            lambda d: d.update(identityTLSConnectionsAtEnd=0),
            lambda d: d["summary"].update(p95Ms=1),
            lambda d: d["byCase"]["one-xml"].update(maxMs=1),
            lambda d: d["auditRecovery"].update(requestsMatched=74),
            lambda d: d["auditRecovery"].update(primaryJournalOffline=1),
            lambda d: d["auditRecovery"].update(wavesUsingAllReplicas=2),
            lambda d: d["auditRecovery"].update(distinctPseudonyms=1),
            lambda d: d["auditRecovery"].update(reviewsByReplica=[0, 75]),
            lambda d: d["auditRecovery"].update(checkpoints=0),
            lambda d: d["auditRecovery"].update(lastActivityAgeSeconds=0),
            lambda d: d["auditRecovery"].update(rebuildSeconds=1),
            lambda d: d["auditRecovery"].update(latestWitnessEpochSeconds=1),
            lambda d: d["auditRecovery"].update(verifiedSeconds=14401),
            lambda d: d["auditRecovery"].update(longestCheckpointIntervalSeconds=901),
            lambda d: d["auditRecovery"].update(longestCheckpointIntervalSeconds=0),
        ):
            raw = deepcopy(self.report)
            change(raw)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(raw=raw)

    def test_matching_threshold_failure_stays_on_hold(self):
        events = deepcopy(self.events)
        for wave in events:
            if wave["type"] == "wave":
                wave["overlapMs"] = 2250
                for row in wave["rows"]:
                    row["ms"] += 2150
        events[-1].update(elapsedMs=63000, utc="2023-11-14T22:14:23.000Z")
        raw = report(events)
        self.assertFalse(raw["thresholdsMet"])
        self.assertEqual(self.verify(events, raw)["result"], "hold")

    def test_valid_sample_must_still_meet_the_error_and_integrity_limits(self):
        for status in (0, 200, 409, 503):
            values = deepcopy(self.events)
            values[3]["rows"][0].update(status=status, verified=False)
            raw = report(values)
            self.assertFalse(raw["thresholdsMet"])
            self.assertEqual(self.verify(values, raw)["result"], "hold")
            raw["thresholdsMet"] = True
            with self.assertRaises(ValueError):
                self.verify(values, raw)

    def test_recovery_limit_is_inclusive(self):
        raw = deepcopy(self.report)
        raw["auditRecovery"].update(
            verifiedSeconds=14400, longestCheckpointIntervalSeconds=900
        )
        self.assertEqual(self.verify(raw=raw)["result"], "consistent")
        raw["auditRecovery"]["verifiedSeconds"] += 0.001
        raw["thresholdsMet"] = False
        self.assertEqual(self.verify(raw=raw)["result"], "hold")

    def test_service_threshold_is_strictly_less_than_half_a_percent(self):
        events = samples("burst")
        for i in range(3):
            events[3]["rows"][i].update(verified=False, status=503)
            raw = json.dumps(report(events)).encode()
            proof = review.verify(lines(events), raw, plan="burst", image=IMAGE)
            self.assertEqual(proof["result"], "consistent" if i < 2 else "hold")

    def test_limit_and_link(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "samples.jsonl"
            f.write_bytes(b"hello")
            link = f.with_name("alias")
            link.symlink_to(f)
            self.assertEqual(review.read_file(f, 5), b"hello")
            with self.assertRaises(ValueError):
                review.read_file(f, 4)
            with self.assertRaises((ValueError, OSError)):
                review.read_file(link, 5)
            if hasattr(os, "mkfifo"):
                fifo = f.with_name("fifo")
                os.mkfifo(fifo)
                with self.assertRaises(ValueError):
                    review.read_file(fifo, 5)
