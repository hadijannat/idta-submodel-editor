# SPDX-License-Identifier: MPL-2.0
"""A good latency percentile cannot excuse missing traffic or changed bytes."""

import os
import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from lab import Lab, _realm, require_local
from trial import HASHES, PLANS, USERS, WAVE_MS, records, summarize


def run_events(plan="preflight"):
    users, waves = PLANS[plan]
    base = 1700000000000
    end = (waves - 1) * WAVE_MS + 1000

    def stamp(elapsed):
        return datetime.fromtimestamp((base + elapsed) / 1000, UTC).isoformat()

    records = [
        {
            "type": "trial",
            "plan": plan,
            "users": users,
            "waveIntervalMs": WAVE_MS,
            "replicas": 1 if plan == "preflight" else 2,
            "identityProfile": {"mode": "start"},
        },
        {"type": "sessions", "users": users, "renew": False},
        {"type": "start", "utc": stamp(0)},
    ]
    for i in range(waves):
        records.append(
            {
                "type": "wave",
                "wave": i,
                "elapsedMs": WAVE_MS * i,
                "spreadMs": 0,
                "overlapMs": 100,
                "driftMs": 0,
                "rows": [
                    {
                        "case": list(HASHES)[(i + j) % 4],
                        "status": 200,
                        "verified": True,
                        "at": base + WAVE_MS * i,
                        "ms": 100 + j,
                    }
                    for j in range(users)
                ],
            }
        )
    records.insert(4, {"type": "sessions", "users": users, "renew": True})
    records.append({"type": "finish", "elapsedMs": end, "utc": stamp(end)})
    return records


class QualificationTest(unittest.TestCase):
    def test_one_minute_summary_is_distinct_from_the_eight_hour_trial(self):
        events = run_events()
        result = summarize(events)
        self.assertTrue(result["thresholdsMet"])
        self.assertEqual(result["summary"]["p95Ms"], 123)
        self.assertEqual(result["summary"]["verified"], 75)
        self.assertEqual(result["overlappingWaves"], 3)
        events[0]["plan"] = "eight-hours"
        self.assertFalse(summarize(events)["thresholdsMet"])

    def test_two_replica_limits_and_account_counts(self):
        for plan, count in [
            ("burst", 550),
            ("eight-hours", 24025),
            ("twenty-four-hours", 72025),
        ]:
            events = run_events(plan)
            result = summarize(events)
            self.assertTrue(result["thresholdsMet"], plan)
            self.assertEqual(result["summary"]["verified"], count)
            if plan != "eight-hours":
                events[0]["replicas"] = 1
                self.assertFalse(summarize(events)["thresholdsMet"])
        for change in (
            {"plan": "eight-hours"},
            {"users": 25},
            {"identityProfile": {"mode": "start-dev"}},
            {"waveIntervalMs": 1},
        ):
            events = run_events("burst")
            events[0].update(change)
            self.assertFalse(summarize(events)["thresholdsMet"])

    def test_recalculate_clock_and_overlap_instead_of_trusting_declared_totals(self):
        for mutation in (
            lambda es: es[-1].update(utc=es[2]["utc"]),
            lambda es: es[-1].update(elapsedMs=120000),
            lambda es: es[3]["rows"][1].update(at=10),
            lambda es: es[3].update(spreadMs=1),
            lambda es: es[3].update(overlapMs=101),
            lambda es: es[3]["rows"][0].update(verified=1),
            lambda es: es[3]["rows"][0].update(status=200.0),
            lambda es: es.insert(5, {"type": "interrupted"}),
            lambda es: es.insert(5, es[4]),
            lambda es: es.insert(5, es[2]),
            lambda es: es.insert(5, es[-1]),
        ):
            events = run_events()
            mutation(events)
            self.assertFalse(summarize(events)["thresholdsMet"])

    def test_stream_accounts_for_coalesced_events_and_rejects_bad_diagnostics(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as stream, os.fdopen(writer, "wb") as source:
            source.write(b'{"type":"start"}\n{"type":"finish"}\n')
            source.flush()
            events = records(stream, timeout=1)
            self.assertEqual(next(events)["type"], "start")
            self.assertEqual(next(events)["type"], "finish")
            source.write(
                b'{"type":"interrupted","stage":"unsafe","reason":"diagnostic","wave":0}\n'
            )
            source.flush()
            with self.assertRaisesRegex(ValueError, "Unexpected trial diagnostic"):
                next(events)

    def test_truncated_record_is_never_complete(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as stream:
            with os.fdopen(writer, "wb") as source:
                source.write(b'{"type":"finish"}')
            with self.assertRaisesRegex(RuntimeError, "incomplete"):
                list(records(stream, timeout=1))

    def test_bad_samples_and_incomplete_runs_never_pass(self):
        for mutation in (
            lambda es: es.pop(),
            lambda es: es.pop(4),
            lambda es: es[1].update(users=USERS - 1),
            lambda es: es[4].update(renew=False),
            lambda es: es[3].update(elapsedMs=6000),
            lambda es: es[3]["rows"][1].update(ms=-1),
            lambda es: es.pop(3),
            lambda es: es[3]["rows"].pop(),
            lambda es: es[3].update(driftMs=6000),
            lambda es: es[3].update(overlapMs=0),
            lambda es: es[3]["rows"][1].update(verified=False),
            lambda es: es[3]["rows"][1].update(status=503, verified=False),
            lambda es: es[3]["rows"][1].update(status=0, verified=False),
            lambda es: es[3]["rows"][1].update(status=403, verified=False),
            lambda es: es[3]["rows"][1].update(case="different"),
            lambda es: [row.update(ms=2001) for row in es[3]["rows"][:4]],
        ):
            events = run_events()
            mutation(events)
            self.assertFalse(summarize(events)["thresholdsMet"])

    def test_rehearsal_is_local_and_accounts_cannot_use_password_grants(self):
        with (
            patch.dict("os.environ", {"DOCKER_HOST": "tcp://example.org:2376"}),
            self.assertRaises(RuntimeError),
        ):
            require_local()
        with (
            patch.dict("os.environ", {}, clear=True),
            patch("lab.docker", return_value="ssh://example.org"),
            self.assertRaises(RuntimeError),
        ):
            require_local()
        lab = Lab(workers=USERS)
        realm = _realm(lab.origin, lab.users)
        self.assertEqual(
            len([u for u in realm["users"] if u["username"].startswith("trial-")]),
            USERS,
        )
        web = realm["clients"][1]
        self.assertTrue(web["publicClient"] and web["standardFlowEnabled"])
        self.assertFalse(web["implicitFlowEnabled"] or web["directAccessGrantsEnabled"])
        self.assertEqual(web["attributes"]["pkce.code.challenge.method"], "S256")
        self.assertEqual(
            web["redirectUris"], [lab.origin + "/studio-assets/signed-in.html"]
        )
