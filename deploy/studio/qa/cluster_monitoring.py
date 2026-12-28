# SPDX-License-Identifier: MPL-2.0
"""Check headless DNS, collector isolation and replacement on a disposable cluster."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from cluster import check_replicas, install, namespace, pods, ready
from lab import KEYCLOAK, LOGIN, docker
from local_cluster import NODE, Cluster
from monitoring import (
    COLLECTOR,
    CONFIG,
    POSTGRES,
    PROMETHEUS,
    MonitoringLab,
    lab_config,
)
from policy_checks import OTHER, PRIMARY, connection, peer
from rehearse import image_id

OBS = "lab-observability"
TARGET = "studio-web." + PRIMARY + ".svc.cluster.local"
DISCOVERY = "studio-monitor." + PRIMARY + ".svc.cluster.local"
LABEL = {"studio-access": "monitor"}
# Child manifests from PROMETHEUS. kind imports a local archive and cannot
# resolve the other platforms in a partially pulled multi-architecture index.
COLLECTORS = {
    "linux/amd64": "prom/prometheus@sha256:488a1fc66cd803b15e2dd4b05d501aa36bb29a6cc933be7ade483576968dc4b8",
    "linux/arm64": "prom/prometheus@sha256:61fa7448e788100a03f24106d87954075b08b267c22b841e7c55b0fdf1001096",
}


def collector_image(image: str) -> str:
    platform = docker(
        "image", "inspect", "-f", "{{.Os}}/{{.Architecture}}", image_id(image)
    )
    if platform not in COLLECTORS:
        raise ValueError("This cluster rehearsal needs Linux on AMD64 or ARM64.")
    return COLLECTORS[platform]


# The check container has no collector credential or cluster access. Only
# the collector in the same pod can read its own mounted client secret.
OBSERVE = """
import httpx, json, socket, sys
def query(expr):
    r = client.get('/api/v1/query', params={'query': expr})
    r.raise_for_status()
    return r.json()['data']['result']
with httpx.Client(base_url='http://127.0.0.1:9090', timeout=3, trust_env=False) as client:
    try:
        ready = client.get('/-/ready')
    except httpx.TransportError:
        ready = None
    if ready is None or ready.status_code == 503:
        print('null')
        sys.exit(0)
    ready.raise_for_status()
    rows = query('up{job="studio-web"} == 1')
    active = [r['metric']['instance'] for r in rows]
    counters = query('studio:observed_replicas')
    dns = socket.gethostbyname_ex(sys.argv[1])[2]
    print(json.dumps({'active':active, 'dns':dns,
        'counters':[float(row['value'][1]) for row in counters]}))
