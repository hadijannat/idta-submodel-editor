# SPDX-License-Identifier: MPL-2.0
"""Keep the release path pinned and verification ahead of publication."""

import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / "workflows"


class WorkflowTests(unittest.TestCase):
    def test_external_actions_are_commit_pinned(self):
        for path in WORKFLOWS.glob("*.y*ml"):
            for action in re.findall(r"^\s*(?:-\s*)?uses:\s+([^\s#]+)", path.read_text(), re.MULTILINE):
                if not action.startswith("./"):
                    with self.subTest(path=path.name, action=action):
                        self.assertRegex(action, r"^[^@]+@[a-f0-9]{40}$")

    def test_release_steps_are_ordered(self):
        text = (WORKFLOWS / "release.yml").read_text()
        self.assertIn("github.event.created && !github.event.deleted", text)
        self.assertIn("push-by-digest=true", text)
        self.assertNotIn("--ignore-missing", text)
        self.assertNotIn("--insecure", text)
        self.assertNotIn("--tag ", text.split("  images:\n")[1].split("  bundle:\n")[0])
        bundle, publish = text.split("  bundle:\n")[1].split("  publish:\n")
        self.assertLess(bundle.index("collect_release.py"), bundle.index("cosign sign-blob"))
        self.assertIn("contents: read", bundle)
        self.assertNotIn("id-token: write", publish)
        self.assertIn("needs.bundle.outputs.artifact_name", publish)
        self.assertLess(publish.index("verify_release.py dist"), publish.index("release_guard.py --promote"))
        self.assertLess(publish.index("release_guard.py --promote"), publish.index("gh release create"))
        self.assertIn("--verify-tag", publish)
        self.assertIn("--prerelease", publish)
        self.assertIn('"${flags[@]}"', publish)

    def test_only_the_verified_draft_can_be_published(self):
        publish = (WORKFLOWS / "release.yml").read_text().split("  publish:\n")[1]
        steps = [
            "flags=(--verify-tag --draft)",
            'gh release create "$TAG" dist/*',
            'release_id=$(python3 .github/scripts/release_assets.py dist --draft',
            '[[ "$release_id" =~ ^[1-9][0-9]*$ ]]',
            'gh api --method PATCH "repos/$GITHUB_REPOSITORY/releases/$release_id" -F draft=false --silent',
            'release_assets.py dist --published "$release_id"',
        ]
        positions = [publish.index(step) for step in steps]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("release_policy.py", publish)
        self.assertEqual(publish.count("draft=false"), 1)
