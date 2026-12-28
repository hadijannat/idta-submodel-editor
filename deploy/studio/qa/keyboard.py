# SPDX-License-Identifier: MPL-2.0
"""Check keyboard journeys and reflow against the local managed image."""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from lab import KEYCLOAK, Lab
from rehearse import AXE, audit, browser, image_id

PROFILES = (
    (1440, 900, "normal"),
    (640, 450, "normal"),
    (320, 225, "normal"),
    (640, 450, "forced"),
    (320, 225, "spaced"),
)
STATES = (
    "01-sign-in",
    "02-buyer",
    "02b-guide-selection",
    "02c-field-rule",
    "02d-delivery",
    "03-issued-request",
    "04-supplier",
    "04d-review-error",
    "04c-locked",
    "04e-accept-request",
    "05a-backup",
    "05-restored",
    "05c-ready",
    "06a-both-files",
    "06-inspection",
)
HASHES = ("requestSha256", "productSha256", "deliverySha256")


def measure(run: dict, language: str, width: int, height: int, appearance: str) -> dict:
    """Fail closed on partial journeys. Keep only the public measurements."""
    if (
        "archive" in run
        or run["language"] != language
        or run["appearance"] != appearance
        or run["errors"] != []
        or run["reader"] != "passed"
        or run["workspace"]
        != {"differentAccount": "refused", "originalAccount": "restored"}
        or not re.fullmatch(r"[0-9.]+", run["browser"])
        or any(not re.fullmatch(r"[0-9a-f]{64}", run[key]) for key in HASHES)
    ):
        raise ValueError("Missing or unexpected browser evidence.")
    screens = run["screens"]
    if tuple(item["label"] for item in screens) != STATES or any(
        item["width"] != width
        or item["height"] != height
        or item["violations"] != []
        or not (0 <= item["overflow"] <= 1)
        or not (0 <= item["dialogOverflow"] <= 1)
        for item in screens
    ):
        raise ValueError("Incomplete or failed screen checks.")
    keys = run["keys"]
    counters = ("actions", "tabs", "longestPath", "fileChoosers", "textEntries")
    if (
        any(type(keys[key]) is not int or keys[key] <= 0 for key in counters)
        or keys["fileChoosers"] != 4
        or keys["textEntries"] != 2
        or keys["jumps"] != {"opened": 1, "unlocked": 2, "restored": 1}
    ):
        raise ValueError("Missing keyboard interaction or product shortcut.")
    return {
        "language": language,
        "browser": run["browser"],
        "width": width,
        "height": height,
        "appearance": appearance,
        "statesChecked": len(screens),
        "maxOverflowPx": max(item["overflow"] for item in screens),
        "maxDialogOverflowPx": max(item["dialogOverflow"] for item in screens),
        "axeViolations": 0,
        "keys": {key: keys[key] for key in (*counters, "jumps")},
        **{key: run[key] for key in HASHES},
    }


def exercise(image: str) -> dict:
    if not AXE.is_file():
        raise FileNotFoundError("Run npm ci in frontend before the rehearsal.")
    current = image_id(image)
    result = {
        "started": datetime.now(UTC).isoformat(),
        "scope": (
            "Synthetic orders in Chromium. Keyboard navigation inside Studio. "
            "Automated sign-in and file selection. Fixed CSS viewports, emulated "
            "forced colours and user spacing. Human usability, assistive technology "
            "and actual zoom still require a separate review."
        ),
        "image": current,
        "identityImage": KEYCLOAK,
        "states": list(STATES),
        "runs": [],
    }
    with Lab() as lab:
        lab.start_web(current)
        for width, height, appearance in PROFILES:
            for language in ("en", "de"):
                print(f"Checking {language} {width}x{height} {appearance}", flush=True)
                run = browser(
                    lab,
                    language=language,
                    keyboard_viewport={"width": width, "height": height},
                    appearance=appearance,
                )
                result["runs"].append(measure(run, language, width, height, appearance))
        for key in ("requestSha256", "productSha256"):
            if len({item[key] for item in result["runs"]}) != 1:
                raise ValueError(
                    "Keyboard journeys changed the request or the product."
                )
        result["audit"] = audit(lab)
    result["finished"] = datetime.now(UTC).isoformat()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new report path.")
    report = exercise(args.image)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
