# SPDX-License-Identifier: MPL-2.0
"""Record a one-minute preflight or an eight-hour authenticated local service trial.

From the repository root, install the backend dependencies, Chromium and the
frontend packages. Run with PYTHONPATH=backend. No remote targets are accepted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import selectors
import subprocess
from collections import Counter
from pathlib import Path

from database_lab import POSTGRES, DatabaseLab
from lab import KEYCLOAK, Lab, docker
from rehearse import FRONTEND, ROOT, image_id, lab_config
from trial_audit import audited_trial

HASHES = {
    "one-json": "2ff987490f5787052135debddcaaeaf34c30e048fd4e6bfe882e9891039da0f4",
    "one-xml": "5e110bd832478366dd7c1a42dfa2a2b35a803bee80cd3edc92e85672885c718f",
    "five-json": "26e68f191cecc7d429dbf3a8831f5736c96803ae50495c808c79d72811ceaa8a",
    "five-xml": "217a98d7b3b1cc854ca5d408171e34fd801b4be95b45c660701cfe1838ee1440",
}
USERS = 25
WAVE_MS = 30_000


def cases():
    from app.services.studio.product_checks import read_product

    folder = ROOT / "backend/tests/fixtures/p402"
    result = []
    for name, expected in HASHES.items():
        data = (folder / (name + ".aasx")).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError("The reviewed P-402 package has changed.")
        product = read_product(data, "aasx", "3.1")
        encoding = name.split("-")[1]
        request = (folder / f"{encoding}.request.json").read_bytes()
        payload = json.dumps(
            {
                "environment": product.environment,
                "files": [part.as_json() for part in product.parts],
                "buyer": json.loads(request),
            },
            separators=(",", ":"),
        )
        result.append(
            {
                "id": name,
                "size": len(data),
                "sha256": expected,
                "payload": payload,
                "payloadSha256": hashlib.sha256(payload.encode()).hexdigest(),
                "requestSha256": hashlib.sha256(request).hexdigest(),
            }
        )
    return result


def distribution(rows):
    ordered = sorted(r["ms"] for r in rows if r["status"] == 200 and r["verified"])

    def percentile(p):
        return ordered[math.ceil(p * len(ordered)) - 1] if ordered else None

    return {
        "count": len(rows),
        "verified": len(ordered),
        "p50Ms": percentile(0.5),
        "p95Ms": percentile(0.95),
        "p99Ms": percentile(0.99),
        "maxMs": percentile(1),
    }


def summarize(events):
    header = events[0]
    start = next((e for e in events if e["type"] == "start"), {})
    end = events[-1] if events[-1]["type"] == "finish" else {}
    waves = [e for e in events if e["type"] == "wave"]
    sessions = [e for e in events if e["type"] == "sessions"]
    samples = [r for w in waves for r in w["rows"]]
    codes = Counter(str(r["status"]) for r in samples)
    server_errors = sum(r["status"] == 0 or r["status"] >= 500 for r in samples)
    bad_data = sum(r["status"] == 200 and not r["verified"] for r in samples)
    counts = distribution(samples)
    all_waves = 961 if header["plan"] == "eight-hours" else 3
    elapsed = waves[-1]["elapsedMs"] if waves else 0
    complete = (
        bool(end)
        and bool(start)
        and header["plan"] in {"eight-hours", "preflight"}
        and len(sessions) >= 2
        and all(session["users"] == USERS for session in sessions)
        and all(session["renew"] == (i > 0) for i, session in enumerate(sessions))
        and len(waves) == all_waves
        and all(
            w["wave"] == i
            and w["elapsedMs"] - i * WAVE_MS == w["driftMs"]
            and len(w["rows"]) == USERS
            and all(
                math.isfinite(r["ms"])
                and r["ms"] >= 0
                and (r["status"] == 200 or not r["verified"])
                for r in w["rows"]
            )
            and [r["case"] for r in w["rows"]]
            == [list(HASHES)[(i + j) % 4] for j in range(USERS)]
            for i, w in enumerate(waves)
        )
    )
    peak = max((abs(w["driftMs"]) for w in waves), default=0)
    rate = server_errors / len(samples) if samples else None
    result = {
        **header,
        "startedUTC": start.get("utc"),
        "finishedUTC": end.get("utc"),
        "browser": start.get("browser"),
        "lastWaveMs": elapsed,
        "complete": complete,
        "plannedWaves": all_waves,
        "waves": len(waves),
        "loginRounds": len(sessions),
        "successfulLogins": sum(e["users"] for e in sessions),
        "maxLaunchSpreadMs": max((w["spreadMs"] for w in waves), default=0),
        "overlappingWaves": sum(w["overlapMs"] > 0 for w in waves),
        "maxScheduleDriftMs": peak,
        "summary": counts,
        "byCase": {
            name: distribution([r for r in samples if r["case"] == name])
            for name in HASHES
        },
        "statuses": dict(codes),
        "serviceErrors": server_errors,
        "serviceErrorRate": rate,
        "integrityFailures": bad_data,
        "otherRefusals": len(samples) - server_errors - counts["verified"] - bad_data,
    }
    result["thresholdsMet"] = bool(
        complete
        and elapsed >= (all_waves - 1) * WAVE_MS - 5
        and peak < 5000
        and result["overlappingWaves"] == all_waves
        and not bad_data
        and not result["otherRefusals"]
        and rate is not None
        and rate < 0.005
        and counts["p95Ms"] is not None
        and counts["p95Ms"] <= 2000
    )
    return result


def records(stream, timeout=150):
    """Read coalesced events without leaving one in a text wrapper's buffer."""
    pending = b""
    with selectors.DefaultSelector() as selector:
        selector.register(stream, selectors.EVENT_READ)
        while True:
            if not selector.select(timeout=timeout):
                raise TimeoutError("The browser stopped reporting progress.")
            chunk = os.read(stream.fileno(), 65536)
            if not chunk:
                if pending:
                    raise RuntimeError("The browser left an incomplete trial record.")
                break
            pending += chunk
            while b"\n" in pending:
                raw, pending = pending.split(b"\n", 1)
                event = json.loads(raw)
                if event["type"] not in {
                    "sessions",
                    "start",
                    "wave",
                    "finish",
                    "interrupted",
                }:
                    raise ValueError("Unexpected trial record.")
                if event["type"] == "interrupted" and (
                    set(event) != {"type", "stage", "wave", "reason"}
                    or event["stage"]
                    not in {
                        "setup",
                        "login",
                        "renew",
                        "schedule",
                        "review",
                        "validate",
                    }
                    or event["reason"] not in {"timeout", "failed"}
                    or not isinstance(event["wave"], int)
                ):
                    raise ValueError("Unexpected trial diagnostic.")
                yield event


