# SPDX-License-Identifier: MPL-2.0
"""Exercise the managed profile on a disposable two-worker kind cluster."""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from lab import AUDIENCE, CLIENT, KEYCLOAK, LOGIN, Lab
from local_cluster import NODE, Cluster
from policy_checks import (
    GATEWAY,
    OTHER,
    PRIMARY,
    SECONDARY,
    connection,
    install_peers,
    verify_policy,
)
from rehearse import AXE, browser, check_audit, image_id

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from render import APP, SELECTOR, render

MATCH = ",".join(k + "=" + v for k, v in SELECTOR.items())


def namespace(c: Cluster, name: str) -> None:
    c.kubectl("create", "namespace", name)
    c.kubectl(
        "label",
        "namespace",
        name,
        "pod-security.kubernetes.io/enforce=restricted",
        "pod-security.kubernetes.io/enforce-version=latest",
    )


def manifest(
    c: Cluster,
    namespace: str,
    image: str,
    *,
    secret="studio-auth",
    monitor: tuple[str, str, str] | None = None,
) -> dict:
    address = c.identity_address()
    monitor_client, monitor_subject, monitor_namespace = monitor or (None, None, None)
    result = render(
        namespace=namespace,
        image=image,
        issuer=c.lab.issuer,
        client_id=CLIENT,
        audience=AUDIENCE,
        identity_ips=[address],
        ingress_namespace=GATEWAY,
        secret=secret,
        tls="studio-tls",
        ca="studio-ca",
        monitor_client_id=monitor_client,
        monitor_subject=monitor_subject,
        monitor_namespace=monitor_namespace,
    )
    # A test-only hosts entry gives the in-cluster resolver the synthetic IdP's address.
    result["items"][0]["spec"]["template"]["spec"]["hostAliases"] = [
        {"ip": address, "hostnames": [LOGIN]}
    ]
    return result


def pods(c: Cluster, ns: str) -> list:
    return c.json("-n", ns, "get", "pods", "-l", MATCH)["items"]


def ready(pod: dict) -> bool:
    return not pod["metadata"].get("deletionTimestamp") and any(
        item["type"] == "Ready" and item["status"] == "True"
        for item in pod.get("status", {}).get("conditions", [])
    )


def check_replicas(items: list, image: str) -> dict:
    healthy = [p for p in items if ready(p)]
    nodes = {p["spec"]["nodeName"] for p in healthy}
    if len(healthy) != 2 or len(nodes) != 2:
        raise RuntimeError("Two ready replicas on distinct nodes are required.")
    for p in healthy:
        spec = p["spec"]
        container = spec["containers"][0]
        if (
            spec["automountServiceAccountToken"]
            or not spec["securityContext"]["runAsNonRoot"]
            or container["image"] != image
            or p["status"]["containerStatuses"][0]["imageID"].rsplit("@", 1)[-1]
            != image.rsplit("@", 1)[-1]
            or not container["securityContext"]["readOnlyRootFilesystem"]
        ):
            raise RuntimeError("Pod isolation or deployment image mismatch.")
    return {
        "ready": len(healthy),
        "distinctNodes": len(nodes),
        "runtimeImages": sorted(
            {
                item["imageID"].rsplit("@", 1)[-1]
                for p in healthy
                for item in p["status"]["containerStatuses"]
            }
        ),
    }


def wait_rollout(c: Cluster, ns: str, image: str) -> dict:
    c.kubectl("-n", ns, "rollout", "status", "deployment/" + APP, "--timeout=135s")
    return check_replicas(pods(c, ns), image)


def install(
    c: Cluster, ns: str, image: str, *, monitor: tuple[str, str, str] | None = None
) -> dict:
    lab = c.lab
    namespace(c, ns)
    c.kubectl(
        "-n",
        ns,
        "create",
        "secret",
        "tls",
        "studio-tls",
        f"--cert={lab.root}/web/tls.crt",
        f"--key={lab.root}/web/tls.key",
    )
    c.kubectl(
        "-n",
        ns,
        "create",
        "secret",
        "generic",
        "studio-auth",
        f"--from-env-file={lab.env}",
    )
    c.kubectl(
        "-n", ns, "create", "configmap", "studio-ca", f"--from-file=ca.pem={lab.ca}"
    )
    spec = manifest(c, ns, image, monitor=monitor)
    c.kubectl("-n", ns, "apply", "--dry-run=server", "-f", "-", data=spec)
    # Start with ingress and egress restricted, before any application pods exist.
    spec["items"].reverse()
    c.kubectl("-n", ns, "apply", "-f", "-", data=spec)
    return wait_rollout(c, ns, image)


