# SPDX-License-Identifier: MPL-2.0
"""Check the read-only, local Docker installation review without a daemon."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import candidate
import review_install as install

VERSION = "1.1.0-rc.2"
COMMIT = "d" * 40
INDEX = "sha256:" + "1" * 64
MANIFEST = "sha256:" + "2" * 64
IDS = ("a" * 64, "b" * 64)
BASE = (Path("signed"), VERSION, COMMIT, "linux/arm64", Path("trusted"), "lab-test")
FORMAT = "application/vnd.oci.image."
RECEIPT = {
    "version": VERSION,
    "commit": COMMIT,
    "platform": "linux/arm64",
    "indexDigest": INDEX,
    "imageManifest": MANIFEST,
}
START = {
    "user": "10001:10001",
    "directory": "/srv",
    "command": ["uvicorn", "app.studio_web:create_application", "--factory"],
    "entrypoint": None,
}
IMAGE = {
    **START,
    "id": INDEX,
    "digest": INDEX,
    "media": FORMAT + "index.v1+json",
    "os": "linux",
    "arch": "arm64",
    "revision": COMMIT,
    "version": VERSION,
}
PLATFORM = {
    **IMAGE,
    "id": MANIFEST,
    "digest": MANIFEST,
    "media": FORMAT + "manifest.v1+json",
}
WORKER = {
    **START,
    "image": INDEX,
    "reference": INDEX,
    "manifest": MANIFEST,
    "status": "running",
    "readOnly": True,
    "privileged": False,
    "add": None,
    "drop": ["ALL"],
    "options": ["no-new-privileges"],
}


class InstallationTest(unittest.TestCase):
    def setUp(self):
        self.inspections = [
            IMAGE.copy(),
            PLATFORM.copy(),
            *[dict(WORKER, id=value) for value in IDS],
        ]
        self.calls = []
        self.signed = self.enterContext(
            patch.object(candidate, "verify", return_value=RECEIPT.copy())
        )
        self.run = self.enterContext(
            patch.object(subprocess, "run", side_effect=self.inspect)
        )

    def inspect(self, args, **kwargs):
        self.assertIn(
            args[:3],
            (["docker", "image", "inspect"], ["docker", "container", "inspect"]),
        )
        self.assertTrue(kwargs["check"])
        self.assertTrue(kwargs["capture_output"])
        self.assertLessEqual(kwargs["timeout"], 30)
        self.assertFalse(kwargs.get("shell"))
        template = args[args.index("--format") + 1]
        self.assertNotIn(".Env", template)
        self.assertNotIn(".Mounts", template)
        self.assertNotIn("json .}}", template)
        record = self.inspections[len(self.calls)]
        self.calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(record).encode())

    def review(self, workers=IDS):
        return install.review(*BASE, worker=workers)

    def test_check_pinned_index_and_its_platform_even_for_an_image_only(self):
        result = self.review(())
        self.assertEqual(result["checkedWorkers"], 0)
        self.assertEqual(result["scope"], "image")
        self.assertFalse(result["releaseApproved"])
        self.assertEqual(result["indexDigest"], INDEX)
        self.assertEqual(result["imageManifest"], MANIFEST)
        self.assertEqual([cmd[-1] for cmd in self.calls], [INDEX, INDEX])
        self.assertNotIn("--platform", self.calls[0])
        self.assertEqual(self.calls[1][self.calls[1].index("--platform") + 1], BASE[3])
        self.assertEqual(self.signed.call_count, 2)

    def test_named_workers_only_and_no_identifiers_in_report(self):
        result = self.review()
        self.assertEqual(result["checkedWorkers"], 2)
        self.assertEqual(result["scope"], "image-and-workers")
        self.assertFalse(result["releaseApproved"])
        self.assertEqual([cmd[-1] for cmd in self.calls], [INDEX, INDEX, *IDS])
        for private in [*IDS, BASE[5], "uvicorn", "/srv"]:
            self.assertNotIn(private, json.dumps(result))

    def test_no_docker_before_verification_or_on_untrusted_approval(self):
        self.signed.side_effect = ValueError("unapproved")
        with self.assertRaises(ValueError):
            self.review()
        self.run.assert_not_called()

    def test_unavailable_information_or_rewritten_output_fails_closed(self):
        for raw in (b"{}", b"[]", b"invalid", b'{"a":1,"a":2}', b"x" * 70000):
            with self.subTest(raw=raw[:12]):
                self.run.side_effect = None
                self.run.return_value = subprocess.CompletedProcess([], 0, stdout=raw)
                with self.assertRaises(ValueError):
                    self.review()

    def test_no_names_short_ids_duplicates_or_unbounded_lists(self):
        for workers in (
            ("current",),
            ("--format",),
            (IDS[0][:12],),
            (IDS[0],) * 2,
            (IDS[0].upper(),),
            tuple(f"{i:064x}" for i in range(33)),
        ):
            with self.subTest(count=len(workers)), self.assertRaises(ValueError):
                self.review(workers)
        self.run.assert_not_called()

    def test_wrong_platform_manifest_identity_user_and_version_are_refused(self):
        changes = {
            "id": "sha256:" + "f" * 64,
            "digest": "other",
            "media": "image",
            "os": "other",
            "arch": "amd64",
            "version": "1.2.3",
            "revision": "a" * 40,
            "user": "0",
            "directory": "/different",
            "entrypoint": ["extra"],
            "command": ["different"],
        }
        for pos, original in enumerate((IMAGE, PLATFORM)):
            for name, value in changes.items():
                with (
                    self.subTest(position=pos, name=name),
                    self.assertRaises(ValueError),
                ):
                    self.calls.clear()
                    self.inspections[pos] = {**original, name: value}
                    self.review()
            self.inspections[pos] = original

    def test_missing_control_or_different_running_worker_is_refused(self):
        for name, value in {
            "id": IDS[0],
            "image": MANIFEST,
            "reference": "local:tag",
            "manifest": INDEX,
            "status": "restarting",
            "user": "0:0",
            "directory": "/other",
            "entrypoint": ["different"],
            "command": [],
            "readOnly": False,
            "privileged": True,
            "add": ["SYS_ADMIN"],
            "drop": [],
            "options": [],
        }.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.calls.clear()
                self.inspections[3] = {**WORKER, "id": IDS[1], name: value}
                self.review()

    def test_unexpected_post_review_receipt_is_refused(self):
        self.signed.side_effect = [RECEIPT, {**RECEIPT, "commit": "f" * 40}]
        with self.assertRaises(ValueError):
            self.review()

    def test_cli_errors_do_not_print_local_service_responses(self):
        args = [
            "review_install.py",
            "private-path",
            "--version",
            VERSION,
            "--commit",
            COMMIT,
            "--platform",
            BASE[3],
            "--identity",
            BASE[5],
            "--signers",
            "policy",
            "--worker",
            IDS[0],
        ]
        self.run.side_effect = subprocess.CalledProcessError(
            1, ["private"], stderr=b"private"
        )
        out = io.StringIO()
        with (
            patch.object(sys, "argv", args),
            redirect_stderr(out),
            redirect_stdout(out),
        ):
            self.assertEqual(install.main(), 2)
        self.assertNotIn("private", out.getvalue())
        self.assertNotIn(IDS[0], out.getvalue())


class SourceFailureTest(unittest.TestCase):
    def test_missing_trusted_revision_does_not_forward_git_diagnostics(self):
        # A child process captures diagnostics written directly by git, including
        # messages that bypass Python's redirect_stderr.
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(
                ["git", "init", "-q", repo], capture_output=True, check=True, timeout=15
            )
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    """
from pathlib import Path
import subprocess
import sys
import contents
try:
    contents.sources(Path('absent.tar.gz'), Path(sys.argv[1]), sys.argv[2], sys.argv[3])
except subprocess.CalledProcessError:
    sys.exit(2)
""",
                    repo,
                    COMMIT,
                    VERSION,
                ],
                cwd=Path(__file__).parent,
                check=False,
                capture_output=True,
                timeout=20,
            )
        self.assertEqual(result.returncode, 2)
        self.assertEqual((result.stdout, result.stderr), (b"", b""))


class LocalReferenceTest(unittest.TestCase):
    def test_rehearsals_of_one_revision_use_one_name_per_platform(self):
        with (
            patch.object(candidate, "_run", return_value="0"),
            patch.object(subprocess, "run") as run,
        ):
            tags = []
            for platform in candidate.PLATFORMS:
                candidate._build(
                    candidate.ROOT, Path("build"), VERSION, COMMIT, platform
                )
                command = run.call_args.args[0]
                self.assertEqual(command[:3], ["docker", "buildx", "build"])
                self.assertNotIn("--load", command)
                self.assertNotIn("--push", command)
                tag = command[command.index("-t") + 1]
                self.assertIn(VERSION, tag)
                self.assertIn(COMMIT[:12], tag)
                tags.append(tag)
            self.assertEqual(len(tags), len(set(tags)))
