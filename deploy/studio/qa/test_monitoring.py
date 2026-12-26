# SPDX-License-Identifier: MPL-2.0
"""The private scrape rehearsal requires distinct worker targets and exact alerts."""

import unittest
from unittest.mock import patch

import cluster_monitoring as cluster
import monitoring


def sample(value, **metric):
    return {"metric": metric, "value": [1, str(value)]}


class MonitoringTest(unittest.TestCase):
    def test_exact_cluster_platform_is_required(self):
        with (
            patch.object(cluster, "image_id", return_value="lab"),
            patch.object(cluster, "docker") as inspect,
        ):
            for platform in ("linux/amd64", "linux/arm64"):
                inspect.return_value = platform
                reference = cluster.collector_image("web")
                self.assertEqual(reference, cluster.COLLECTORS[platform])
                self.assertRegex(reference, r"^prom/prometheus@sha256:[a-f0-9]{64}$")
                self.assertNotEqual(reference, monitoring.PROMETHEUS)
            self.assertEqual(len(set(cluster.COLLECTORS.values())), 2)
            inspect.return_value = "other"
            with self.assertRaises(ValueError):
                cluster.collector_image("web")

    def test_only_the_collector_mounts_the_private_credential(self):
        manifest = cluster.collector("web", "prom", "192.0.2.1")
        self.assertEqual(manifest["metadata"]["labels"], {"studio-access": "monitor"})
        self.assertFalse(manifest["spec"]["automountServiceAccountToken"])
        checker, monitor = manifest["spec"]["containers"]
        self.assertEqual([v["name"] for v in checker["volumeMounts"]], ["ca"])
        self.assertEqual(
            [v["name"] for v in monitor["volumeMounts"] if v.get("readOnly")],
            ["settings", "credential"],
        )
        self.assertIn("--web.listen-address=127.0.0.1:9090", monitor["args"])
        self.assertTrue(monitor["securityContext"]["readOnlyRootFilesystem"])
        self.assertEqual(monitor["imagePullPolicy"], "Never")
        config = monitoring.lab_config(
            "https://idp.invalid/realms/site", namespace=cluster.PRIMARY
        )
        self.assertIn(cluster.DISCOVERY, config)
        self.assertNotIn("web-fixture", config)

    def test_dns_active_targets_and_application_count_must_agree(self):
        pair = ["192.0.2.1", "192.0.2.2"]
        expected = set(pair)
        targets = [addr + ":8443" for addr in pair]
        sample = {"dns": pair, "active": targets[::-1], "counters": [2]}
        self.assertTrue(cluster.consistent(sample, expected))
        for update in (
            {"dns": [*pair, "192.0.2.9"]},
            {"dns": [pair[0], pair[0]]},
            {"active": targets[:1]},
            {"active": [targets[1], targets[1]]},
            {"active": [targets[0], pair[1] + ":443"]},
            {"counters": [1]},
            {"counters": []},
            {"counters": [2, 2]},
        ):
            self.assertFalse(cluster.consistent({**sample, **update}, expected))

    def test_only_local_addresses_change(self):
        issuer = "https://login.studio.localhost:44115/realms/site"
        text = monitoring.lab_config(issuer)
        self.assertIn(issuer + "/protocol/openid-connect/token", text)
        self.assertNotIn("example.org", text)
        self.assertIn("web-fixture", text)
        self.assertIn("peer-fixture", text)
        self.assertIn("client_id: " + monitoring.COLLECTOR, text)
        self.assertIn("client_secret_file: /run/studio/collector-secret", text)
        self.assertNotIn("client_secret:", text)
        self.assertNotIn("insecure_skip_verify", text)
        self.assertIn("follow_redirects: false", text)
        self.assertEqual(text.count("ca_file:"), 2)
        self.assertIn("metrics_path: /ops/metrics", text)

    def test_up_is_insufficient_without_the_application_counts(self):
        target = sample(1, instance="a")
        for rows, result in (
            ([[sample(2)], [], [target, sample(1, instance="b")]], True),
            ([[sample(2)], [], [target, target]], False),
            ([[sample(2)], [], [target]], False),
            ([[sample(2)], [sample(1, alertname="StudioServiceErrors")]], False),
            ([[sample(1)]], False),
            ([[]], False),
        ):
            with (
                self.subTest(rows=rows),
                patch.object(monitoring, "samples", side_effect=rows),
            ):
                self.assertIs(monitoring.observed(None, 2, set()), result)

    def test_both_expected_alerts_have_to_fire(self):
        for names, result in (
            (["StudioAccessRefusals", "StudioMonitoringDegraded"], True),
            (["StudioAccessRefusals", "StudioMonitoringLost"], False),
            (["StudioMonitoringDegraded"], False),
            ([], False),
        ):
            rows = [
                [sample(1)],
                [sample(1, alertname=name) for name in names],
                [sample(1, instance="a")],
            ]
            expected = {"StudioAccessRefusals", "StudioMonitoringDegraded"}
            with (
                self.subTest(names=names),
                patch.object(monitoring, "samples", side_effect=rows),
            ):
                self.assertIs(monitoring.observed(None, 1, expected), result)
