# SPDX-License-Identifier: MPL-2.0
"""Exchange the same synthetic order across three isolated browser engines."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from lab import KEYCLOAK, LOGIN, Lab
from rehearse import FRONTEND, audit, browser, image_id

PLAYWRIGHT = "mcr.microsoft.com/playwright:v1.62.1-noble@sha256:dcc5531e97840b9b5e794f2814476b21571c5124a3fca2267d73041f56e7580e"


def start_client(lab: Lab) -> None:
    if lab.client:
        raise RuntimeError("The test browser is already running.")
    # Create an empty, isolated NSS database. Bind only the public CA store.
    # Neither a default browser profile nor a host trust store is touched.
    store = lab.root / "firefox-trust"
    store.mkdir(mode=0o700)
    destination = "sql:" + str(store)
    subprocess.run(
        ["certutil", "-N", "--empty-password", "-d", destination],
        stdin=subprocess.DEVNULL,
        check=True,
        timeout=15,
    )
    subprocess.run(
        [
            "certutil",
            "-A",
            "-n",
            "studio-lab",
            "-d",
            destination,
            "-t",
            "C,,",
            "-i",
            str(lab.ca),
        ],
        stdin=subprocess.DEVNULL,
        check=True,
        timeout=15,
    )
    public = store / "cert9.db"
    public.chmod(0o644)
    mounts = [
        (public, "/trust/cert9.db"),
        (lab.ca, "/etc/ssl/certs/ca-certificates.crt"),
    ]
    for name in ("playwright", "playwright-core", "@playwright/test", "axe-core"):
        mounts.append((FRONTEND / "node_modules" / name, "/qa/node_modules/" + name))
    for name in (
        "qualify-studio-web.mjs",
        "studio-browser-container.mjs",
        "studio-web-lab.mjs",
        "studio-keyboard.mjs",
    ):
        mounts.append((FRONTEND / "scripts" / name, "/qa/scripts/" + name))
    lab.client = lab._run(
        "--init",
        "--read-only",
        "--cap-drop=ALL",
        "--user=pwuser",
        "--shm-size=512m",
        "--memory=2304m",
        "--cpus=3",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=512m",
        "--tmpfs",
        "/home/pwuser:rw,nosuid,nodev,uid=1001,gid=1001,mode=0700,size=256m",
        "--add-host",
        LOGIN + ":127.0.0.1",
        *(
            arg
            for source, target in mounts
            for arg in ("-v", f"{source.resolve(strict=True)}:{target}:ro")
        ),
        PLAYWRIGHT,
        "node",
        "-e",
        "setTimeout(() => {}, 1800000)",
    )


ENGINES = ("chromium", "firefox", "webkit")
LANGUAGES = ("en", "de")
STATES = (
    "01-sign-in",
    "01b-sign-in-narrow",
    "02-buyer",
    "03-issued-request",
    "03b-issued-request-compact",
    "04-supplier",
    "04b-supplier-narrow",
    "04c-locked",
    "05-restored",
    "05b-restored-narrow",
    "06-inspection",
)
INSPECT = ("05-restored", "05b-restored-narrow", "06-inspection", "06-inspection")


SIZES = {
    "01b-sign-in-narrow": (320, 680),
    "03b-issued-request-compact": (720, 450),
    "04b-supplier-narrow": (320, 740),
    "05b-restored-narrow": (375, 740),
    "06-inspection": (720, 700),
}
FIELDS = {
    "language",
    "browser",
    "roles",
    "screens",
    "errors",
    "permissions",
    "reader",
    "backupBytes",
    "requestSha256",
    "productSha256",
    "deliverySha256",
}


def validate(run: dict, language: str, original: dict | None = None) -> None:
    expected_roles = {
        "denied": 403,
        "monitor": 403,
        "author": ["author"],
        "inspect": ["inspect"],
    }
    if original is None:
        expected_roles["issue"] = ["issue"]
    if (
        run["language"] != language
        or run["reader"] != "passed"
        or run["errors"] != []
        or run["roles"] != expected_roles
        or set(run) != FIELDS | {"workspace" if original is None else "recovered"}
        or set(run["permissions"]) != set(expected_roles)
        or type(run["backupBytes"]) is not int
        or run["backupBytes"] <= 0
        or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", run["browser"])
    ):
        raise ValueError("Check browser role, language, reader and redaction evidence.")
    if any(
        run["permissions"][role]
        != {
            route: (200 if route == "monitor" else 415) if route == role else 403
            for route in ("issue", "author", "inspect", "monitor")
        }
        for role in expected_roles
    ):
        raise ValueError("Unexpected permission test result.")
    if original is None and run["workspace"] != {
        "differentAccount": "refused",
        "originalAccount": "restored",
    }:
        raise ValueError("Workspace separation was not confirmed.")
    if any(
        not re.fullmatch(r"[a-f0-9]{64}", run[key])
        for key in ("requestSha256", "productSha256", "deliverySha256")
    ):
        raise ValueError("Missing or invalid digests.")
    states = STATES if original is None else INSPECT
    if tuple(item["label"] for item in run["screens"]) != states or any(
        set(item)
        != {"label", "width", "height", "violations", "overflow", "dialogOverflow"}
        or (item["width"], item["height"]) != SIZES.get(item["label"], (1440, 900))
        or item["violations"] != []
        or not 0 <= item["overflow"] <= 1
        or not 0 <= item["dialogOverflow"] <= 1
        for item in run["screens"]
    ):
        raise ValueError("Missing or failed screen checks.")
    if original is not None and (
        any(
            original[k] != run[k]
            for k in ("requestSha256", "productSha256", "backupBytes")
        )
        or run["recovered"]
        != {
            "originalDelivery": original["deliverySha256"],
            "regenerated": run["deliverySha256"],
        }
    ):
        raise ValueError("The recovered product or inspected delivery changed.")


def exercise(lab: Lab, driver=browser) -> dict:
    journeys = {}
    archives = {}
    witness = []
    exchanges = []
    for engine in ENGINES:
        journeys[engine] = {}
        for language in LANGUAGES:
            print(f"Authoring and inspecting with {engine} ({language})", flush=True)
            result = driver(lab, engine=engine, language=language, witness=witness)
            archives[engine, language] = result.pop("archive")
            validate(result, language)
            journeys[engine][language] = result
    common = {
        (run["requestSha256"], run["productSha256"])
        for group in journeys.values()
        for run in group.values()
    }
    if len(common) != 1:
        raise ValueError(
            "The browser or language changed the issued request or product."
        )
    for sender in ENGINES:
        # Send each of the six captured sets once. Exercise every ordered pair,
        # including a change of language and an entirely new browser profile.
        for receiver, language in zip(
            (other for other in ENGINES if other != sender), LANGUAGES, strict=True
        ):
            target = "de" if language == "en" else "en"
            print(
                f"Restoring {sender} ({language}) in {receiver} ({target})", flush=True
            )
            report = driver(
                lab,
                engine=receiver,
                language=target,
                replay=archives[sender, language],
                witness=witness,
            )
            validate(report, target, journeys[sender][language])
            exchanges.append(
                {"from": sender, "language": language, "to": receiver, "check": report}
            )
    return {"journeys": journeys, "exchanges": exchanges, "audit": audit(lab, witness)}


def measure(image: str) -> dict:
    record = {
        "started": datetime.now(UTC).isoformat(),
        "scope": "Synthetic managed handoff in Playwright. Excludes real browser releases, customer accounts and site acceptance.",
        "image": image_id(image),
        "identityImage": KEYCLOAK,
        "browserImage": PLAYWRIGHT,
    }
    with Lab() as lab:
        lab.start_web(record["image"])
        start_client(lab)
        record.update(exercise(lab))
    record["finished"] = datetime.now(UTC).isoformat()
    return record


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
