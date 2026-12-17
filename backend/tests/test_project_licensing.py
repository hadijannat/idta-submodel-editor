# SPDX-License-Identifier: MPL-2.0
"""Release metadata and retained notices for first-party editor code."""

import hashlib
import json
import re
import tomllib
from pathlib import Path
from xml.etree import ElementTree

from app.main import app

ROOT = Path(__file__).resolve().parents[2]


def test_current_licence_matches_the_manifests_and_citation():
    assert (
        (ROOT / "LICENSE.txt")
        .read_text()
        .startswith("Mozilla Public License Version 2.0")
    )
    manifest = json.loads((ROOT / "frontend/package.json").read_text())
    lock = json.loads((ROOT / "frontend/package-lock.json").read_text())
    project = tomllib.loads((ROOT / "backend/pyproject.toml").read_text())["project"]
    citation = (ROOT / "CITATION.cff").read_text().splitlines()
    assert manifest["license"] == lock["packages"][""]["license"] == "MPL-2.0"
    assert project["license"] == "MPL-2.0"
    assert [line for line in citation if line.startswith("license:")] == [
        "license: MPL-2.0"
    ]
    assert app.openapi()["info"]["license"]["identifier"] == "MPL-2.0"
    # The current citation must not relabel the MIT archive.
    assert not any(
        re.fullmatch(r"""version:\s*["']?1\.0\.0["']?""", line) for line in citation
    )
    pom = ElementTree.parse(ROOT / "plc4x-bridge/pom.xml")
    assert (
        pom.findtext("./{*}licenses/{*}license/{*}url")
        == "https://mozilla.org/MPL/2.0/"
    )


def test_preserve_original_grant_and_independent_credits():
    previous = (ROOT / "LICENSES/MIT.txt").read_bytes()
    assert hashlib.sha256(previous).hexdigest() == (
        "f7796c6f90557a66c3355d8bc0b3cb39f0bc325d26ef874649ddb6b4e26cc21b"
    )
    web = ROOT / "frontend/public/studio-assets/project-notice.txt"
    for path in [
        web,
        ROOT / "backend/app/NOTICE.txt",
        ROOT / "plc4x-bridge/src/main/resources/META-INF/NOTICE.txt",
    ]:
        notice = path.read_text()
        assert previous.decode() in notice
        assert "https://mozilla.org/MPL/2.0/" in notice
        assert "https://github.com/hadijannat/idta-submodel-editor" in notice
    assert "https://creativecommons.org/licenses/by/4.0/" in web.read_text()
    assert "Inter-LICENSE.txt" in web.read_text()
    assert (web.parent / "Inter-LICENSE.txt").is_file()
    assert "MPL-2.0" in (ROOT / "CONTRIBUTING.md").read_text()


def test_editor_headers_do_not_conflict_with_the_project_licence():
    header = re.compile(r"^(?:#|//) SPDX-License-Identifier: (.+)$", re.MULTILINE)
    for source, extensions in [
        ("backend/app", {".py"}),
        ("backend/tests", {".py"}),
        ("frontend/src", {".ts", ".tsx"}),
    ]:
        for path in (ROOT / source).rglob("*"):
            if path.suffix not in extensions:
                continue
            with path.open(encoding="utf-8") as file:
                match = header.search(file.read(320))
            if match:
                assert match.group(1) == "MPL-2.0", path
