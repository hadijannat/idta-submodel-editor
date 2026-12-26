# SPDX-License-Identifier: MPL-2.0
"""Wait for expiry of the actual managed verifier cache in a disposable lab."""

from __future__ import annotations

import argparse
import json
import selectors
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from database_lab import POSTGRES, DatabaseLab
from lab import KEYCLOAK, LOOPBACK
from rehearse import FRONTEND, ROOT, audit, image_id, lab_config

CACHE_SECONDS = 300


def _read(process, label):
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        if selector.select(timeout=75):
            message = process.stdout.readline()
            if message and json.loads(message) == {"event": label}:
                return
    raise RuntimeError(f"The browser failed at the {label} step.")


def _send(process, label):
    process.stdin.write(json.dumps({"event": label}) + "\n")
    process.stdin.flush()


def monitor(client, *, ready_by: int, want: int):
    samples = []
    start = time.monotonic()
    while True:
        live = client.get("/health/live")
        ready = client.get("/health/ready")
        elapsed = time.monotonic() - start
        if live.status_code != 200 or ready.status_code not in (200, 503):
            raise RuntimeError("Unexpected liveness or readiness response.")
        samples.append(
            {
                "elapsedSeconds": round(elapsed, 2),
                "live": live.status_code,
                "ready": ready.status_code,
            }
        )
        if elapsed > ready_by:
            raise TimeoutError("The readiness transition took too long.")
        if ready.status_code == want:
            return samples
        time.sleep(5 if want == 503 else 0.5)


def check_cache(offline: list, started: float, first_ready: float, expired: float):
    """Bound key acquisition between starting the app and its first ready response."""
    if (
        len(offline) < 2
        or any(sample["live"] != 200 for sample in offline)
        or any(sample["ready"] != 200 for sample in offline[:-1])
        or offline[-1]["ready"] != 503
        or not started <= first_ready <= expired
        or expired - started < CACHE_SECONDS
        or expired - first_ready > CACHE_SECONDS + 16
        or offline[-1]["elapsedSeconds"] - offline[-2]["elapsedSeconds"] > 16
    ):
        raise RuntimeError("Unexpected signing-key cache interval.")


def check_reviews(witness: list) -> list:
    sequence = [
        item["status"] for item in witness if item["route"] == "/api/studio/review"
    ]
    if sequence != [200, 200, 503, 503, 200]:
        raise RuntimeError("Review results do not match the outage sequence.")
    return sequence


def exercise(lab, started, first_ready):
    with (
        httpx.Client(
            base_url=f"https://{LOOPBACK}:{lab.web_port}",
            verify=lab.trust,
            timeout=10,
            trust_env=False,
        ) as client,
        subprocess.Popen(
            ["node", str(FRONTEND / "scripts/identity-outage.mjs")],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        ) as process,
    ):
        try:
            process.stdin.write(json.dumps(lab_config(lab)) + "\n")
            process.stdin.flush()
            _read(process, "baseline")
            print("Stopping only the temporary identity service.", flush=True)
            before = time.monotonic()
            lab.stop("idp")
            _send(process, "disconnected")
            _read(process, "cached")
            print(
                "Review succeeded with cached keys. Waiting for the five-minute cache to expire.",
                flush=True,
            )
            offline = monitor(client, ready_by=CACHE_SECONDS + 15, want=503)
            expired = time.monotonic()
            check_cache(offline, started, first_ready, expired)
            _send(process, "unavailable")
            _read(process, "blocked")
            print(
                "Review withheld and the draft survived. Restarting Keycloak.",
                flush=True,
            )
            restart = time.monotonic()
            tls = lab.restart_identity()
            online = monitor(client, ready_by=25, want=200)
            available = time.monotonic()
            _send(process, "restored")
            body, _ = process.communicate(timeout=75)
            if process.returncode:
                raise RuntimeError("The final browser retry did not complete.")
            checked = json.loads(body)
            done = time.monotonic()
        finally:
            if process.poll() is None:
                process.kill()
    witness = checked.pop("witness")
    sequence = check_reviews(witness)
    return {
        "browserCheck": checked,
        "reviewStatuses": sequence,
        "offlineChecks": offline,
        "recoveryChecks": online,
        "expiredAfterWebStartSeconds": round(expired - started, 2),
        "expiredAfterFirstReadySeconds": round(expired - first_ready, 2),
        "disconnectedSeconds": round(restart - before, 2),
        "restartToReadySeconds": round(available - restart, 2),
        "restartToVerifiedDownloadSeconds": round(done - restart, 2),
        "tlsConnectionsAfterRestart": tls,
        "audit": audit(lab, witness),
    }


def measure(image: str):
    target = image_id(image)
    result = {
        "scope": "One synthetic author on one loopback Studio container. Temporary Keycloak interruption with PostgreSQL preserved. No WAN.",
        "started": datetime.now(UTC).isoformat(),
        "image": target,
        "identityImage": KEYCLOAK,
        "databaseImage": POSTGRES,
    }
    with DatabaseLab() as lab:
        started = time.monotonic()
        lab.start_web(target)
        result.update(exercise(lab, started, time.monotonic()))
    result["finished"] = datetime.now(UTC).isoformat()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new report file.")
    result = measure(args.image)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
