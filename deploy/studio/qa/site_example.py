#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Create synthetic site records for learning and tests only.

Each role signs its own file with a throwaway key. The public example never
contains private keys. No network, registered identities or field data.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from site_records import NAMESPACE, ROLES, hash_bytes, utc
from site_review import EXERCISES, INCIDENTS


def stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def token(text):
    return hash_bytes(("simulation only / " + text).encode())


def example(site, phase="pilot", prior=None):
    """Two independent sites each have a pilot and a later routine period."""
    start = datetime(2025, 1 if phase == "pilot" else 6, 1, tzinfo=UTC) + timedelta(
        days=int(site[1:]) - 1
    )
    end = start + timedelta(days=90) if phase == "pilot" else start.replace(month=12)
    plan = {
        "siteWindow": 1,
        "evidenceClass": "synthetic",
        "phase": phase,
        "site": site,
        "releaseSha256": token("release"),
        "profileSha256": token("profile"),
        "deploymentSha256": token(site + " deployment"),
        "configurationSha256": token(site + " config"),
        "startUTC": stamp(start),
        "endUTC": stamp(end),
        "receiptSeconds": 300,
        "minimumOrders": 200,
        "scheduled": [[stamp(start), stamp(end)]],
        "maintenance": [],
        "restoreDrills": ["D01"],
        "publicKeys": {role: token(site + role) for role in ROLES},
        "qualification": None
        if phase == "pilot"
        else {
            "decisionSha256": token("joint decision"),
            "pilotPlanSha256": prior,
            "qualifiedUTC": "2025-05-01T00:00:00Z",
        },
    }
    prefix = site + " " + phase + " "
    entries = {"register": [], "supplier": [], "buyer": []}
    for i in range(200):
        label = prefix + str(i)
        identity = {"orderKey": token(label), "originalSha256": token(label + " order")}
        began = start + timedelta(hours=1 + 10 * i)
        product = token(label + " product")
        entries["register"].append({**identity, "startedUTC": stamp(began)})
        entries["supplier"].append(
            {
                **identity,
                "attempts": 2 if i % 10 == 0 else 1,
                "state": "transferred",
                "deliveredUTC": stamp(began + timedelta(seconds=30)),
                "productSha256": product,
                "auditSha256": token(label + " history"),
            }
        )
        entries["buyer"].append(
            {
                **identity,
                "decision": "accepted",
                "verifiedUTC": stamp(began + timedelta(seconds=301 if i == 0 else 300)),
                "productSha256": product,
                "receiptSha256": token(label + " receipt"),
            }
        )
    # At exactly 90 days this is the 99.5% boundary, with 48 missing
    # heartbeats and 600 outage minutes, including minutes with a good probe.
    entries["operator"] = {
        "healthy": [[stamp(start + timedelta(minutes=48)), stamp(end)]],
        "outages": [
            [
                stamp(start + timedelta(minutes=48)),
                stamp(start + timedelta(minutes=648)),
            ]
        ],
        "incidents": dict.fromkeys(INCIDENTS, 0),
        "materialChange": False,
        "tests": {
            k: {"passed": True, "evidenceSha256": token(prefix + k)} for k in EXERCISES
        },
        "restores": {
            "D01": {
                "clean": True,
                "lossSeconds": 900,
                "recoverySeconds": 14400,
                "evidenceSha256": token(prefix + "recovery"),
            }
        },
    }
    return plan, entries


def write_json(path, record):
    data = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode()
    with path.open("xb") as file:
        file.write(data)
    return hash_bytes(data)


def sign_example(folder, plan, entries):
    if plan["evidenceClass"] != "synthetic":
        raise ValueError("This utility signs only synthetic examples.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as work:
        for role in ROLES:
            key = Path(work) / role
            subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-t",
                    "ed25519",
                    "-f",
                    key,
                    "-C",
                    "synthetic",
                    "-N",
                    "",
                ],
                check=True,
                stdin=subprocess.DEVNULL,
                timeout=15,
            )
            plan["publicKeys"][role] = " ".join(
                key.with_suffix(".pub").read_text().split()[:2]
            )
        pin = write_json(folder / "plan.json", plan)
        cutoff = utc(plan["endUTC"]) + timedelta(seconds=plan["receiptSeconds"])
        for role in ROLES:
            path = folder / (role + ".json")
            write_json(
                path,
                {
                    "role": role,
                    "planSha256": pin,
                    "cutoffUTC": stamp(cutoff),
                    "records": entries[role],
                },
            )
            subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-Y",
                    "sign",
                    "-n",
                    NAMESPACE,
                    "-f",
                    Path(work) / role,
                    path,
                ],
                check=True,
                stdin=subprocess.DEVNULL,
                timeout=15,
            )
    return pin


def make_examples(root: Path):
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    pins = {}
    for site in ("S01", "S02"):
        pilot = "pilot-" + site
        normal = "routine-" + site
        pins[pilot] = sign_example(root / pilot, *example(site))
        pins[normal] = sign_example(
            root / normal, *example(site, "routine", pins[pilot])
        )
    write_json(root / "illustrative-pins.json", pins)
    return pins


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    folder = parser.parse_args().directory
    pins = make_examples(folder)
    print("Synthetic examples only. From the example folder, use site_review.py with")
    print(
        "--synthetic --output review.json",
        *(f"--{name.split('-')[0]} {name} {pin}" for name, pin in pins.items()),
    )
