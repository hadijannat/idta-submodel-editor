#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Keep the release version in one place.

``VERSION`` at the repository root is the only version a person edits. Every
other file that states the application's version is derived from it:

    python3 .github/scripts/release_version.py set 1.1.0   # rewrite all copies
    python3 .github/scripts/release_version.py check       # CI: copies agree
    python3 .github/scripts/release_version.py check --tag v1.1.0
                                                           # release: tag and changelog
    python3 .github/scripts/release_version.py notes       # changelog section

Versions are ``MAJOR.MINOR.PATCH`` with an optional ``-rc.N`` suffix. The
macOS bundle carries only ``MAJOR.MINOR.PATCH`` because Apple's short version
string allows nothing else.

Only the standard library is used, so the check runs on a bare runner.
"""

from __future__ import annotations

import argparse
import datetime
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
VERSION_FILE = "VERSION"
CHANGELOG_FILE = "CHANGELOG.md"

VERSION_PATTERN = re.compile(
    r"(?P<core>(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))(?:-rc\.(?:0|[1-9][0-9]*))?"
)
CHANGELOG_HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\](?: - (?P<date>\S+))?[ \t]*$", re.MULTILINE)


class VersionError(Exception):
    """Raised when a version, tag or changelog does not meet the release rules."""


def parse_version(text: str) -> re.Match[str]:
    match = VERSION_PATTERN.fullmatch(text)
    if match is None:
        raise VersionError(
            f"{text!r} is not a release version: use MAJOR.MINOR.PATCH or MAJOR.MINOR.PATCH-rc.N"
        )
    return match


def is_prerelease(version: str) -> bool:
    return "-rc." in parse_version(version).group(0)


def _full(version: str) -> str:
    return version


def _core(version: str) -> str:
    return parse_version(version).group("core")


@dataclass(frozen=True)
class Field:
    """One place in the repository that repeats the version."""

    path: str
    pattern: re.Pattern[str]
    count: int = 1
    render: Callable[[str], str] = _full
    description: str = ""


def _m(expression: str) -> re.Pattern[str]:
    return re.compile(expression, re.MULTILINE)


FRONTEND_PACKAGE_HEAD = r'\A\{\n  "name": "idta-submodel-editor-frontend",\n  "version": "(?P<v>[^"]+)"'

FIELDS: tuple[Field, ...] = (
    Field("backend/pyproject.toml", _m(r'^version = "(?P<v>[^"]+)"$'), description="project version"),
    Field("backend/app/__init__.py", _m(r'^__version__ = "(?P<v>[^"]+)"$'), description="runtime version"),
    Field("frontend/package.json", _m(FRONTEND_PACKAGE_HEAD), description="package version"),
    Field("frontend/package-lock.json", _m(FRONTEND_PACKAGE_HEAD), description="lockfile version"),
    Field(
        "frontend/package-lock.json",
        _m(r'^    "": \{\n      "name": "idta-submodel-editor-frontend",\n      "version": "(?P<v>[^"]+)"'),
        description="lockfile root package version",
    ),
    Field(
        "desktop/macos/Info.plist",
        _m(r"<key>CFBundleShortVersionString</key><string>(?P<v>[^<]+)</string>"),
        render=_core,
        description="macOS short version",
    ),
    Field(
        "kubernetes/base/backend-deployment.yaml",
        _m(r"^\s+image: registry\.example\.com/submodel-editor-backend:(?P<v>\S+)$"),
        description="backend image tag",
    ),
    Field(
        "kubernetes/base/dataspace/worker-deployment.yaml",
        _m(r"^\s+image: registry\.example\.com/submodel-editor-backend:(?P<v>\S+)$"),
        count=2,
        description="dataspace initialization and worker image tags",
    ),
    Field(
        "kubernetes/base/dataspace/beat-deployment.yaml",
        _m(r"^\s+image: registry\.example\.com/submodel-editor-backend:(?P<v>\S+)$"),
        description="dataspace scheduler image tag",
    ),
    Field(
        "kubernetes/base/frontend-deployment.yaml",
        _m(r"^\s+image: registry\.example\.com/submodel-editor-frontend:(?P<v>\S+)$"),
        description="frontend image tag",
    ),
    Field(
        "kubernetes/overlays/production/kustomization.yaml",
        _m(
            r'^  - name: registry\.example\.com/submodel-editor-(?:backend|frontend)\n    newTag: "(?P<v>[^"]+)"$'
        ),
        count=2,
        description="production image tags",
    ),
)


def read_version(root: Path) -> str:
    path = root / VERSION_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise VersionError(f"{VERSION_FILE} is missing") from exc
    if text != text.strip() + "\n":
        raise VersionError(f"{VERSION_FILE} must hold one line with the version and a final newline")
    version = text.strip()
    parse_version(version)
    return version


def _line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def check_fields(root: Path, version: str, *, structure_only: bool = False) -> list[str]:
    """Return one message per copy that is missing or disagrees with ``version``.

    With ``structure_only`` only missing files and unexpected entry counts are
    reported, which is what must hold before the copies can be rewritten.
    """
    problems: list[str] = []
    for field in FIELDS:
        path = root / field.path
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            problems.append(f"{field.path}: file is missing ({field.description})")
            continue
        matches = list(field.pattern.finditer(text))
        if len(matches) != field.count:
            problems.append(
                f"{field.path}: expected {field.count} {field.description} entr"
                f"{'y' if field.count == 1 else 'ies'}, found {len(matches)}"
            )
            continue
        if structure_only:
            continue
        expected = field.render(version)
        for match in matches:
            if match.group("v") != expected:
                problems.append(
                    f"{field.path}:{_line(text, match.start('v'))}: {field.description} is "
                    f"{match.group('v')!r}, VERSION requires {expected!r}"
                )
    return problems


def write_fields(root: Path, version: str) -> list[str]:
    """Rewrite every copy to ``version``; return the files that changed."""
    problems = check_fields(root, version, structure_only=True)
    if problems:
        raise VersionError("cannot update the version:\n  " + "\n  ".join(problems))
    changed: list[str] = []
    texts: dict[str, str] = {}
    for field in FIELDS:
        text = texts.get(field.path)
        if text is None:
            text = (root / field.path).read_text(encoding="utf-8")
        rendered = field.render(version)
        for match in reversed(list(field.pattern.finditer(text))):
            text = text[: match.start("v")] + rendered + text[match.end("v") :]
        texts[field.path] = text
    for relative, text in texts.items():
        path = root / relative
        if path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
            changed.append(relative)
    return changed


def changelog_section(root: Path, version: str) -> tuple[str, str]:
    """Return the release date and body of ``## [version] - date`` in the changelog."""
    text = (root / CHANGELOG_FILE).read_text(encoding="utf-8")
    headings = list(CHANGELOG_HEADING.finditer(text))
    if sum(h.group("version") == version for h in headings) > 1:
        raise VersionError(f"{CHANGELOG_FILE}: duplicate release sections for {version}")
    for index, heading in enumerate(headings):
        if heading.group("version") != version:
            continue
        date = heading.group("date")
        if date is None:
            raise VersionError(
                f"{CHANGELOG_FILE}: '## [{version}]' needs a release date: '## [{version}] - YYYY-MM-DD'"
            )
        try:
            datetime.date.fromisoformat(date)
        except ValueError as exc:
            raise VersionError(
                f"{CHANGELOG_FILE}: '{date}' in '## [{version}]' is not a YYYY-MM-DD date"
            ) from exc
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[heading.end() : end].strip()
        if not body:
            raise VersionError(f"{CHANGELOG_FILE}: the section for {version} is empty")
        return date, body
    raise VersionError(
        f"{CHANGELOG_FILE} has no section '## [{version}] - YYYY-MM-DD'; "
        "move the released entries out of [Unreleased] first"
    )


