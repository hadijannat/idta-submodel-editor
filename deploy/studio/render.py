# SPDX-License-Identifier: MPL-2.0
"""Render a namespaced Studio workload to stdout. Never read credentials or call a cluster."""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import time
from urllib.parse import urlsplit

APP = "studio-web"
SELECTOR = {"app.kubernetes.io/name": APP}
DNS = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
CLIENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
IMAGE = re.compile(
    r"[a-z0-9][a-z0-9.-]*(?::[0-9]{1,5})?(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)+@sha256:[0-9a-f]{64}"
)


def render(
    *,
    namespace: str,
    image: str,
    issuer: str,
    identity_ips: list[str],
    client_id: str,
    audience: str,
    ingress_namespace: str,
    secret: str,
    tls: str,
    ca: str | None = None,
    reject_tokens_through: int = 0,
    monitor_client_id: str | None = None,
    monitor_subject: str | None = None,
    monitor_namespace: str | None = None,
) -> dict:
    """One same-origin installation. The deployment has no cluster credentials."""
    names = [namespace, ingress_namespace, secret, tls] + (
        [ca] if ca is not None else []
    )
    if not all(DNS.fullmatch(name) for name in names) or secret == tls:
        raise ValueError("Use DNS labels and distinct TLS and application secrets.")
    if not IMAGE.fullmatch(image):
        raise ValueError(
            "Provide a repository and exact sha256 image digest, without a tag."
        )
    if (
        not CLIENT.fullmatch(client_id)
        or not CLIENT.fullmatch(audience)
        or audience == client_id
    ):
        raise ValueError("Choose distinct public client and API identifiers.")
    monitoring = any(
        value is not None
        for value in (monitor_client_id, monitor_subject, monitor_namespace)
    )
    if monitoring and (
        not CLIENT.fullmatch(monitor_client_id or "")
        or monitor_client_id in (client_id, audience)
        or not CLIENT.fullmatch(monitor_subject or "")
        or not DNS.fullmatch(monitor_namespace or "")
    ):
        raise ValueError("Provide the monitor client, subject and collector namespace.")
    try:
        url = urlsplit(issuer)
        port = url.port
    except ValueError:
        raise ValueError("Invalid Studio issuer.") from None
    if (
        url.scheme != "https"
        or not url.hostname
        or port == 0
        or not all(DNS.fullmatch(label) for label in url.hostname.split("."))
        or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", url.netloc)
        or not re.fullmatch(
            r"(?:/[a-zA-Z0-9_-]+)*/realms/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", url.path
        )
        or issuer != f"https://{url.netloc}{url.path}"
    ):
        raise ValueError("Specify the exact HTTPS Keycloak realm URL.")
    destinations = []
    for value in sorted(set(identity_ips)):
        addr = ipaddress.ip_address(value)
        if (
            addr.is_unspecified
            or addr.is_loopback
            or addr.is_multicast
            or addr.is_link_local
        ):
            raise ValueError("Use reachable identity service IP addresses.")
        destinations.append({"ipBlock": {"cidr": f"{addr}/{addr.max_prefixlen}"}})
    if not destinations:
        raise ValueError("Allow at least one identity address.")

    def resource(api, kind, spec):
        return {
            "apiVersion": api,
            "kind": kind,
            "metadata": {"name": APP, "namespace": namespace, "labels": SELECTOR},
            "spec": spec,
        }

    def probe(name, period, failures):
        return {
            "httpGet": {"scheme": "HTTPS", "path": f"/health/{name}", "port": "https"},
            "periodSeconds": period,
            "timeoutSeconds": 8,
            "failureThreshold": failures,
        }

    env = [
        {"name": key, "value": value}
        for key, value in {
            "ENV": "production",
            "OIDC_ENABLED": "true",
            "DEBUG": "false",
            "ALLOW_INSECURE_PROD_AUTH": "false",
            "OIDC_ISSUER_URL": issuer,
            "OIDC_CLIENT_ID": client_id,
            "OIDC_AUDIENCE": audience,
        }.items()
    ]
    if monitoring:
        env.extend(
            [
                {"name": "STUDIO_MONITOR_CLIENT_ID", "value": monitor_client_id},
                {"name": "STUDIO_MONITOR_SUBJECT", "value": monitor_subject},
            ]
        )
    if type(reject_tokens_through) is not int or (
        reject_tokens_through != 0
        and not 1_000_000_000 <= reject_tokens_through <= int(time.time())
    ):
        raise ValueError("Provide a past token checkpoint in Unix seconds.")
    if reject_tokens_through:
        env.append(
            {
                "name": "STUDIO_REJECT_TOKENS_THROUGH",
                "value": str(reject_tokens_through),
            }
        )
    env.append(
        {
            "name": "SECRET_KEY",
            "valueFrom": {"secretKeyRef": {"name": secret, "key": "SECRET_KEY"}},
        }
    )
    mounts = [
        {"name": "tls", "mountPath": "/tls", "readOnly": True},
        {"name": "scratch", "mountPath": "/tmp"},
    ]
    volumes = [
        {"name": "tls", "secret": {"secretName": tls, "defaultMode": 0o440}},
        {"name": "scratch", "emptyDir": {"medium": "Memory", "sizeLimit": "128Mi"}},
    ]
    if ca:
        env.append({"name": "SSL_CERT_FILE", "value": "/trust/ca.pem"})
        mounts.append({"name": "identity-ca", "mountPath": "/trust", "readOnly": True})
        volumes.append(
            {
                "name": "identity-ca",
                "configMap": {
                    "name": ca,
                    "items": [{"key": "ca.pem", "path": "ca.pem"}],
                },
            }
        )

    pod = {
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "terminationGracePeriodSeconds": 40,
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": 10001,
            "runAsGroup": 10001,
            "fsGroup": 10001,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "topologySpreadConstraints": [
            {
                "maxSkew": 1,
                "topologyKey": "kubernetes.io/hostname",
                "whenUnsatisfiable": "ScheduleAnyway",
                "labelSelector": {"matchLabels": SELECTOR},
            }
        ],
        "containers": [
            {
                "name": APP,
                "image": image,
                "imagePullPolicy": "IfNotPresent",
                "ports": [{"name": "https", "containerPort": 8443}],
                "env": env,
                "volumeMounts": mounts,
                "securityContext": {
                    "allowPrivilegeEscalation": False,
                    "readOnlyRootFilesystem": True,
                    "capabilities": {"drop": ["ALL"]},
                },
                "resources": {
                    "requests": {"cpu": "250m", "memory": "256Mi"},
                    "limits": {"cpu": "2", "memory": "1536Mi"},
                },
                "startupProbe": probe("live", 3, 30),
                "readinessProbe": probe("ready", 10, 2),
                "livenessProbe": probe("live", 20, 3),
            }
        ],
        "volumes": volumes,
    }
    deployment = resource(
        "apps/v1",
        "Deployment",
        {
            "replicas": 2,
            "revisionHistoryLimit": 4,
            "strategy": {
                "type": "RollingUpdate",
                "rollingUpdate": {"maxUnavailable": 0, "maxSurge": 1},
            },
            "minReadySeconds": 5,
            "progressDeadlineSeconds": 180,
            "selector": {"matchLabels": SELECTOR},
            "template": {"metadata": {"labels": SELECTOR}, "spec": pod},
        },
    )
    service = resource(
        "v1",
        "Service",
        {
            "selector": SELECTOR,
            "type": "ClusterIP",
            "ports": [{"name": "https", "port": 443, "targetPort": "https"}],
        },
    )
    budget = resource(
        "policy/v1",
        "PodDisruptionBudget",
        {"minAvailable": 1, "selector": {"matchLabels": SELECTOR}},
    )
    policy = resource(
        "networking.k8s.io/v1",
        "NetworkPolicy",
        {
            "podSelector": {"matchLabels": SELECTOR},
            "policyTypes": ["Ingress", "Egress"],
            "ingress": [
                {
                    "from": [
                        {
                            "namespaceSelector": {
                                "matchLabels": {
                                    "kubernetes.io/metadata.name": ingress_namespace
                                }
                            },
                            "podSelector": {
                                "matchLabels": {"studio-access": "gateway"}
                            },
                        }
                    ],
                    "ports": [{"protocol": "TCP", "port": 8443}],
                }
            ],
            "egress": [
                {
                    "to": [
                        {
                            "namespaceSelector": {
                                "matchLabels": {
                                    "kubernetes.io/metadata.name": "kube-system"
                                }
                            },
                            "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
                        }
                    ],
                    "ports": [
                        {"protocol": proto, "port": 53} for proto in ("UDP", "TCP")
                    ],
                },
                {
                    "to": destinations,
                    "ports": [{"protocol": "TCP", "port": port or 443}],
                },
            ],
        },
    )
    items = [deployment, service, budget, policy]
    if monitoring:
        # DNS discovery must return the individual ready pods. Scraping the
        # load-balanced Service would mix counters from different processes.
        discovery = resource(
            "v1",
            "Service",
            {
                "selector": SELECTOR,
                "clusterIP": "None",
                "ports": [{"name": "https", "port": 8443, "targetPort": "https"}],
            },
        )
        discovery["metadata"]["name"] = "studio-monitor"
        items.append(discovery)
        policy["spec"]["ingress"][0]["from"].append(
            {
                "namespaceSelector": {
                    "matchLabels": {"kubernetes.io/metadata.name": monitor_namespace}
                },
                "podSelector": {"matchLabels": {"studio-access": "monitor"}},
            }
        )
    return {
        "apiVersion": "v1",
        "kind": "List",
        "items": items,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "namespace",
        "image",
        "issuer",
        "client-id",
        "audience",
        "ingress-namespace",
        "secret",
        "tls",
    ):
        parser.add_argument("--" + name, required=True)
    parser.add_argument(
        "--identity-ip",
        dest="identity_ips",
        action="append",
        required=True,
        help="Repeat for each allowed key service address.",
    )
    parser.add_argument(
        "--ca", help="Optional trusted identity CA ConfigMap with ca.pem."
    )
    parser.add_argument("--monitor-client-id", help="Separate collector client ID.")
    parser.add_argument("--monitor-subject", help="Pinned Keycloak service account ID.")
    parser.add_argument("--monitor-namespace", help="Restricted collector namespace.")
    parser.add_argument(
        "--reject-tokens-through",
        type=int,
        default=0,
        help="After recovery, reject access tokens issued at or before this Unix second.",
    )
    try:
        manifest = render(**vars(parser.parse_args()))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
