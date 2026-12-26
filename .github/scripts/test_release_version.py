# SPDX-License-Identifier: MPL-2.0
from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import release_version as rv


REPO_ROOT = Path(__file__).resolve().parents[2]


class ReleaseVersionTestCase(unittest.TestCase):
    """Run against a copy of the real files, so the patterns are tested on them."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        for relative in {rv.VERSION_FILE, rv.CHANGELOG_FILE, *(field.path for field in rv.FIELDS)}:
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO_ROOT / relative, target)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rv.main(["--root", str(self.root), *args])
        return code, out.getvalue(), err.getvalue()

    def write(self, relative: str, text: str) -> None:
        (self.root / relative).write_text(text, encoding="utf-8")

    def read(self, relative: str) -> str:
        return (self.root / relative).read_text(encoding="utf-8")


class RepositoryTests(unittest.TestCase):
    def test_repository_copies_agree_with_version_file(self) -> None:
        rv.check(REPO_ROOT)


class CheckTests(ReleaseVersionTestCase):
    def test_reports_each_copy_that_drifts(self) -> None:
        self.write(
            "backend/app/__init__.py",
            self.read("backend/app/__init__.py").replace(
                f'__version__ = "{rv.read_version(self.root)}"', '__version__ = "9.9.9"'
            ),
        )
        code, _, err = self.run_cli("check")
        self.assertEqual(code, 1)
        self.assertIn("backend/app/__init__.py:", err)
        self.assertIn("'9.9.9'", err)

    def test_reports_a_copy_that_can_no_longer_be_found(self) -> None:
        self.write("desktop/macos/Info.plist", "<plist></plist>\n")
        code, _, err = self.run_cli("check")
        self.assertEqual(code, 1)
        self.assertIn("desktop/macos/Info.plist: expected 1 macOS short version entry, found 0", err)

    def test_rejects_a_malformed_version_file(self) -> None:
        for text in ("1.0\n", "v1.0.0\n", "1.0.0", "1.0.0\n\n", "01.0.0\n", "1.0.0-beta\n"):
            with self.subTest(text=text):
                self.write(rv.VERSION_FILE, text)
                self.assertEqual(self.run_cli("check")[0], 1)

    def test_tag_must_name_the_version(self) -> None:
        version = rv.read_version(self.root)
        self.assertEqual(self.run_cli("check", "--tag", f"v{version}")[0], 0)
        for tag in (version, f"v{version}.1", "v0.0.1"):
            with self.subTest(tag=tag):
                code, _, err = self.run_cli("check", "--tag", tag)
                self.assertEqual(code, 1)
                self.assertIn("does not match VERSION", err)


class SetTests(ReleaseVersionTestCase):
    def test_rewrites_every_copy(self) -> None:
        code, out, err = self.run_cli("set", "2.3.4")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("backend/app/__init__.py", out)
        self.assertEqual(self.read(rv.VERSION_FILE), "2.3.4\n")
        self.assertEqual(rv.check_fields(self.root, "2.3.4"), [])
        package = json.loads(self.read("frontend/package.json"))
        lock = json.loads(self.read("frontend/package-lock.json"))
        self.assertEqual(package["version"], "2.3.4")
        self.assertEqual(lock["version"], "2.3.4")
        self.assertEqual(lock["packages"][""]["version"], "2.3.4")
        self.assertEqual(
            self.read("kubernetes/overlays/production/kustomization.yaml").count('newTag: "2.3.4"'), 2
        )

    def test_release_moves_all_dataspace_processes_with_the_api(self) -> None:
        for version in ("2.0.0-rc.2", "2.0.0"):
            self.assertEqual(self.run_cli("set", version)[0], 0)
            for name, count in (("worker", 2), ("beat", 1)):
                manifest = f"kubernetes/base/dataspace/{name}-deployment.yaml"
                tag = "image: registry.example.com/submodel-editor-backend:" + version
                self.assertEqual(self.read(manifest).count(tag + "\n"), count)
                self.write(manifest, self.read(manifest).replace(tag, tag + "-stale", 1))
                code, _, error = self.run_cli("check")
                self.assertEqual(code, 1)
                self.assertIn(manifest, error)
                self.assertEqual(self.run_cli("set", version)[0], 0)

    def test_release_candidate_keeps_the_numeric_bundle_version(self) -> None:
        self.assertEqual(self.run_cli("set", "2.0.0-rc.1")[0], 0)
        self.assertIn("<string>2.0.0</string>", self.read("desktop/macos/Info.plist"))
        self.assertIn('version = "2.0.0-rc.1"', self.read("backend/pyproject.toml"))
        self.assertTrue(rv.is_prerelease("2.0.0-rc.1"))
        self.assertFalse(rv.is_prerelease("2.0.0"))

    def test_changes_nothing_else(self) -> None:
        before = {path: self.read(path) for path in {field.path for field in rv.FIELDS}}
        version = rv.read_version(self.root)
        self.run_cli("set", "7.0.0")
        self.run_cli("set", version)
        for path, text in before.items():
            with self.subTest(path=path):
                self.assertEqual(self.read(path), text)

    def test_refuses_an_invalid_version_without_writing(self) -> None:
        before = self.read(rv.VERSION_FILE)
        code, _, err = self.run_cli("set", "2.0")
        self.assertEqual(code, 1)
        self.assertIn("not a release version", err)
        self.assertEqual(self.read(rv.VERSION_FILE), before)

    def test_refuses_when_a_copy_cannot_be_found(self) -> None:
        self.write("backend/pyproject.toml", "[project]\n")
        before = self.read("backend/app/__init__.py")
        self.assertEqual(self.run_cli("set", "2.0.0")[0], 1)
        self.assertEqual(self.read("backend/app/__init__.py"), before)


class ChangelogTests(ReleaseVersionTestCase):
    CHANGELOG = (
        "# Changelog\n\n## [Unreleased]\n\n### Added\n- Next thing\n\n"
        "## [2.0.0] - 2027-02-01\n\n### Added\n- Battery passport\n\n"
        "## [1.0.0] - 2025-01-27\n\n### Added\n- First release\n"
    )

    def test_notes_print_only_the_current_section(self) -> None:
        self.write(rv.CHANGELOG_FILE, self.CHANGELOG)
        self.run_cli("set", "2.0.0")
        code, out, _ = self.run_cli("notes")
        self.assertEqual(code, 0)
        self.assertEqual(out, "### Added\n- Battery passport\n")

    def test_tag_needs_a_dated_section(self) -> None:
        self.run_cli("set", "3.0.0")
        cases = {
            self.CHANGELOG: "has no section",
            self.CHANGELOG.replace("## [Unreleased]", "## [3.0.0]"): "needs a release date",
            self.CHANGELOG.replace("## [Unreleased]", "## [3.0.0] - 2027-13-01"): "is not a YYYY-MM-DD date",
            self.CHANGELOG.replace(
                "## [Unreleased]\n\n### Added\n- Next thing", "## [3.0.0] - 2027-03-01"
            ): "is empty",
        }
        for text, message in cases.items():
            with self.subTest(message=message):
                self.write(rv.CHANGELOG_FILE, text)
                code, _, err = self.run_cli("check", "--tag", "v3.0.0")
                self.assertEqual(code, 1)
                self.assertIn(message, err)

    def test_duplicate_release_notes_and_unicode_digits_are_refused(self):
        version = rv.read_version(self.root)
        self.write(rv.CHANGELOG_FILE, (f"## [{version}] - 2026-01-01\n\nNotes.\n\n") * 2)
        with self.assertRaisesRegex(rv.VersionError, "duplicate"):
            rv.check(self.root, f"v{version}")
        with self.assertRaises(rv.VersionError):
            rv.parse_version("1.0.1٠")


if __name__ == "__main__":
    unittest.main()
