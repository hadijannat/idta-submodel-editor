# SPDX-License-Identifier: MPL-2.0
"""A mismatched upload must prevent publication, including the detached signature."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import release_assets as upload
import release_guard as guard
from verify_release import BUNDLE, SUMS, assets

TAG = "v1.2.3-rc.4"
COMMIT = "a" * 40


class UploadTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.draft = {
            "id": 77,
            "draft": True,
            "tag_name": TAG,
            "immutable": False,
            "prerelease": True,
            "assets": [],
        }
        for name in sorted(assets(TAG[1:]) | {SUMS, BUNDLE}):
            content = b"test-" + name.encode("ascii")
            (self.directory / name).write_bytes(content)
            self.draft["assets"].append(
                {
                    "name": name,
                    "size": len(content),
                    "state": "uploaded",
                    "digest": "sha256:" + hashlib.sha256(content).hexdigest(),
                }
            )
        self.check = self.enterContext(patch.object(upload, "check_tag"))
        self.fetch = self.enterContext(
            patch.object(upload, "release_for_tag", return_value=self.draft)
        )

    def verify(self, published=None):
        return upload.compare(self.directory, TAG, COMMIT, published)

    def test_only_same_immutable_release_and_same_assets(self):
        self.assertEqual(self.verify(), 77)
        self.check.assert_called_once_with(TAG, COMMIT)
        self.fetch.assert_called_once_with(TAG)
        self.draft.update(draft=False, immutable=True)
        self.draft["assets"].reverse()
        self.assertEqual(self.verify(77), 77)
        with self.assertRaises(ValueError):
            self.verify(78)
        for flag in (False, None, "true", 1):
            self.draft["immutable"] = flag
            with self.assertRaises(ValueError):
                self.verify(77)
        self.draft.pop("immutable")
        with self.assertRaises(ValueError):
            self.verify(77)

    def test_wrong_state_does_not_name_a_draft(self):
        for change in (
            {"id": True},
            {"id": 0},
            {"id": "77"},
            {"draft": False},
            {"draft": 1},
            {"prerelease": False},
            {"tag_name": "v1.2.3"},
        ):
            with patch.dict(self.draft, change), self.assertRaises(ValueError):
                self.verify()
        self.fetch.return_value = None
        with self.assertRaises(ValueError):
            self.verify()

    def test_every_remote_file_and_every_local_byte_must_match(self):
        files = self.draft["assets"]
        self.assertEqual(len(files), 8)
        for row in files:
            for field, value in (
                ("state", "new"),
                ("digest", None),
                ("size", row["size"] + 1),
                ("digest", "sha256:" + "0" * 64),
            ):
                with (
                    self.subTest(asset=row["name"], field=field),
                    patch.dict(row, {field: value}),
                    self.assertRaises(ValueError),
                ):
                    self.verify()
        for changed in (files[1:], files + files[:1], files[1:] + files[1:2]):
            with patch.dict(self.draft, assets=changed), self.assertRaises(ValueError):
                self.verify()
        sig = self.directory / BUNDLE
        before = sig.read_bytes()
        sig.write_bytes(before[::-1])
        with self.assertRaises(ValueError):
            self.verify()

    def test_ambiguous_draft_or_tag_is_refused(self):
        with (
            patch.object(guard, "api", return_value=[[self.draft], [self.draft]]),
            self.assertRaises(ValueError),
        ):
            guard.release_for_tag(TAG)
        self.check.side_effect = ValueError("tag moved")
        with self.assertRaises(ValueError):
            self.verify()
        self.fetch.assert_not_called()
