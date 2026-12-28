# SPDX-License-Identifier: MPL-2.0
"""Standard-library tests for the deployment contract. No cluster required."""

from __future__ import annotations

import json
import unittest

from render import render

PARAMS = {
    "namespace": "supplier-web",
    "image": "registry.example.org/studio/web@sha256:" + "ab" * 32,
    "issuer": "https://login.example.org:8443/realms/factory",
    "identity_ips": ["192.0.2.25", "2001:db8::4"],
    "client_id": "studio-web",
    "audience": "studio-api",
    "ingress_namespace": "edge",
    "secret": "studio-auth",
    "tls": "studio-tls",
}


class DeploymentTest(unittest.TestCase):
    def test_only_the_selected_monitor_can_discover_and_reach_replicas(self):
        opts = {
            "monitor_client_id": "studio-prometheus",
            "monitor_subject": "source-id",
            "monitor_namespace": "observability",
        }
        base = render(**PARAMS)["items"]
        active = render(**PARAMS, **opts)["items"]
        self.assertEqual(len(base), 4)
        self.assertNotIn("STUDIO_MONITOR", json.dumps(base))
        self.assertEqual(len(active), 5)
        self.assertEqual(active[1:3], base[1:3])
        service = active[-1]
        self.assertEqual(service["metadata"]["name"], "studio-monitor")
        self.assertEqual(service["spec"]["clusterIP"], "None")
        self.assertEqual(service["spec"]["selector"], base[1]["spec"]["selector"])
        self.assertEqual(service["spec"]["ports"][0]["port"], 8443)
        sources = active[3]["spec"]["ingress"][0]["from"]
        self.assertEqual(sources[:-1], base[3]["spec"]["ingress"][0]["from"])
        self.assertEqual(
            sources[-1],
            {
                "namespaceSelector": {
                    "matchLabels": {"kubernetes.io/metadata.name": "observability"}
                },
                "podSelector": {"matchLabels": {"studio-access": "monitor"}},
            },
        )
        env = active[0]["spec"]["template"]["spec"]["containers"][0]["env"]
        self.assertIn(
            {"name": "STUDIO_MONITOR_CLIENT_ID", "value": "studio-prometheus"}, env
        )
        self.assertIn({"name": "STUDIO_MONITOR_SUBJECT", "value": "source-id"}, env)
        for update in (
            {"monitor_client_id": "studio-web"},
            {"monitor_client_id": "studio-api"},
            {"monitor_namespace": "bad value"},
            {"monitor_subject": "white space"},
            *({key: None} for key in opts),
            *({key: ""} for key in opts),
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                render(**PARAMS, **{**opts, **update})

    def test_incident_checkpoint_is_carried_by_all_replicas(self):
        key = "STUDIO_REJECT_TOKENS_THROUGH"
        self.assertNotIn(key, json.dumps(render(**PARAMS)))
        result = render(**PARAMS, reject_tokens_through=1700000000)
        pod = result["items"][0]["spec"]["template"]["spec"]
        env = pod["containers"][0]["env"]
        self.assertIn({"name": key, "value": "1700000000"}, env)
        for invalid in (-1, 1, True, 9000000000, 1700000000000, "0"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                render(**PARAMS, reject_tokens_through=invalid)

    def test_digest_only_and_safe_inputs(self):
        for key, bad in (
            ("image", "studio:latest"),
            ("image", "r.t/x:1@sha256:" + "a" * 64),
            ("image", PARAMS["image"] + "\n"),
            ("secret", PARAMS["tls"]),
            ("identity_ips", []),
            ("identity_ips", ["0.0.0.0/0"]),
            ("identity_ips", ["::1"]),
            ("identity_ips", ["169.254.1.1"]),
            ("identity_ips", ["224.0.0.1"]),
            ("issuer", "http://idp.example.org/realms/site"),
            ("issuer", "https://idp.example.org:70000/realms/site"),
            ("issuer", "https://idp.example.org:0/realms/site"),
            ("issuer", "https://user@idp.example.org/realms/site"),
            ("issuer", "https://idp.example.org/realms/site?from=a"),
            ("issuer", "https://idp.example.org/realms/site#fragment"),
            ("issuer", "https://idp.example.org/../realms/site"),
            ("client_id", PARAMS["audience"]),
            ("audience", ""),
            ("namespace", "prod/second"),
            ("ingress_namespace", ""),
            ("ca", "CA.secret"),
        ):
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                render(**{**PARAMS, key: bad})

    def test_scoped_resources_and_restricted_pods(self):
        result = render(**PARAMS, ca="identity-ca")
        self.assertEqual(result["kind"], "List")
        self.assertEqual(
            [x["kind"] for x in result["items"]],
            ["Deployment", "Service", "PodDisruptionBudget", "NetworkPolicy"],
        )
        self.assertTrue(
            all(
                x["metadata"]["namespace"] == PARAMS["namespace"]
                for x in result["items"]
            )
        )
        deployment, service, budget, policy = [x["spec"] for x in result["items"]]
        pod = deployment["template"]["spec"]
        selector = deployment["template"]["metadata"]["labels"]
        self.assertEqual(deployment["selector"]["matchLabels"], selector)
        self.assertEqual(service["selector"], selector)
        self.assertEqual(policy["podSelector"]["matchLabels"], selector)
        self.assertEqual(budget["selector"]["matchLabels"], selector)
        self.assertEqual(deployment["replicas"], 2)
        self.assertEqual(deployment["strategy"]["rollingUpdate"]["maxUnavailable"], 0)
        self.assertEqual(budget["minAvailable"], 1)
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertTrue(pod["securityContext"]["runAsNonRoot"])
        self.assertGreater(pod["securityContext"]["runAsUser"], 0)
        self.assertEqual(
            pod["securityContext"]["seccompProfile"]["type"], "RuntimeDefault"
        )
        self.assertEqual(len(pod["containers"]), 1)
        app = pod["containers"][0]
        self.assertEqual(app["image"], PARAMS["image"])
        self.assertEqual(
            app["securityContext"],
            {
                "allowPrivilegeEscalation": False,
                "readOnlyRootFilesystem": True,
                "capabilities": {"drop": ["ALL"]},
            },
        )
        self.assertEqual(service["type"], "ClusterIP")
        self.assertEqual(service["ports"][0]["targetPort"], app["ports"][0]["name"])
        for check in ("readinessProbe", "startupProbe", "livenessProbe"):
            self.assertEqual(app[check]["httpGet"]["scheme"], "HTTPS")
        env = {x["name"]: x for x in app["env"]}
        self.assertEqual(env["OIDC_ENABLED"]["value"], "true")
        self.assertEqual(env["ALLOW_INSECURE_PROD_AUTH"]["value"], "false")
        self.assertEqual(
            env["SECRET_KEY"]["valueFrom"]["secretKeyRef"],
            {"name": "studio-auth", "key": "SECRET_KEY"},
        )
        self.assertNotIn("value", env["SECRET_KEY"])
        self.assertIn("SSL_CERT_FILE", env)
        self.assertNotIn("SSL_CERT_FILE", json.dumps(render(**PARAMS)))
        self.assertTrue(all("hostPath" not in v for v in pod["volumes"]))

    def test_network_scope(self):
        policy = render(**PARAMS)["items"][-1]["spec"]
        self.assertEqual(policy["policyTypes"], ["Ingress", "Egress"])
        self.assertEqual(len(policy["ingress"]), 1)
        gateway = policy["ingress"][0]
        self.assertEqual(gateway["ports"], [{"protocol": "TCP", "port": 8443}])
        self.assertEqual(
            gateway["from"],
            [
                {
                    "namespaceSelector": {
                        "matchLabels": {"kubernetes.io/metadata.name": "edge"}
                    },
                    "podSelector": {"matchLabels": {"studio-access": "gateway"}},
                }
            ],
        )
        dns, identity = policy["egress"]
        self.assertEqual({entry["port"] for entry in dns["ports"]}, {53})
        self.assertEqual(identity["ports"], [{"protocol": "TCP", "port": 8443}])
        self.assertEqual(
            {r["ipBlock"]["cidr"] for r in identity["to"]},
            {"192.0.2.25/32", "2001:db8::4/128"},
        )