def measure(lab, image, plan, samples, journal):
    if not lab.web:
        raise RuntimeError("The isolated service is not running.")
    items = cases()
    constraints = json.loads(
        docker(
            "inspect",
            "--format",
            '{"cpu":{{.HostConfig.NanoCpus}},"memory":{{.HostConfig.Memory}}}',
            lab.web,
        )
    )
    actual = docker("inspect", "--format", "{{.Image}}", lab.web)
    if actual != image:
        raise RuntimeError("The service image differs from the intended build.")
    header = {
        "type": "trial",
        "plan": plan,
        "image": image,
        "identity": KEYCLOAK,
        "identityProfile": (
            {
                "mode": "start",
                "database": POSTGRES,
                "tlsConnectionsAtStart": lab.before_tls,
            }
            if isinstance(lab, DatabaseLab)
            else {"mode": "start-dev"}
        ),
        "platform": platform.system() + " " + platform.machine(),
        "replicas": 1,
        "cpuLimit": constraints["cpu"] / 1e9,
        "memoryLimitBytes": constraints["memory"],
        "users": USERS,
        "waveIntervalMs": WAVE_MS,
        "payloads": [{k: v for k, v in c.items() if k != "payload"} for c in items],
        "scope": "Disposable loopback HTTPS. Concurrent Chromium contexts with distinct synthetic Keycloak accounts. Authenticated review only. TLS to the local container. No site or WAN.",
        "method": "Fixed waves every 30 s. Rotate four reviewed pump payloads. Latency runs from browser fetch to full response bytes. Nearest-rank percentiles use validated HTTP 200 responses. Check every returned AASX length and SHA-256, round trip and independent reader. Status 0 means no complete response. Authorization is timed separately.",
    }
    request = dict(lab_config(lab), cases=items, plan=plan)
    with (
        samples.open("x", encoding="utf-8") as log,
        subprocess.Popen(
            ["node", str(FRONTEND / "scripts/trial-studio-web.mjs")],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        ) as process,
    ):
        events = [header]
        print(json.dumps(header), file=log, flush=True)
        try:
            process.stdin.write(json.dumps(request) + "\n")
            process.stdin.close()
            for event in records(process.stdout):
                private = None
                if event["type"] == "wave":
                    private = [row.copy() for row in event["rows"]]
                    for row in event["rows"]:
                        row.pop("request", None)
                events.append(event)
                print(json.dumps(event, separators=(",", ":")), file=log, flush=True)
                if private is not None:
                    # Even a failed collector must leave the redacted timings for diagnosis.
                    journal.record(private)
                if event["type"] == "interrupted":
                    print(
                        "Stopped during",
                        event["stage"],
                        "at wave",
                        event["wave"],
                        event["reason"],
                        flush=True,
                    )
                if event["type"] == "wave" and event["wave"] % 10 == 0:
                    print(
                        "Wave", event["wave"], distribution(event["rows"]), flush=True
                    )
            if process.wait(timeout=30):
                # Browser errors can contain OAuth URLs. Keep diagnostics local.
                raise RuntimeError(
                    "Browser trial stopped. Keep any partial samples as incomplete."
                )
        finally:
            if process.poll() is None:
                process.kill()
    return summarize(events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument(
        "--plan", choices=["preflight", "eight-hours"], default="preflight"
    )
    parser.add_argument(
        "--output", required=True, type=Path, help="Fresh report directory."
    )
    parser.add_argument(
        "--postgres",
        action="store_true",
        help="Run the real local identity server in start mode with disposable PostgreSQL over TLS.",
    )
    args = parser.parse_args()
    image = image_id(args.image)
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    profile = DatabaseLab if args.postgres else Lab
    with profile(workers=USERS) as lab:
        lab.start_web(image)
        report = audited_trial(
            measure, lab, image, args.plan, args.output / "samples.jsonl", USERS
        )
        if isinstance(lab, DatabaseLab):
            report["identityTLSConnectionsAtEnd"] = lab.database_tls_connections()
    (args.output / "trial.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report["summary"])
    if not report["thresholdsMet"]:
        raise SystemExit("Local trial missed its targets.")


if __name__ == "__main__":
    main()
