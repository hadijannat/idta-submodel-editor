# SPDX-License-Identifier: MPL-2.0
"""Release metadata and retained notices for first-party editor code."""

import hashlib
import json
import re
import tomllib
from pathlib import Path
from xml.etree import ElementTree

import yaml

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
    citation = yaml.safe_load((ROOT / "CITATION.cff").read_text())
    assert manifest["license"] == lock["packages"][""]["license"] == "MPL-2.0"
    assert project["license"] == citation["license"] == "MPL-2.0"
    assert app.openapi()["info"]["license"]["identifier"] == "MPL-2.0"
    # The current citation must not relabel the MIT archive.
    assert citation.get("version") != "1.0.0"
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
    guide = (ROOT / "CONTRIBUTING.md").read_text()
    terms = guide.split("## License\n", 1)[1].strip().split("\n\n", 1)[0]
    assert (
        "provide your contribution under the [Mozilla Public License 2.0](LICENSE.txt)"
        in " ".join(terms.split())
    )
    assert "MIT" not in terms


def test_editor_headers_do_not_conflict_with_the_project_licence():
    # Only the first-party headers in this transition. Separately licensed
    # files added elsewhere must keep their own terms.
    transitioned = (
        "backend/app/main.py",
        "backend/app/services/hydrator.py",
        "backend/app/services/parser.py",
        "backend/app/services/tools/base.py",
        "backend/app/services/tools/registry.py",
        "backend/app/utils/semantic_index.py",
        "backend/tests/test_metadata_preservation.py",
        "backend/tests/test_project_licensing.py",
        "backend/tests/test_semantic_index.py",
        "frontend/e2e/suites/suite-11-supplier-studio/licensing.spec.ts",
        "frontend/src/App.tsx",
        "frontend/src/components/TemplateSelector/VersionPicker.tsx",
        "frontend/src/hooks/__tests__/pending.ts",
        "frontend/src/hooks/useTemplateSelection.ts",
        "frontend/src/main.tsx",
        "frontend/src/tools/index.ts",
    )
    header = re.compile(r"^(?:#|//) SPDX-License-Identifier: (.+)$", re.MULTILINE)
    for name in transitioned:
        with (ROOT / name).open(encoding="utf-8") as file:
            assert header.findall(file.read(320)) == ["MPL-2.0"], name
