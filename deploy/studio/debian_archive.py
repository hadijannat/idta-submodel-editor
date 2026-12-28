# SPDX-License-Identifier: MPL-2.0
"""Isolated APT worker for check_os_updates.py. The release image never runs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import cmp_to_key
from pathlib import Path

SUITES = {
    "trixie": "debian",
    "trixie-updates": "debian",
    "trixie-security": "debian-security",
}
VERSION = re.compile(r"[0-9][A-Za-z0-9.+~:-]{0,255}")
NAME = re.compile(r"[a-z0-9][a-z0-9.+-]{1,199}")
CONF = """
Dir::Etc::parts "/tmp/empty";
Dir::Etc::main "/dev/null";
Dir::Etc::sourcelist "/tmp/official.list";
Dir::Etc::sourceparts "/tmp/empty";
Dir::Etc::preferences "/dev/null";
Dir::Etc::preferencesparts "/tmp/empty";
Dir::State::status "/dev/null";
Dir::State::Lists "/tmp/lists";
Dir::Cache "/tmp/cache";
Dir::Log "/tmp/logs";
Acquire::Languages "none";
Acquire::Retries "1";
Acquire::https::Timeout "25";
Acquire::http::Timeout "25";
Acquire::Check-Date "true";
Acquire::Check-Valid-Until "true";
Acquire::AllowInsecureRepositories "false";
APT::Update::Error-Mode "any";
"""


def validate(packages: dict, arch: str) -> None:
    if arch not in {"amd64", "arm64"} or not 1 <= len(packages) <= 512:
        raise ValueError("Invalid archive query.")
    for name, row in packages.items():
        if (
            not NAME.fullmatch(name)
            or set(row) != {"version", "architecture"}
            or not VERSION.fullmatch(row["version"])
            or row["architecture"] not in {arch, "all"}
        ):
            raise ValueError("Expected a single-architecture Debian inventory.")


def compare(left: str, right: str) -> int:
    if left == right:
        return 0
    for relation, result in (("gt", 1), ("lt", -1)):
        code = subprocess.run(
            ["dpkg", "--compare-versions", left, relation, right],
            check=False,
            timeout=5,
            stderr=subprocess.DEVNULL,
        ).returncode
        if code == 0:
            return result
        if code != 1:
            raise ValueError("Debian version comparison failed.")
    return 0


def versions(packages: dict, arch: str, table: str) -> dict:
    """Compare all advertised versions. Never substitute the helper's installed set."""
    validate(packages, arch)
    origins = {
        f"https://deb.debian.org/{repo} {suite}/main {arch} Packages": suite
        for suite, repo in SUITES.items()
    }
    available = {name: {} for name in packages}
    for line in table.splitlines():
        name, version, origin = (item.strip() for item in line.split("|"))
        if (
            name not in packages
            or not VERSION.fullmatch(version)
            or origin not in origins
        ):
            raise ValueError("Unexpected archive result.")
        available[name].setdefault(version, set()).add(origins[origin])
    rows = {}
    for name, choices in available.items():
        latest = max(choices, key=cmp_to_key(compare), default=None)
        installed = packages[name]["version"]
        state = "unlisted"
        if latest:
            relation = compare(latest, installed) if latest != installed else 0
            state = {1: "upgrade", 0: "current", -1: "ahead"}[relation]
        rows[name] = {
            **packages[name],
            "available": latest,
            "suites": sorted(choices.get(latest, ())),
            "status": state,
        }
    return rows


def indexes(folder: Path, arch: str, now: datetime) -> dict:
    """Check completeness and dates after successful authentication by APT."""
    result = {}
    for suite, repo in SUITES.items():
        prefix = f"deb.debian.org_{repo}_dists_{suite}"
        contents = (folder / (prefix + "_InRelease")).read_bytes()
        files = list(folder.glob(prefix + "_main_binary-" + arch + "_Packages*"))
        if len(files) != 1 or not files[0].stat().st_size:
            raise ValueError("Missing or ambiguous binary index.")

        def field(name: str, data: bytes = contents) -> str:
            matches = re.findall("^" + name + r": (.+)$", data.decode(), re.MULTILINE)
            if len(matches) != 1:
                raise ValueError("Missing or duplicate release field.")
            return matches[0]

        if field("Codename") != suite or field("Origin") != "Debian":
            raise ValueError("Unexpected Debian suite.")
        published = parsedate_to_datetime(field("Date"))
        expiry = None
        if suite != "trixie" or b"\nValid-Until:" in contents:
            expiry = parsedate_to_datetime(field("Valid-Until"))
            if expiry <= now or expiry <= published:
                raise ValueError("Debian index expired.")
        if published > now + timedelta(seconds=10):
            raise ValueError("Check local clock.")
        result[suite] = {
            "inReleaseSha256": hashlib.sha256(contents).hexdigest(),
            "published": published.isoformat(),
            "validUntil": expiry.isoformat() if expiry else None,
        }
    return result


def query(packages: dict) -> dict:
    arch = subprocess.check_output(
        ["dpkg", "--print-architecture"], text=True, timeout=5
    ).strip()
    validate(packages, arch)
    for folder in ("empty", "lists/partial", "cache/archives/partial", "logs"):
        (Path("/tmp") / folder).mkdir(parents=True)
    Path("/tmp/official.list").write_text(
        "".join(
            "deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg] "
            f"https://deb.debian.org/{repo} {suite} main\n"
            for suite, repo in SUITES.items()
        )
    )
    config = Path("/tmp/check.conf")
    config.write_text(CONF)
    env = {
        "APT_CONFIG": str(config),
        "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
        "LC_ALL": "C",
    }
    subprocess.run(
        ["apt-get", "--error-on=any", "update"],
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=130,
    )
    now = datetime.now(UTC)
    sources = indexes(Path("/tmp/lists"), arch, now)
    data = subprocess.check_output(
        ["apt-cache", "madison", *sorted(packages)], env=env, text=True, timeout=25
    )
    return {
        "architecture": arch,
        "checked": now.isoformat(),
        "indexes": sources,
        "packages": versions(packages, arch, data),
    }


if __name__ == "__main__":
    if os.getuid() != 65534 or not Path("/tmp").is_mount():
        raise SystemExit("Use the disposable checker in check_os_updates.py.")
    print(json.dumps(query(json.load(sys.stdin))))
