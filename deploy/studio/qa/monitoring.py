# SPDX-License-Identifier: MPL-2.0
"""Run the private monitoring rules and lose a replica in an isolated local lab."""

from __future__ import annotations

import argparse
import json
import secrets
import time
from pathlib import Path
from uuid import uuid4

import httpx
from database_lab import POSTGRES, DatabaseLab
from lab import AUDIENCE, KEYCLOAK, LOGIN, LOOPBACK, _port, docker, require_local
from rehearse import image_id

PROMETHEUS = "prom/prometheus@sha256:51c6c8c4b7866c76507995b1a16559e32ea8e96a75f77aba60d681ff40a973b9"
CONFIG = Path(__file__).resolve().parents[1] / "monitoring"
COLLECTOR = "studio-prometheus"
LIFETIME = 75


def rule_checks() -> None:
    require_local()
    for action, config in (("check", "rules.yml"), ("test", "rules.test.yml")):
        docker(
            "run",
            "--rm",
            "--pull=never",
            "--network=none",
            "--read-only",
            "--security-opt=no-new-privileges",
            "--cap-drop=ALL",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=64m",
            "--entrypoint=/bin/promtool",
            "--workdir=/etc/studio",
            "-v",
            f"{CONFIG}:/etc/studio:ro",
            PROMETHEUS,
            action,
            "rules",
            config,
        )


def lab_config(issuer: str, *, namespace: str | None = None) -> str:
    """Keep the real rules, scrape schedule, paths and trust policy in the lab."""
    text = (CONFIG / "prometheus.yml").read_text()
    for source, target in (
        ("https://login.example.org/realms/supplier", issuer),
        ("server_name: studio.example.org", "server_name: localhost"),
        (
            "- studio-monitor.supplier-studio.svc.cluster.local",
            f"- studio-monitor.{namespace}.svc.cluster.local"
            if namespace
            else "- web-fixture\n          - peer-fixture",
        ),
    ):
        if text.count(source) != 1:
            raise ValueError("Update the monitoring fixture to match the site example.")
        text = text.replace(source, target)
    return text


class MonitoringLab(DatabaseLab):
    def start_identity(self):
        self.secret = secrets.token_urlsafe(34)
        self.subject = str(uuid4())
        realm = json.loads(self.realm.read_text())
        realm["clients"].append(
            {
                "clientId": COLLECTOR,
                "enabled": True,
                "secret": self.secret,
                "protocol": "openid-connect",
                "publicClient": False,
                "standardFlowEnabled": False,
                "directAccessGrantsEnabled": False,
                "implicitFlowEnabled": False,
                "serviceAccountsEnabled": True,
                "fullScopeAllowed": False,
                "attributes": {"access.token.lifespan": str(LIFETIME)},
                "protocolMappers": realm["clients"][1]["protocolMappers"],
            }
        )
        realm["clientScopeMappings"] = {
            AUDIENCE: [{"client": COLLECTOR, "roles": ["monitor"]}]
        }
        realm["users"].append(
            {
                "id": self.subject,
                "username": "service-account-" + COLLECTOR,
                "serviceAccountClientId": COLLECTOR,
                "enabled": True,
                "clientRoles": {AUDIENCE: ["monitor"]},
            }
        )
        self.realm.write_text(json.dumps(realm))
        with self.env.open("a") as out:
            out.write(
                f"STUDIO_MONITOR_CLIENT_ID={COLLECTOR}\nSTUDIO_MONITOR_SUBJECT={self.subject}\n"
            )
        super().start_identity()

    def obtain(self) -> str:
        with httpx.Client(verify=self.trust, timeout=10, trust_env=False) as client:
            response = client.post(
                f"https://{LOOPBACK}:{self.login_port}/realms/site/protocol/openid-connect/token",
                headers={"Host": f"{LOGIN}:{self.login_port}"},
                auth=(COLLECTOR, self.secret),
                data={"grant_type": "client_credentials"},
            )
        if (
            response.status_code != 200
            or not 1 <= response.json()["expires_in"] <= LIFETIME
        ):
            raise RuntimeError(
                "The synthetic collector did not get a short-lived access token."
            )
        return response.json()["access_token"]

    def verify_access(self, token: str, port: int, *, expired: bool = False):
        with httpx.Client(
            base_url=f"https://{LOOPBACK}:{port}",
            verify=self.trust,
            headers={"Authorization": "Bearer " + token},
            timeout=10,
            trust_env=False,
        ) as client:
            response = client.get("/ops/metrics")
            if response.status_code != (401 if expired else 200):
                raise RuntimeError(
                    f"Unexpected collector response {response.status_code}."
                )
            if expired:
                return
            if "studio_operations_total" not in response.text or any(
                value in response.text for value in (self.secret, token, COLLECTOR)
            ):
                raise ValueError("Expected bounded, private application counters.")
            if client.get("/api/session").status_code != 401:
                raise ValueError("An operator token opened a browser session.")
            if client.get("/api/studio/templates").status_code != 401:
                raise ValueError("An operator token reached the editor.")

    def configure(self, path: Path) -> None:
        (path / "prometheus.yml").write_text(lab_config(self.issuer))

    def collect(self) -> int:
        path = self.root / "monitoring"
        path.mkdir()
        self.configure(path)
        (path / "rules.yml").write_bytes((CONFIG / "rules.yml").read_bytes())
        for ca in ("issuer-ca.pem", "web-ca.pem"):
            (path / ca).write_bytes(self.ca.read_bytes())
        credential = self.root / "collector-secret"
        credential.write_text(self.secret)
        # Only the disposable collector can read this mount. The enclosing
        # directory in the lab is private to the user running the rehearsal.
        for file in (*path.iterdir(), credential):
            file.chmod(0o644)
        path.chmod(0o755)
        port = _port()
        self.client = self._run(
            "--read-only",
            "--cap-drop=ALL",
            "--memory=512m",
            "--cpus=1",
            "--tmpfs",
            "/prometheus:rw,noexec,nosuid,nodev,size=128m,uid=65534,gid=65534",
            "-v",
            f"{path}:/etc/studio:ro",
            "-v",
            f"{credential}:/run/studio/collector-secret:ro",
            "-p",
            f"{LOOPBACK}:{port}:9090",
            PROMETHEUS,
            "--config.file=/etc/studio/prometheus.yml",
            "--storage.tsdb.path=/prometheus",
            "--storage.tsdb.retention.time=15m",
        )
        return port


