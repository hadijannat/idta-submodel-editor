# SPDX-License-Identifier: MPL-2.0
"""A firing alert, its delivery, its recovery and human action are distinct."""

import unittest
from unittest.mock import patch

from notification_drill import ACCESS, OPERATIONS, NotificationLab, receipts
from notification_sink import classify


def sample(name=OPERATIONS, severity="page", queue="operations", state="firing"):
    labels = {"alertname": name, "severity": severity}
    event = {
        "labels": labels.copy(),
        "annotations": {"summary": "Example warning"},
        "status": state,
    }
    return {
        "alerts": [event],
        "status": state,
        "receiver": queue,
        "truncatedAlerts": 0,
        "groupLabels": labels.copy(),
        "commonLabels": labels.copy(),
    }


RETRY = (OPERATIONS, "firing", 503, 1)
WARN = (ACCESS, "firing", 200, 2)
PAGE = (OPERATIONS, "firing", 200, 3)
RESTORED = (OPERATIONS, "resolved", 200, 29)


class NotificationTest(unittest.TestCase):
    def test_only_the_two_approved_queues(self):
        for state in ("firing", "resolved"):
            self.assertEqual(
                classify("/operations", sample(state=state)), (OPERATIONS, state)
            )
            self.assertEqual(
                classify("/access", sample(ACCESS, "warn", "access", state)),
                (ACCESS, state),
            )
        for data in (
            sample(ACCESS, "warn", "access"),
            sample(queue="access"),
            sample(severity="warn"),
            sample(state="unknown"),
            {**sample(), "truncatedAlerts": 1},
            {**sample(), "alerts": []},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                classify("/operations", data)

    def test_unexpected_content_is_not_evidence(self):
        for position in ("commonLabels", "groupLabels", "labels", "annotations"):
            message = sample()
            section = message if position in message else message["alerts"][0]
            section[position]["extra"] = "value"
            with self.subTest(position=position), self.assertRaises(ValueError):
                classify("/operations", message)
        message = sample()
        message["alerts"][0]["status"] = "resolved"
        with self.assertRaises(ValueError):
            classify("/operations", message)

    def test_retry_and_resolution_both_observed(self):
        result = receipts([RETRY, WARN, PAGE, RESTORED])
        self.assertEqual(result["retrySeconds"], 2)
        self.assertEqual(result["resolutionAfterRetrySeconds"], 26)
        self.assertEqual(result["events"][1]["route"], "access")
        self.assertEqual(result["events"][-1]["route"], "operations")
        self.assertIsNone(receipts([RETRY, WARN, PAGE]))
        self.assertIsNone(receipts([RETRY, PAGE, RESTORED]))

    def test_lost_retries_wrong_destination_and_repeats(self):
        for events in (
            [PAGE, RESTORED],
            [RETRY, RESTORED],
            [WARN, WARN],
            [RETRY, PAGE, WARN, RESTORED],
            [RETRY, PAGE, RESTORED, RESTORED],
            [("Unexpected", "firing", 200, 1)],
        ):
            with self.subTest(events=events), self.assertRaises(ValueError):
                receipts(events)

    def test_no_client_cert_must_prevent_even_readiness(self):
        site = NotificationLab()
        with (
            patch("notification_drill.ssl.create_default_context"),
            patch("notification_drill.docker", return_value="true"),
            patch("notification_drill.httpx.Client") as clients,
            patch("notification_drill.httpx.get") as anonymous,
            patch("notification_drill.Path") as path,
        ):
            site.root = path
            site.ca = path
            site.manager = "manager"
            site.trust = object()
            clients.return_value.__enter__.return_value.get.return_value.status_code = (
                200
            )
            anonymous.return_value.status_code = 200
            with self.assertRaisesRegex(RuntimeError, "TLS client certificate"):
                site.check_transport(1234)