def audit(c: Cluster, ns: str) -> dict:
    return check_audit(c.lab, c.kubectl("-n", ns, "logs", "-l", MATCH, "--tail=-1"))


def service_check(c: Cluster) -> None:
    connection(c, GATEWAY, "edge", f"{APP}.{PRIMARY}.svc", expected=True)


def under_observation(c: Cluster, action) -> dict:
    """Continuously sample fresh TLS connections while changing the local pods."""
    results = []
    first = threading.Event()
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            start = time.monotonic()
            service_check(c)
            results.append((start, time.monotonic()))
            first.set()
            stop.wait(0.20)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(sample)
        try:
            if not first.wait(10):
                raise RuntimeError("The gateway readiness control failed.")
            begin = time.monotonic()
            record = action()
            end = time.monotonic()
        finally:
            stop.set()
            future.result()
    service_check(c)
    if len(results) < 3 or results[-1][0] <= begin:
        raise RuntimeError("No readiness samples during the operation.")
    return {
        **record,
        "durationSeconds": round(end - begin, 2),
        "gatewayHttpsChecks": len(results) + 1,
        "failedChecks": 0,
        "longestCheckSeconds": round(max(b - a for a, b in results), 3),
        "largestSampleGapSeconds": round(
            max(b[0] - a[0] for a, b in pairwise(results)), 3
        ),
    }


def replace_replica(c: Cluster, image: str) -> dict:
    original = [p for p in pods(c, PRIMARY) if ready(p)]
    check_replicas(original, image)
    previous = {p["metadata"]["uid"] for p in original}

    def replace():
        c.kubectl(
            "-n",
            PRIMARY,
            "delete",
            "pod",
            original[0]["metadata"]["name"],
            "--wait=false",
        )
        deadline = time.monotonic() + 80
        while time.monotonic() < deadline:
            healthy = [p for p in pods(c, PRIMARY) if ready(p)]
            current = {p["metadata"]["uid"] for p in healthy}
            if len(current) == 2 and len(previous & current) == 1:
                return {"changed": 1, **check_replicas(healthy, image)}
            time.sleep(0.4)
        raise TimeoutError("A replacement replica did not become ready.")

    return under_observation(c, replace)


def failed_upgrade(c: Cluster, image: str) -> dict:
    """An invalid identity configuration must leave both old replicas available."""
    original = [p for p in pods(c, PRIMARY) if ready(p)]
    check_replicas(original, image)
    before = {p["metadata"]["uid"] for p in original}

    def reject():
        c.kubectl(
            "-n",
            PRIMARY,
            "set",
            "env",
            "deployment/" + APP,
            "OIDC_CLIENT_ID=" + AUDIENCE,
        )
        deadline = time.monotonic() + 65
        observed = False
        while time.monotonic() < deadline:
            cohort = pods(c, PRIMARY)
            if {p["metadata"]["uid"] for p in cohort if ready(p)} != before:
                raise RuntimeError("The invalid client replaced a healthy replica.")
            for p in cohort:
                if p["metadata"]["uid"] in before or p["metadata"].get(
                    "deletionTimestamp"
                ):
                    continue
                for container in p.get("status", {}).get("containerStatuses", []):
                    if (
                        container.get("lastState", {})
                        .get("terminated", {})
                        .get("exitCode", 0)
                        != 0
                    ):
                        observed = True
            if observed:
                break
            time.sleep(0.5)
        if not observed:
            raise TimeoutError(
                "The invalid identity configuration did not fail as expected."
            )
        c.kubectl("-n", PRIMARY, "rollout", "undo", "deployment/" + APP)
        restored = wait_rollout(c, PRIMARY, image)
        if {p["metadata"]["uid"] for p in pods(c, PRIMARY) if ready(p)} != before:
            raise RuntimeError("Rollback failed to retain the healthy cohort.")
        return {
            "badConfigurationRejected": True,
            "originalReplicasRetained": 2,
            **restored,
        }

    return under_observation(c, reject)


def role_check(c: Cluster, ns: str, archive: dict, expected: str) -> dict:
    with c.forward(ns):
        check = browser(c.lab, replay=archive)
    if check["recovered"]["originalDelivery"] != expected:
        raise RuntimeError("The restored delivery differs from the original.")
    return check


