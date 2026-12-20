# SPDX-License-Identifier: MPL-2.0
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import build

VARS = ("DOCKER_HOST", "BUILDX_BUILDER")


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in VARS}
    env.update(extra)
    return mock.patch.dict(os.environ, env, clear=True)


class BuildTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)
        self.out = self.tmp / "out.id"

    def run_main(self, run):
        argv = ["build.py", str(self.tmp / "co"), str(self.out)]
        with (
            mock.patch("sys.argv", argv),
            mock.patch("build.subprocess.run", run),
            mock.patch(
                "build.subprocess.check_output",
                side_effect=["desktop-linux", build.REVISION],
            ),
        ):
            build.main()

    def test_changed_hash_refuses_unchanged_bytes(self):
        p = self.tmp / "src/AasxCsharpLibrary/AdminShellPackageEnv.cs"
        p.parent.mkdir(parents=True)
        data = b"drifted content\n"
        p.write_bytes(data)
        with self.assertRaises(RuntimeError):
            build.patch(self.tmp)
        self.assertEqual(p.read_bytes(), data)

    def test_env_vars_reject_before_subprocess(self):
        for var in VARS:
            with self.subTest(var=var), clean_env(**{var: "x"}):
                run = mock.Mock()
                with self.assertRaises(SystemExit):
                    self.run_main(run)
                run.assert_not_called()

    def test_non_unix_context_rejects(self):
        run = mock.Mock(return_value=mock.Mock(stdout="tcp://h:2375\n"))
        with clean_env(), self.assertRaises(SystemExit):
            self.run_main(run)
        self.assertEqual(run.call_count, 1)
        self.assertFalse(self.out.exists())

    def test_existing_output_preserved(self):
        self.out.write_text("keep\n")
        run = mock.Mock()
        with clean_env(), self.assertRaises(SystemExit):
            self.run_main(run)
        run.assert_not_called()
        self.assertEqual(self.out.read_text(), "keep\n")

    def test_subprocess_failure_writes_no_id(self):
        run = mock.Mock(
            side_effect=[
                mock.Mock(stdout="unix:///var/run/docker.sock\n"),
                subprocess.CalledProcessError(1, "git"),
            ]
        )
        with clean_env(), self.assertRaises(subprocess.CalledProcessError):
            self.run_main(run)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
