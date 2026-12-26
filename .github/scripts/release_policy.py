#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Read the upstream release controls as an administrator. This tool only performs GETs.

Run outside Actions. Compare the repository's two explicit tag rulesets with
the approved profile. A different combination needs separate review, even if
it may enforce an equally strong policy.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from release_evidence import REPOSITORY

SCOPE = {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}}
# GitHub.com predefined repository role. Never infer the role from its display name.
ADMINS = [{"actor_type": "RepositoryRole", "actor_id": 5, "bypass_mode": "always"}]


def read(path: str, *, pages: bool = False):
    command = [
        "gh",
        "api",
        "--hostname",
        "github.com",
        "--method",
        "GET",
        "-H",
        "X-GitHub-Api-Version: 2026-03-10",
        "-H",
        "Accept: application/vnd.github+json",
    ]
    if pages:
        command.extend(["--paginate", "--slurp"])
    result = subprocess.run(
        [*command, f"repos/{REPOSITORY}{path}"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
        check=True,
    )
    return json.loads(result.stdout)


def classify(record: dict) -> str:
    """The exception belongs only on creation. Hidden exceptions cannot pass."""
    if (
        record["source_type"] != "Repository"
        or record["source"] != REPOSITORY
        or record["target"] != "tag"
        or record["enforcement"] != "active"
        or record["conditions"] != SCOPE
    ):
        return "review"
    operations = sorted(rule["type"] for rule in record["rules"])
    for rule in record["rules"]:
        parameters = rule.get("parameters", {})
        if parameters and not (
            rule["type"] == "update"
            and set(parameters) == {"update_allows_fetch_and_merge"}
            and parameters["update_allows_fetch_and_merge"] is False
        ):
            return "review"
    if operations == ["creation"] and record.get("bypass_actors") == ADMINS:
        return "adminCreation"
    if operations == ["deletion", "update"] and record.get("bypass_actors") == []:
        return "noChanges"
    return "review"


def assess() -> dict:
    repo = read("")
    if (
        repo.get("full_name") != REPOSITORY
        or repo.get("default_branch") != "main"
        or repo.get("archived") is not False
        or repo.get("permissions", {}).get("admin") is not True
    ):
        raise ValueError("Confirm the upstream repository and administration access.")
    main = read("/branches/main")
    sha = main["commit"]["sha"]
    if main["name"] != "main" or not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Could not confirm main.")
    immutable = read("/immutable-releases")
    pages = read("/rulesets?includes_parents=true&per_page=100", pages=True)
    if (
        not isinstance(pages, list)
        or not pages
        or not all(isinstance(p, list) for p in pages)
    ):
        raise ValueError("Could not read all repository rulesets.")
    rules = []
    ids = set()
    for page in pages:
        for summary in page:
            if summary["target"] != "tag" or summary["enforcement"] == "disabled":
                continue
            rid = summary["id"]
            if type(rid) is not int or rid <= 0 or rid in ids:
                raise ValueError("Ambiguous tag ruleset identity.")
            ids.add(rid)
            record = read(f"/rulesets/{rid}?includes_parents=true")
            if record["id"] != rid or record["enforcement"] != summary["enforcement"]:
                raise ValueError("Ruleset changed while checking it.")
            rules.append({"id": rid, "control": classify(record)})
    protected = main["protected"] is True
    enabled = immutable["enabled"] is True
    expected = sorted(r["control"] for r in rules) == ["adminCreation", "noChanges"]
    return {
        "checkedUTC": datetime.now(UTC).isoformat(timespec="seconds"),
        "repository": REPOSITORY,
        "main": sha,
        "mainProtected": protected,
        "immutableReleases": enabled,
        "tagPattern": "refs/tags/v*",
        "rulesets": rules,
        "matchesApprovedControls": protected and enabled and expected,
        "scope": "Repository settings only. Separate review covers main's approval policy, registry writers, release contents, recipients and the independent installer.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, help="Optional fresh path for the public summary."
    )
    args = parser.parse_args()
    try:
        result = assess()
        text = json.dumps(result, indent=2) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(text)
        print(text, end="")
        return 0 if result["matchesApprovedControls"] else 1
    except (
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        subprocess.SubprocessError,
    ):
        # Do not log confidential rules, account details or a response from gh.
        print(
            "Release controls could not be verified. Check administrative read access, the response and the output path.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
