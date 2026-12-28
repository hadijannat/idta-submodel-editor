# SPDX-License-Identifier: MPL-2.0
"""The cluster exercise must stay isolated and must never mask missing evidence."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cluster
from local_cluster import Cluster, check_endpoint, local_environment
from policy_checks import GATEWAY, OTHER, PRIMARY, connection, peer, verify_policy
from rehearse import check_audit

BUILD = "registry.invalid/industrial/studio@sha256:" + "7" * 64
LAB = "studio-qa-123456abcdef"


def replica(node: str) -> dict:
    return {
        "metadata": {"uid": node},
        "spec": {
            "nodeName": node,
            "automountServiceAccountToken": False,
            "securityContext": {"runAsNonRoot": True},
            "containers": [
                {"image": BUILD, "securityContext": {"readOnlyRootFilesystem": True}},
            ],
        },
        "status": {
            "containerStatuses": [{"imageID": BUILD.split("@")[1]}],
            "conditions": [{"type": "Ready", "status": "True"}],
        },
    }


class ClusterTest(unittest.TestCase):
    def test_isolate_client_and_refuse_existing_configuration(self):
        with tempfile.TemporaryDirectory() as name:
            lab = Mock(id=LAB, root=Path(name))
            config = lab.root / "kubeconfig"
            with patch.dict(
                os.environ,
                {
                    "KUBECONFIG": "other",
                    "KIND_EXPERIMENTAL_PROVIDER": "override",
                    "KUBERNETES_SERVICE_HOST": "remote",
                },
            ):
                env = local_environment(lab, config)
            self.assertEqual(env["KUBECONFIG"], str(config))
            self.assertNotIn("KUBERNETES_SERVICE_HOST", env)
            self.assertEqual(env["KIND_EXPERIMENTAL_PROVIDER"], "docker")
            self.assertEqual(env["KIND_EXPERIMENTAL_DOCKER_NETWORK"], lab.id)
            c = Cluster(lab)
            with self.assertRaises(RuntimeError):
                c.kubectl("get", "nodes")
            config.touch()
            with self.assertRaises(ValueError):
                Cluster(lab)

    def test_only_local_cluster_is_accepted(self):
        name = "kind-" + LAB
        entry = {"name": name, "cluster": {"server": "https://127.0.0.1:65432"}}
        config = {"current-context": name, "clusters": [entry]}
        check_endpoint(config, LAB)
        for key, bad in [
            ("current-context", "other"),
            ("clusters", []),
            ("clusters", [entry, entry]),
        ]:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                check_endpoint({**config, key: bad}, LAB)
        for url in (
            "http://127.0.0.1:1234",
            "https://127.0.0.1",
            "https://example.org:443",
        ):
            entry["cluster"]["server"] = url
            with self.assertRaises(RuntimeError):
                check_endpoint(config, LAB)

    def test_missing_role_or_namespace_never_masquerades_as_a_control(self):
        for ns, name, allow in (
            (GATEWAY, "edge", True),
            (GATEWAY, "unlabelled", False),
            (OTHER, "wrong-namespace", True),
        ):
            pod = peer(ns, name, BUILD, labelled=allow)
            self.assertEqual(pod["metadata"]["namespace"], ns)
            self.assertEqual(bool(pod["metadata"]["labels"]), allow)
            spec = pod["spec"]
            self.assertFalse(spec["automountServiceAccountToken"])
            self.assertEqual(spec["containers"][0]["imagePullPolicy"], "Never")
            self.assertEqual(spec["volumes"][0]["configMap"]["name"], "test-ca")
        c = Mock()
        for result, expected in [
            ("refused", True),
            ("timeout", True),
            ("connected", False),
            ("", False),
            ("DNS failure", False),
        ]:
            c.kubectl.return_value = result
            with self.subTest(result=result), self.assertRaises(RuntimeError):
                connection(c, GATEWAY, "edge", "lab", expected=expected)
        with self.assertRaises(RuntimeError):
            verify_policy(c, ["same", "same"])

    def test_network_checks_require_positive_controls_and_both_dns_answers(self):
        c = Mock()
        c.json.side_effect = lambda *args: {
            "spec": {"clusterIP": "lab"},
            "status": {"podIP": "test-sink"},
        }
        responses = [
            "lab",
            "lab",
            "connected",
            "timeout",
            "timeout",
            "connected",
            "connected",
            "timeout",
            "timeout",
            "connected",
        ]
        c.kubectl.side_effect = responses
        report = verify_policy(c, ["first", "second"])
        self.assertEqual(report["dnsLookups"], 2)
        for n in range(len(responses)):
            changed = responses.copy()
            changed[n] = "unavailable"
            c.kubectl.side_effect = changed
            with self.subTest(n=n), self.assertRaises(RuntimeError):
                verify_policy(c, ["first", "second"])

    def test_scheduling_and_loaded_digest_are_required(self):
        pair = [replica("first"), replica("second")]
        self.assertEqual(cluster.check_replicas(pair, BUILD)["ready"], 2)
        for pair in ([replica("first")], [replica("same"), replica("same")]):
            with self.assertRaises(RuntimeError):
                cluster.check_replicas(pair, BUILD)
        pair = [replica("first"), replica("second")]
        pair[1]["metadata"]["deletionTimestamp"] = "now"
        self.assertFalse(cluster.ready(pair[1]))
        del pair[1]["metadata"]["deletionTimestamp"]
        pair[1]["status"]["containerStatuses"][0]["imageID"] = "changed"
        with self.assertRaisesRegex(RuntimeError, "image mismatch"):
            cluster.check_replicas(pair, BUILD)

    def test_configuration_is_rendered_from_managed_profile(self):
        c = Mock()
        c.identity_address.return_value = "172.21.0.2"
        c.lab.issuer = "https://login.studio.localhost:55252/realms/site"
        objects = cluster.manifest(c, PRIMARY, BUILD)["items"]
        spec = objects[0]["spec"]["template"]["spec"]
        self.assertEqual(spec["hostAliases"][0]["ip"], "172.21.0.2")
        self.assertIn("NetworkPolicy", [item["kind"] for item in objects])
        self.assertEqual(spec["containers"][0]["image"], BUILD)
        self.assertFalse(spec["automountServiceAccountToken"])

    def test_unknown_audit_content_or_no_permission_tests_abort(self):
        lab = Mock(users={"author": "synthetic-password"})
        for text in [
            "",
            "synthetic-password",
            "Bearer ",
            "code=foo",
            '{"event":"studio.request","extra":1}',
        ]:
            with self.subTest(text=text), self.assertRaises(RuntimeError):
                check_audit(lab, text)