def check(root: Path, tag: str | None = None) -> str:
    version = read_version(root)
    problems = check_fields(root, version)
    if tag is not None:
        if tag != f"v{version}":
            problems.append(f"tag {tag!r} does not match VERSION {version!r}: expected 'v{version}'")
        try:
            changelog_section(root, version)
        except VersionError as exc:
            problems.append(str(exc))
    if problems:
        raise VersionError("release version check failed:\n  " + "\n  ".join(problems))
    return version


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check", help="verify that every copy matches VERSION")
    check_parser.add_argument("--tag", help="also require this git tag and a dated changelog section")
    set_parser = commands.add_parser("set", help="write a new version to VERSION and every copy")
    set_parser.add_argument("version")
    commands.add_parser("notes", help="print the changelog section of the current version")
    args = parser.parse_args(argv)
    root: Path = args.root

    try:
        if args.command == "check":
            version = check(root, args.tag)
            print(
                f"version {version}: {sum(field.count for field in FIELDS)} copies agree"
                + (f", tag {args.tag} and changelog match" if args.tag else "")
            )
        elif args.command == "set":
            parse_version(args.version)
            changed = write_fields(root, args.version)
            (root / VERSION_FILE).write_text(args.version + "\n", encoding="utf-8")
            check(root)
            print(f"version {args.version}: updated VERSION" + "".join(f", {path}" for path in changed))
        elif args.command == "notes":
            _, body = changelog_section(root, read_version(root))
            print(body)
    except VersionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
