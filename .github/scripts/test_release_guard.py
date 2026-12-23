# SPDX-License-Identifier: MPL-2.0
import os
import subprocess
import unittest
from unittest import mock

import release_guard as guard

TAG, C, T = "v1.2.3", "a" * 40, "b" * 40
REF_PATH, TAG_PATH, REL_PATH = f"git/ref/tags/{TAG}", f"git/tags/{T}", "releases?per_page=100"
COMMIT, ANNOTATED = {"type": "commit", "sha": C}, {"type": "tag", "sha": T}


class CheckRemoteTest(unittest.TestCase):
    def run_guard(self, obj, pages=None, fail=None):
        responses = {
            REF_PATH: {"ref": f"refs/tags/{TAG}", "object": obj},
            TAG_PATH: {"object": COMMIT},
            REL_PATH: [[{"tag_name": "v1.0.0"}]] if pages is None else pages,
        }

        def api(path, *flags):
            if path == fail:
                raise subprocess.CalledProcessError(1, ["gh", "api", path])
            return responses[path]

        with mock.patch.object(guard, "api", side_effect=api) as m:
            guard.check_remote(TAG, C)
        return m

    def test_lightweight_tag(self):
        self.assertEqual(self.run_guard(COMMIT).call_count, 2)

    def test_annotated_tag(self):
        m = self.run_guard(ANNOTATED)
        m.assert_any_call(TAG_PATH)
        m.assert_called_with(REL_PATH, "--paginate", "--slurp")

    def test_malformed_release_list(self):
        for pages in ({}, [], [{"tag_name": TAG}], [[{"tag_name": ""}]]):
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                self.run_guard(COMMIT, pages)

    def test_draft_release_exists(self):
        with self.assertRaisesRegex(ValueError, "draft or published"):
            self.run_guard(COMMIT, [[], [{"tag_name": TAG, "draft": True}]])

    def test_mismatched_sha(self):
        with self.assertRaisesRegex(ValueError, "checked-out commit"):
            self.run_guard({"type": "commit", "sha": "c" * 40})

    def test_lookup_failures(self):
        for path in (REF_PATH, TAG_PATH, REL_PATH):
            with self.subTest(path=path), self.assertRaises(subprocess.CalledProcessError):
                self.run_guard(ANNOTATED, fail=path)


class AuthorityTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            mock.patch.dict(
                os.environ,
                {
                    "GITHUB_REF_PROTECTED": "true",
                    "GITHUB_EVENT_NAME": "push",
                    "GITHUB_REF_NAME": TAG,
                    "GITHUB_REF": f"refs/tags/{TAG}",
                    "GITHUB_SHA": C,
                    "GITHUB_REPOSITORY": guard.REPOSITORY,
                },
            )
        )
        self.enterContext(mock.patch.object(guard, "check", return_value=TAG[1:]))
        self.head = self.enterContext(mock.patch.object(guard, "output", return_value=C))
        self.ancestry = self.enterContext(mock.patch.object(guard.subprocess, "run"))
        self.remote = self.enterContext(mock.patch.object(guard, "check_remote"))

    def test_upstream_tag_requires_main_and_remote_check(self):
        self.assertEqual(guard.check_authority(), TAG[1:])
        self.ancestry.assert_called_once_with(
            ["git", "merge-base", "--is-ancestor", C, "origin/main"], check=True
        )
        self.remote.assert_called_once_with(TAG, C)

    def test_off_main_is_rejected(self):
        self.ancestry.side_effect = subprocess.CalledProcessError(1, ["git"])
        with self.assertRaises(subprocess.CalledProcessError):
            guard.check_authority()
        self.remote.assert_not_called()

    def test_unprotected_branch_fork_wrong_event_and_wrong_checkout_stop(self):
        for key, value in {
            "GITHUB_REF_PROTECTED": "false",
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_REF": f"refs/heads/{TAG}",
            "GITHUB_SHA": T,
            "GITHUB_REPOSITORY": "fork/repo",
        }.items():
            with (
                self.subTest(key=key),
                mock.patch.dict(os.environ, {key: value}),
                self.assertRaises(ValueError),
            ):
                guard.check_authority()
        self.remote.assert_not_called()


class PromotionTest(unittest.TestCase):
    def setUp(self):
        self.refs = {
            f"{guard.IMAGE_PREFIX}-{c}": "sha256:" + letter * 64
            for c, letter in zip(guard.COMPONENTS, "ab", strict=True)
        }
        self.enterContext(
            mock.patch.dict(
                os.environ,
                {
                    f"{c.upper()}_DIGEST": sha
                    for c, sha in zip(guard.COMPONENTS, self.refs.values(), strict=True)
                },
            )
        )
        self.assets = self.enterContext(
            mock.patch.object(
                guard.Path, "read_text", return_value="".join(f"{r}@{s}\n" for r, s in self.refs.items())
            )
        )
        self.copy = self.enterContext(mock.patch.object(guard.subprocess, "run"))
        self.output = self.enterContext(mock.patch.object(guard, "output"))
        self.first, self.second = list(self.refs.values())

    def test_partial_retry_never_writes_the_existing_tag(self):
        self.output.side_effect = ["1.2.3", self.first, "", self.first, self.second]
        guard.promote("1.2.3")
        repo = list(self.refs)[1]
        self.copy.assert_called_once_with(
            ["crane", "copy", "--no-clobber", f"{repo}@{self.second}", f"{repo}:1.2.3"], check=True
        )

    def test_same_digest_retry_is_a_no_op(self):
        self.output.side_effect = ["1.2.3", self.first, "1.2.3", self.second, self.first, self.second]
        guard.promote("1.2.3")
        self.copy.assert_not_called()

    def test_conflict_on_second_repo_stops_before_first_write(self):
        self.output.side_effect = ["", "1.2.3", self.first]
        with self.assertRaisesRegex(ValueError, "different digest"):
            guard.promote("1.2.3")
        self.copy.assert_not_called()

    def test_rereads_both_tags_after_writes(self):
        self.output.side_effect = ["", "", self.first, self.first]
        with self.assertRaisesRegex(ValueError, "registry returned"):
            guard.promote("1.2.3")
        self.assertEqual(self.copy.call_count, 2)

    def test_registry_unavailable(self):
        self.output.side_effect = subprocess.CalledProcessError(1, ["crane", "ls"])
        with self.assertRaises(subprocess.CalledProcessError):
            guard.promote("1.2.3")
        self.copy.assert_not_called()

    def test_signed_list_must_match_job_outputs(self):
        self.assets.return_value = "wrong"
        with self.assertRaisesRegex(ValueError, "verified image list"):
            guard.promote("1.2.3")
        self.copy.assert_not_called()
        self.output.assert_not_called()


if __name__ == "__main__":
    unittest.main()