def audit_actors(c: Cluster, ns: str) -> set[str]:
    """Compare ephemeral audit pseudonyms in memory. Never export their values."""
    lines = c.kubectl("-n", ns, "logs", "-l", MATCH, "--tail=-1")
    return {
        event["actor"]
        for line in lines.splitlines()
        if '{"event":"studio.request"' in line
        and (event := json.loads(line[line.index('{"event"') :])).get("actor")
    }


def restore(c: Cluster, image: str, archive: dict, expected: str) -> dict:
    """Stop the primary, rotate the audit key and verify retained and rebuilt bytes."""
    role_check(c, PRIMARY, archive, expected)
    before = audit_actors(c, PRIMARY)
    secret_file = c.lab.root / "replacement"
    secret_file.write_text(secrets.token_urlsafe(48))
    secret_file.chmod(0o600)
    c.kubectl(
        "-n",
        PRIMARY,
        "create",
        "secret",
        "generic",
        "rotated-auth",
        f"--from-file=SECRET_KEY={secret_file}",
    )
    known = manifest(c, PRIMARY, image, secret="rotated-auth")
    c.kubectl("-n", PRIMARY, "apply", "--dry-run=server", "-f", "-", data=known)
    start = time.monotonic()
    c.kubectl("-n", PRIMARY, "scale", "deployment/" + APP, "--replicas=0")
    deadline = start + 80
    while pods(c, PRIMARY):
        if time.monotonic() > deadline:
            raise TimeoutError("The initial replicas did not stop.")
        time.sleep(0.35)
    c.kubectl("-n", PRIMARY, "apply", "-f", "-", data=known)
    result = wait_rollout(c, PRIMARY, image)
    service_check(c)
    result["readySeconds"] = round(time.monotonic() - start, 2)
    result["reinspection"] = role_check(c, PRIMARY, archive, expected)
    result["businessRecoverySeconds"] = round(time.monotonic() - start, 2)
    after = audit_actors(c, PRIMARY)
    if not before or not after or not before.isdisjoint(after):
        raise RuntimeError("Audit pseudonyms did not rotate.")
    result["auditPseudonymsRotated"] = True
    result["audit"] = audit(c, PRIMARY)
    return result


def exercise(image: str) -> dict:
    if not AXE.is_file():
        raise FileNotFoundError("Run npm ci in frontend before this exercise.")
    identifier = image_id(image)
    report = {
        "started": datetime.now(UTC).isoformat(),
        "scope": "Two namespaces on two workers in a local kind cluster. Test-only CA, private bridge and identity DNS entry. No site or external issuer.",
        "image": identifier,
        "identityImage": KEYCLOAK,
        "nodeImage": NODE,
        "limits": "Readiness samples can miss brief drops between requests. Draft recovery uses exported browser files. Identity, logging and backup recovery points still require operator tests.",
    }
    with Lab() as lab:
        c = Cluster(lab)
        with c.open():
            print("Created private exercise cluster", flush=True)
            report["version"] = c.json("version")["serverVersion"]["gitVersion"]
            report["networkProvider"] = c.json(
                "-n", "kube-system", "get", "daemonset", "kindnet"
            )["spec"]["template"]["spec"]["containers"][0]["image"]
            app = c.install_image(identifier)
            for ns in [GATEWAY, OTHER]:
                namespace(c, ns)
            install_peers(c, app)
            report["firstInstall"] = install(c, PRIMARY, app)
            report["secondInstall"] = install(c, SECONDARY, app)
            print("Two installations ready", flush=True)
            report["networkChecks"] = verify_policy(
                c, [p["metadata"]["name"] for p in pods(c, PRIMARY) if ready(p)]
            )
            print("Gateway, namespace and outbound controls passed", flush=True)
            with c.forward(PRIMARY):
                journey = browser(lab)
            archive = journey.pop("archive")
            report["journey"] = journey
            expected = journey["deliverySha256"]
            report["freshInstallRestore"] = role_check(c, SECONDARY, archive, expected)
            report["firstAudit"] = audit(c, PRIMARY)
            report["secondAudit"] = audit(c, SECONDARY)
            print("Original order and restored delivery verified", flush=True)
            report["replicaReplacement"] = replace_replica(c, app)
            report["failedUpgrade"] = failed_upgrade(c, app)
            print("Replacement and rollback verified", flush=True)
            report["coldRestore"] = restore(c, app, archive, expected)
            print("Cold restoration and audit key rotation verified", flush=True)
    report["finished"] = datetime.now(UTC).isoformat()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--image", required=True, help="Locally loaded image tag or digest"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Choose a new report file in an existing directory.")
    result = exercise(args.image)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
