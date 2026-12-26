# SPDX-License-Identifier: MPL-2.0
"""Check both sides of the outage claim without sleeping during unit tests."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import identity_outage as outage


class OutageTest(unittest.TestCase):
    def setUp(self):
        self.samples = [
            {"elapsedSeconds": 290, "live": 200, "ready": 200},
            {"elapsedSeconds": 295, "live": 200, "ready": 503},
        ]

    def test_expiry_bounds(self):
        outage.check_cache(self.samples, started=2, first_ready=4, expired=303)
        for started, ready, expiry in [(2, 4, 296), (2, 4, 321), (4, 2, 305)]:
            with self.assertRaises(RuntimeError):
                outage.check_cache(self.samples, started, ready, expiry)

    def test_must_observe_live_server_and_both_ready_states(self):
        first, last = self.samples
        for trace in (
            [],
            [last],
            [dict(first, live=503), last],
            [first, dict(last, ready=200)],
            [dict(first, ready=503), last],
            [dict(first, elapsedSeconds=260), last],
        ):
            with self.assertRaises(RuntimeError):
                outage.check_cache(trace, 2, 4, 303)

    def test_late_success_does_not_pass_monitor(self):
        client = Mock()
        client.get.return_value = SimpleNamespace(status_code=200)
        with (
            patch("identity_outage.time.monotonic", side_effect=[100, 145]),
            self.assertRaises(TimeoutError),
        ):
            outage.monitor(client, ready_by=25, want=200)

    def test_both_failures_and_same_tab_retry_required(self):
        records = [
            {"route": "/api/studio/review", "status": status}
            for status in [200, 200, 503, 503, 200]
        ]
        other = {"route": "/api/studio/session", "status": 403}
        self.assertEqual(
            outage.check_reviews([other, *records]), [200, 200, 503, 503, 200]
        )
        for bad in (
            records[1:],
            records[:-1],
            records[:2] + records[3:],
            [*records[:2], dict(records[2], status=200), *records[3:]],
        ):
            with self.assertRaises(RuntimeError):
                outage.check_reviews(bad)
