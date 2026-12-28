# SPDX-License-Identifier: MPL-2.0
"""Send real Prometheus alerts to two private, disposable test queues."""

from __future__ import annotations

import argparse
import json
import secrets
import ssl
import time
from pathlib import Path

import httpx
from database_lab import POSTGRES
from lab import KEYCLOAK, LOOPBACK, _port, docker
from monitoring import CONFIG, PROMETHEUS, MonitoringLab, exercise, rule_checks
from rehearse import image_id

ALERTMANAGER = "prom/alertmanager@sha256:4e3d029e69c7f61dd53a2b31a3dc427a2b81736cffca185c0854075e07969e36"
OPERATIONS = "StudioMonitoringDegraded"
ACCESS = "StudioAccessRefusals"
DESTINATION = "queue-fixture"
MANAGER = "alert-fixture"


def receipts(rows):
    # Both alerts can fire in the same interval. Their relative order is immaterial.
    expected = {
        OPERATIONS: [("firing", 503), ("firing", 200), ("resolved", 200)],
        ACCESS: [("firing", 200)],
    }
    received = {name: [] for name in expected}
    times = []
    for name, state, status, stamp in rows:
        if name not in received or (times and stamp < times[-1]):
            raise ValueError("Unexpected alert or time order.")
        times.append(stamp)
        received[name].append((state, status))
        if expected[name][: len(received[name])] != received[name]:
            raise ValueError("Missing or repeated alert, retry or recovery.")
    if received != expected:
        return None
    attempts = [stamp for name, _, _, stamp in rows if name == OPERATIONS]
    return {
        "events": [
            {
                "route": "operations" if name == OPERATIONS else "access",
                "alert": name,
                "state": state,
                "status": status,
                "secondsAfterFirst": round(stamp - times[0], 3),
            }
            for name, state, status, stamp in rows
        ],
        "retrySeconds": round(attempts[1] - attempts[0], 3),
        "resolutionAfterRetrySeconds": round(attempts[2] - attempts[1], 3),
    }


