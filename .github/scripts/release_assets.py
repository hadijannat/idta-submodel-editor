#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Match a remote draft or immutable publication against the already verified files.

Read-only. The publisher separately changes only the checked numeric draft ID.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

from release_guard import check_tag, release_for_tag
from release_version import VersionError, is_prerelease
from verify_release import BUNDLE, SUMS, assets, check_directory, identity


def compare(directory: Path, tag: str, commit: str, published: int | None) -> int:
    identity(tag, commit)
    version = tag[1:]
    check_directory(directory, version)
    check_tag(tag, commit)
    record = release_for_tag(tag)
    if (
        not record
        or type(record["id"]) is not int
        or record["id"] <= 0
        or record["tag_name"] != tag
        or record["draft"] is not (published is None)
        or record["prerelease"] is not is_prerelease(version)
    ):
        raise ValueError("missing or unexpected release state")
    if published is not None and (
        record["id"] != published or record.get("immutable") is not True
    ):
        raise ValueError("the checked draft was not published as an immutable release")

    expected = assets(version) | {SUMS, BUNDLE}
    remote = record["assets"]
    if (
        not isinstance(remote, list)
        or len(remote) != len(expected)
        or {row["name"] for row in remote} != expected
    ):
        raise ValueError("uploaded asset list differs from the verified files")
    by_name = {row["name"]: row for row in remote}
    for name in sorted(expected):
        item = by_name[name]
        with (directory / name).open("rb") as source:
            size = source.seek(0, 2)
            source.seek(0)
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if (
            item["state"] != "uploaded"
            or type(item["size"]) is not int
            or item["size"] != size
            or not size
            or item.get("digest") != "sha256:" + digest
        ):
            raise ValueError(f"GitHub has no matching upload for {name}")
    return record["id"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--commit", required=True)
    state = parser.add_mutually_exclusive_group(required=True)
    state.add_argument("--draft", action="store_true")
    state.add_argument("--published", type=int, metavar="CHECKED_DRAFT_ID")
    args = parser.parse_args()
    try:
        # The sole output is a positive integer. No remote text goes to the shell.
        print(compare(args.directory, args.tag, args.commit, args.published))
        return 0
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        VersionError,
        subprocess.SubprocessError,
    ):
        print(
            "Release asset check failed. Stop distribution and inspect the draft or publication.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