def samples(client, query):
    response = client.get("/api/v1/query", params={"query": query})
    if response.status_code == 503:
        return []
    if response.status_code != 200 or response.json()["status"] != "success":
        raise RuntimeError("The local monitoring query failed.")
    return response.json()["data"]["result"]


def observed(client, count: int, required: set[str]):
    replicas = samples(client, "studio:observed_replicas")
    if len(replicas) != 1 or float(replicas[0]["value"][1]) != count:
        return False
    alerts = {
        row["metric"]["alertname"]
        for row in samples(client, 'ALERTS{alertstate="firing"}')
    }
    if alerts != required:
        return False
    active = samples(client, 'up{job="studio-web"} == 1')
    return (
        len(active) == count
        and len({row["metric"]["instance"] for row in active}) == count
    )


def wait_for(site, client, count, alerts, seconds=150):
    start = time.monotonic()
    while time.monotonic() - start < seconds:
        if docker("inspect", "-f", "{{.State.Running}}", site.client) != "true":
            raise RuntimeError(
                "The collector stopped. Check the private configuration."
            )
        try:
            if observed(client, count, alerts):
                return round(time.monotonic() - start, 2)
        except httpx.TransportError:
            pass
        time.sleep(2)
    raise RuntimeError(
        f"Expected evidence from {count} workers and {len(alerts)} firing alerts."
    )


def exercise(site: MonitoringLab, image: str):
    site.start_web(image, paired_port=site.web_port)
    peer_port = _port()
    site.start_web(image, paired_port=peer_port, peer=True)
    token = site.obtain()
    expired_by = time.monotonic() + LIFETIME + 2
    for port in (site.web_port, peer_port):
        site.verify_access(token, port)
    print("Both workers accepted the collector only for metrics.", flush=True)
    port = site.collect()
    with httpx.Client(
        base_url=f"http://{LOOPBACK}:{port}", timeout=3, trust_env=False
    ) as client:
        baseline = wait_for(site, client, 2, set(), seconds=80)
        print("Two workers discovered and scraped over TLS.", flush=True)
        # Ordinary requests without credentials exercise the identity alert.
        # Leave the worker that serves them running so its counters stay visible.
        with httpx.Client(verify=site.trust, timeout=5, trust_env=False) as probe:
            for _ in range(12):
                if probe.get(f"{site.origin}/api/studio/templates").status_code != 401:
                    raise RuntimeError("Unauthenticated requests must be refused.")
        site.stop("peer")
        refusals = {"StudioAccessRefusals"}
        elapsed = wait_for(site, client, 1, refusals | {"StudioMonitoringDegraded"})
        # A fast detection must not race the end of the first token lifetime.
        time.sleep(max(0.0, expired_by - time.monotonic()))
        site.verify_access(token, site.web_port, expired=True)
        print("Two alerts fired. The first token expired.", flush=True)
        started = time.monotonic()
        site.start_web(image, paired_port=peer_port, peer=True)
        wait_for(site, client, 2, refusals, seconds=90)
        recovery = round(time.monotonic() - started, 2)
        site.verify_access(site.obtain(), peer_port)
        print("Replacement observed. Replica alert cleared.", flush=True)
    return {
        "discoveredReplicas": [2, 1, 2],
        "initialScrapesSeconds": baseline,
        "detectionSeconds": elapsed,
        "recoverySeconds": recovery,
        "missingCredentialsRefused": 12,
        "maxCredentialSeconds": LIFETIME,
        "expiredTokenRefused": True,
        "sessionAndStudioRefused": True,
        "firingDuringLoss": ["StudioAccessRefusals", "StudioMonitoringDegraded"],
        "firingAfterRecovery": sorted(refusals),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new report path.")
    rule_checks()
    image = image_id(args.image)
    with MonitoringLab() as site:
        result = exercise(site, image)
    result.update(
        image=image,
        databaseImage=POSTGRES,
        identityImage=KEYCLOAK,
        collectorImage=PROMETHEUS,
        scope="Local synthetic monitoring rehearsal. No notification sent.",
    )
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
