# SPDX-License-Identifier: MPL-2.0
"""Check the upstream tag, release and registry before publishing."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from release_evidence import COMPONENTS, IMAGE_PREFIX, REPOSITORY, digest
from release_version import REPO_ROOT, VersionError, check


def output(*args: str) -> str:
    return subprocess.check_output(args, text=True, timeout=180).strip()


def api(path: str, *flags: str):
    return json.loads(output("gh", "api", *flags, f"repos/{REPOSITORY}/{path}"))


def check_tag(tag: str, commit: str) -> None:
    ref = api(f"git/ref/tags/{tag}")
    if ref["ref"] != f"refs/tags/{tag}":
        raise ValueError("remote tag name differs")
    obj = ref["object"]
    # git/ref returns the tag object's SHA for annotated tags.
    for depth in range(11):
        if obj["type"] == "commit" and obj["sha"] == commit:
            break
        if obj["type"] != "tag" or not re.fullmatch("[0-9a-f]{40}", obj["sha"]):
            raise ValueError("remote tag does not point to the checked-out commit")
        if depth == 10:
            raise ValueError("too many nested annotated tags")
        obj = api(f"git/tags/{obj['sha']}")["object"]



def release_for_tag(tag: str) -> dict | None:
    # A failed lookup is never permission to publish. The final job has
    # contents:write, so this check includes drafts visible to that token.
    pages = api("releases?per_page=100", "--paginate", "--slurp")
    if not isinstance(pages, list) or not pages or not all(isinstance(p, list) for p in pages):
        raise ValueError("expected release pages from GitHub")
    matches = []
    for page in pages:
        for release in page:
            if not isinstance(release["tag_name"], str) or not release["tag_name"]:
                raise ValueError("invalid GitHub release")
            if release["tag_name"] == tag:
                matches.append(release)
    if len(matches) > 1:
        raise ValueError("ambiguous draft or published release")
    return matches[0] if matches else None


def check_remote(tag: str, commit: str) -> None:
    check_tag(tag, commit)
    if release_for_tag(tag) is not None:
        raise ValueError(f"a draft or published release already exists for {tag}")


def check_authority() -> str:
    tag, commit = os.environ["GITHUB_REF_NAME"], os.environ["GITHUB_SHA"]
    if os.environ.get("GITHUB_REF_PROTECTED") != "true" or os.environ.get("GITHUB_EVENT_NAME") != "push":
        raise ValueError("publication requires a protected release tag push")
    if (
        os.environ["GITHUB_REPOSITORY"] != REPOSITORY
        or os.environ["GITHUB_REF"] != f"refs/tags/{tag}"
        or not re.fullmatch("[0-9a-f]{40}", commit)
        or output("git", "rev-parse", "HEAD") != commit
    ):
        raise ValueError("expected an upstream tag push at the checked-out commit")
    version = check(REPO_ROOT, tag)
    subprocess.run(["git", "merge-base", "--is-ancestor", commit, "origin/main"], check=True)
    check_remote(tag, commit)
    return version


def promote(version: str) -> None:
    refs = {f"{IMAGE_PREFIX}-{c}": digest(os.environ[f"{c.upper()}_DIGEST"]) for c in COMPONENTS}
    if Path("dist/images.txt").read_text(encoding="ascii").splitlines() != [
        f"{repo}@{sha}" for repo, sha in refs.items()
    ]:
        raise ValueError("the verified image list differs from the proposed tag targets")
    # Check both destinations before writing either one. Never repair a
    # partial release by replacing an existing version.
    missing = []
    for repo, sha in refs.items():
        if version not in output("crane", "ls", repo).splitlines():
            missing.append(repo)
        elif output("crane", "digest", f"{repo}:{version}") != sha:
            raise ValueError(f"{repo}:{version} already exists with a different digest")
    for repo in missing:
        subprocess.run(
            ["crane", "copy", "--no-clobber", f"{repo}@{refs[repo]}", f"{repo}:{version}"], check=True
        )
    for repo, sha in refs.items():
        dest = f"{repo}:{version}"
        if output("crane", "digest", dest) != sha:
            raise ValueError(f"registry returned a different digest for {dest}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--promote", action="store_true", help="assign version tags after verification")
    args = parser.parse_args()
    try:
        version = check_authority()
        if args.promote:
            promote(version)
            check_remote(os.environ["GITHUB_REF_NAME"], os.environ["GITHUB_SHA"])
    except (OSError, KeyError, TypeError, ValueError, VersionError, subprocess.SubprocessError) as exc:
        print(f"release refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