"""


def collector(image: str, monitor: str, identity: str) -> dict:
    pod = peer(OBS, "observer", image)
    pod["metadata"]["labels"] = LABEL
    spec = pod["spec"]
    spec["securityContext"]["fsGroup"] = 10001
    spec["hostAliases"] = [{"ip": identity, "hostnames": [LOGIN]}]
    spec["volumes"].extend(
        [
            {"name": "settings", "configMap": {"name": "studio-monitor"}},
            {
                "name": "credential",
                "secret": {"secretName": "collector", "defaultMode": 0o440},
            },
            {"name": "samples", "emptyDir": {"medium": "Memory", "sizeLimit": "128Mi"}},
        ]
    )
    spec["containers"].append(
        {
            "name": "prometheus",
            "image": monitor,
            "imagePullPolicy": "Never",
            "args": [
                "--config.file=/etc/studio/prometheus.yml",
                "--storage.tsdb.path=/prometheus",
                "--storage.tsdb.retention.time=15m",
                "--web.listen-address=127.0.0.1:9090",
            ],
            "volumeMounts": [
                {"name": "settings", "mountPath": "/etc/studio", "readOnly": True},
                {"name": "credential", "mountPath": "/run/studio", "readOnly": True},
                {"name": "samples", "mountPath": "/prometheus"},
            ],
            "securityContext": {
                "allowPrivilegeEscalation": False,
                "readOnlyRootFilesystem": True,
                "capabilities": {"drop": ["ALL"]},
            },
            "resources": {
                "requests": {"cpu": "50m", "memory": "64Mi"},
                "limits": {"cpu": "1", "memory": "512Mi"},
            },
        }
    )
    return pod


def deploy(c, site, image, monitor):
    for ns in (OBS, OTHER):
        namespace(c, ns)
        c.kubectl(
            "-n", ns, "create", "configmap", "test-ca", f"--from-file=ca.pem={site.ca}"
        )
    settings = site.root / "prometheus.yml"
    settings.write_text(lab_config(site.issuer, namespace=PRIMARY))
    # The verified local cluster accepts this manifest over stdin.
    c.kubectl(
        "create",
        "-f",
        "-",
        data={
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"namespace": OBS, "name": "collector"},
            "stringData": {"collector-secret": site.secret},
        },
    )
    c.kubectl(
        "-n",
        OBS,
        "create",
        "configmap",
        "studio-monitor",
        f"--from-file={settings}",
        f"--from-file={CONFIG / 'rules.yml'}",
        f"--from-file=issuer-ca.pem={site.ca}",
        f"--from-file=web-ca.pem={site.ca}",
    )
    other = peer(OTHER, "wrong-namespace", image)
    other["metadata"]["labels"] = LABEL
    for pod in (
        collector(image, monitor, c.identity_address()),
        peer(OBS, "missing-label", image),
        other,
    ):
        c.kubectl("create", "-f", "-", data=pod)
    for ns in (OBS, OTHER):
        c.kubectl(
            "-n", ns, "wait", "pods", "--all", "--for=condition=Ready", "--timeout=80s"
        )


def consistent(sample: dict, expected: set[str]) -> bool:
    return (
        len(expected) == 2
        and sorted(sample["dns"]) == sorted(expected)
        and sorted(sample["active"])
        == sorted(f"{address}:8443" for address in expected)
        and sample["counters"] == [2]
    )


def wait_for_pair(c, image, monitor, *, previous=None):
    until = time.monotonic() + 120
    while time.monotonic() < until:
        running = [p for p in pods(c, PRIMARY) if ready(p)]
        if len(running) == 2:
            check_replicas(running, image)
            observer = c.json("-n", OBS, "get", "pod", "observer")
            statuses = observer["status"]["containerStatuses"]
            if len(statuses) != 2 or any(
                not status["ready"]
                or status["restartCount"] != 0
                or status["imageID"].rsplit("@", 1)[-1]
                != (monitor if status["name"] == "prometheus" else image).rsplit(
                    "@", 1
                )[-1]
                for status in statuses
            ):
                raise ValueError("Unexpected collector image, restart or readiness.")
            sample = json.loads(
                c.kubectl(
                    "-n",
                    OBS,
                    "exec",
                    "observer",
                    "-c",
                    "observer",
                    "--",
                    "python",
                    "-I",
                    "-c",
                    OBSERVE,
                    DISCOVERY,
                )
            )
            addresses = {p["status"]["podIP"] for p in running}
            if sample is not None and consistent(sample, addresses):
                if previous and len(addresses.intersection(previous)) != 1:
                    raise RuntimeError(
                        "The replacement did not change exactly one target."
                    )
                return running, addresses
        time.sleep(3)
    raise RuntimeError(
        "DNS, active scrapes and both ready worker addresses must match."
    )


def exercise(image: str):
    app_id = image_id(image)
    monitor_id = image_id(collector_image(app_id))
    with MonitoringLab() as site:
        c = Cluster(site)
        with c.open():
            print("Created private cluster", flush=True)
            version = c.json("version")["serverVersion"]["gitVersion"]
            app, prom = c.install_image(app_id), c.install_image(monitor_id)
            before = install(c, PRIMARY, app, monitor=(COLLECTOR, site.subject, OBS))
            deploy(c, site, app, prom)
            running, original = wait_for_pair(c, app, prom)
            print(
                "Two ready workers, two DNS addresses, two authenticated scrapes",
                flush=True,
            )
            policy = {
                "monitor": connection(c, OBS, "observer", TARGET, expected=True),
                "missingLabel": connection(
                    c, OBS, "missing-label", TARGET, expected=False
                ),
                "wrongNamespace": connection(
                    c, OTHER, "wrong-namespace", TARGET, expected=False
                ),
                "monitorAgain": connection(c, OBS, "observer", TARGET, expected=True),
            }
            started = time.monotonic()
            c.kubectl(
                "-n",
                PRIMARY,
                "delete",
                "pod",
                running[0]["metadata"]["name"],
                "--timeout=90s",
            )
            after, _ = wait_for_pair(c, app, prom, previous=original)
            elapsed = round(time.monotonic() - started, 2)
            result = {
                "version": version,
                "before": before,
                "after": check_replicas(after, app),
                "policy": policy,
                "replacementSeenSeconds": elapsed,
                "dnsAndAuthenticatedTargets": [2, 2],
                "addressesReplaced": 1,
                "image": app_id,
                "collectorImage": monitor_id,
                "collectorIndex": PROMETHEUS,
                "identityImage": KEYCLOAK,
                "databaseImage": POSTGRES,
                "nodeImage": NODE,
                "scope": "Disposable kind cluster, synthetic IdP, loopback collector UI. No external paging.",
            }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Provide a new report path.")
    report = exercise(args.image)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
