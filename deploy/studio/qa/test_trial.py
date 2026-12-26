# SPDX-License-Identifier: MPL-2.0
"""A good latency percentile cannot excuse missing traffic or changed bytes."""

import os
import unittest
from unittest.mock import patch

from lab import Lab, _realm, require_local
from trial import HASHES, USERS, WAVE_MS, records, summarize


def run_events():
    records = [
        {"type": "trial", "plan": "preflight"},
        {"type": "sessions", "users": USERS, "renew": False},
        {"type": "start"},
    ]
    for i in range(3):
        records.append(
            {
                "type": "wave",
                "wave": i,
                "elapsedMs": WAVE_MS * i,
                "spreadMs": 5,
                "overlapMs": 400,
                "driftMs": 0,
                "rows": [
                    {
                        "case": list(HASHES)[(i + j) % 4],
                        "status": 200,
                        "verified": True,
                        "ms": 100 + j,
                    }
                    for j in range(USERS)
                ],
            }
        )
    records.insert(4, {"type": "sessions", "users": USERS, "renew": True})
    records.append({"type": "finish"})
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