class NotificationLab(MonitoringLab):
    extra_hosts = MonitoringLab.extra_hosts + (
        ("alerts", MANAGER),
        ("queue", DESTINATION),
        ("sender", "sender-fixture"),
    )
    client_certs = frozenset({"sender"})

    def configure(self, path: Path) -> None:
        super().configure(path)
        fragment = (CONFIG / "alerting.yml").read_text()
        if fragment.count("alerts.example.org:9093") != 1:
            raise ValueError("Check the private alert target.")
        with (path / "prometheus.yml").open("a") as config:
            config.write(
                "\n" + fragment.replace("alerts.example.org:9093", f"{MANAGER}:9093")
            )
        (path / "alert-ca.pem").write_bytes(self.ca.read_bytes())
        for extension in ("crt", "key"):
            leaf = self.root / "sender" / ("tls." + extension)
            (path / ("alert-client." + extension)).write_bytes(leaf.read_bytes())

    def start_queue(self, image: str):
        config = self.root / "routing"
        config.mkdir()
        for filename in ("alertmanager.yml", "alertmanager-web.yml"):
            (config / filename).write_bytes((CONFIG / filename).read_bytes())
        for filename in ("notification-ca.pem", "collector-ca.pem"):
            (config / filename).write_bytes(self.ca.read_bytes())
        config.chmod(0o755)
        for file in config.iterdir():
            file.chmod(0o644)
        tokens = (secrets.token_urlsafe(34), secrets.token_urlsafe(34))
        prepare_tokens = (
            "for route in operations access; do "
            'IFS= read -r token; printf "%s" "$token" > "/run/studio/$route-token"; done'
        )
        common = (
            "--read-only",
            "--cap-drop=ALL",
            "--memory=128m",
            "--cpus=0.5",
        )
        trust = self.root / "queue" / "ca.pem"
        trust.write_bytes(self.ca.read_bytes())
        trust.chmod(0o644)
        sink = Path(__file__).with_name("notification_sink.py").resolve()
        self.sink = self._start_private(
            *common,
            "--no-healthcheck",
            "--network-alias",
            DESTINATION,
            "-v",
            f"{sink}:/sink.py:ro",
            "-v",
            f"{self.root / 'queue'}:/tls:ro",
            image=image,
            uid=10001,
            prepare=prepare_tokens,
            lines=tokens,
            command=("python", "-I", "-B", "/sink.py"),
        )
        self.stack.callback(self.stop, "sink")
        port = _port()
        self.manager = self._start_private(
            *common,
            "--network-alias",
            MANAGER,
            "--tmpfs",
            "/alertmanager:rw,noexec,nosuid,nodev,size=16m,uid=65534,gid=65534",
            "-v",
            f"{self.root / 'alerts'}:/tls:ro",
            "-v",
            f"{config}:/etc/studio:ro",
            "-p",
            f"{LOOPBACK}:{port}:9093",
            image=ALERTMANAGER,
            uid=65534,
            prepare=(
                prepare_tokens + "; for route in operations access; do "
                'IFS= read -r url; printf "%s" "$url" > "/run/studio/$route-url"; done'
            ),
            lines=(
                *tokens,
                f"https://{DESTINATION}:9443/operations",
                f"https://{DESTINATION}:9443/access",
            ),
            command=(
                "/bin/alertmanager",
                "--config.file=/etc/studio/alertmanager.yml",
                "--web.config.file=/etc/studio/alertmanager-web.yml",
                "--cluster.listen-address=",
                "--storage.path=/alertmanager",
            ),
        )
        self.stack.callback(self.stop, "manager")
        self.check_transport(port)
        refusal = docker("exec", self.sink, "python", "-I", "-B", "/sink.py", "check")
        if refusal != "4 refusals":
            raise RuntimeError("Missing or swapped queue credentials were not refused.")

    def check_transport(self, port: int):
        url = f"https://{LOOPBACK}:{port}/-/ready"
        sender = self.root / "sender"
        context = ssl.create_default_context(cafile=str(self.ca))
        context.load_cert_chain(sender / "tls.crt", sender / "tls.key")
        with httpx.Client(verify=context, trust_env=False, timeout=3) as client:
            start = time.monotonic()
            while time.monotonic() - start < 30:
                if (
                    docker("inspect", "-f", "{{.State.Running}}", self.manager)
                    != "true"
                ):
                    raise RuntimeError("The private Alertmanager stopped.")
                try:
                    if client.get(url).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.5)
            else:
                raise RuntimeError(
                    "Collector could not reach the private Alertmanager."
                )
            try:
                httpx.get(url, verify=self.trust, trust_env=False, timeout=3)
            except (httpx.ReadError, httpx.ConnectError, httpx.RemoteProtocolError):
                pass
            else:
                raise RuntimeError(
                    "Expected the TLS client certificate to be required."
                )
            if client.get(url).status_code != 200:
                raise RuntimeError("Collector lost its authenticated connection.")

    def check_delivery(self):
        start = time.monotonic()
        while time.monotonic() - start < 75:
            events = docker("logs", self.sink).splitlines()
            if "invalid" in events:
                raise ValueError("Unexpected notification payload.")
            report = receipts([json.loads(line) for line in events])
            if report:
                return {
                    **report,
                    "missingClientCertificateRefused": True,
                    "missingOrSwappedQueueTokensRefused": 4,
                }
            time.sleep(1)
        raise RuntimeError("Could not verify notification routing, retry and recovery.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new report path.")
    rule_checks()
    image = image_id(args.image)
    with NotificationLab() as site:
        site.start_queue(image)
        result = exercise(site, image)
        result["notifications"] = site.check_delivery()
    result.update(
        image=image,
        databaseImage=POSTGRES,
        identityImage=KEYCLOAK,
        collectorImage=PROMETHEUS,
        routerImage=ALERTMANAGER,
        scope="One disposable lab and two synthetic HTTPS destinations. No person, external queue or on-call response measured.",
    )
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
