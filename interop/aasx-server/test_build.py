# SPDX-License-Identifier: MPL-2.0
import hashlib
import os
import shutil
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

    def test_build_binds_inspected_context_and_pinned_dirs(self):
        import io
        import tarfile

        dirs = [
            "src/AasxCsharpLibrary",
            "src/AasCore.Aas3_1",
            "src/Contracts",
            "src/AasxServerDB",
        ]
        buf, data = io.BytesIO(), b"db\n"
        with tarfile.open(fileobj=buf, mode="w") as tf:
            info = tarfile.TarInfo("src/AasxServerDB/x.cs")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        digest = "sha256:" + "a" * 64
        calls, seen = [], []

        def run(cmd, **kw):
            calls.append(cmd)
            if "inspect" in cmd:
                return mock.Mock(stdout="unix:///var/run/docker.sock\n")
            if "archive" in cmd:
                return mock.Mock(stdout=buf.getvalue())
            Path(cmd[cmd.index("--iidfile") + 1]).write_text(digest)
            return mock.Mock()

        def stub(root):
            seen.append((root / "src/AasxServerDB/x.cs").read_bytes())

        with (
            clean_env(),
            mock.patch("build.patch", side_effect=stub),
            mock.patch("build.patch_database"),
            mock.patch("build.shutil.copyfile"),
        ):
            self.run_main(run)

        inspect, archive, docker = calls
        self.assertEqual(inspect[3], "desktop-linux")
        self.assertEqual(archive[archive.index(build.REVISION) + 1 :], dirs)
        self.assertEqual(
            (docker[1:3], docker[4:6]),
            (["--context", "desktop-linux"], ["--builder", "desktop-linux"]),
        )
        self.assertEqual(seen, [data])
        self.assertEqual(self.out.read_text(), digest + "\n")

    GOOD = (
        "Local-Patch: AasxServerDB\n"
        "diff --git a/src/AasxServerDB/A.cs b/src/AasxServerDB/A.cs\n"
        "--- a/src/AasxServerDB/A.cs\n"
        "+++ b/src/AasxServerDB/A.cs\n"
        "@@ -1 +1 @@\n-old\n+new\n"
    )

    def db(self, patch=None, digest=None):
        root = self.tmp / "co"
        f = root / "src/AasxServerDB/A.cs"
        f.parent.mkdir(parents=True)
        f.write_bytes(b"old\n")
        if patch is not None:
            (self.tmp / "patches").mkdir()
            (self.tmp / "patches/0001.patch").write_bytes(patch.encode())
        fake = {"A.cs": digest or hashlib.sha256(b"old\n").hexdigest()}
        for p in (
            mock.patch.object(build, "__file__", str(self.tmp / "build.py")),
            mock.patch.object(build, "DB_SHA256", fake),
        ):
            p.start()
            self.addCleanup(p.stop)
        return root, f

    def test_patch_db_hash_drift(self):
        root, _ = self.db(self.GOOD, "0" * 64)
        with self.assertRaisesRegex(RuntimeError, "sha256"):
            build.patch_database(root)

    def test_patch_db_no_patches(self):
        root, _ = self.db()
        with self.assertRaisesRegex(RuntimeError, "no patches"):
            build.patch_database(root)

    def test_patch_db_unmarked(self):
        root, _ = self.db(self.GOOD.replace(build.MARKER, "x"))
        with self.assertRaisesRegex(RuntimeError, "marker"):
            build.patch_database(root)

    def test_patch_db_forbidden_path(self):
        bad = self.GOOD.replace("AasxServerDB/A.cs", "AasxServerDB/../../x")
        root, f = self.db(bad)
        with self.assertRaisesRegex(RuntimeError, "outside"):
            build.patch_database(root)
        self.assertEqual(f.read_bytes(), b"old\n")

    @unittest.skipUnless(shutil.which("git"), "git required")
    def test_patch_db_applies(self):
        root, f = self.db(self.GOOD)
        build.patch_database(root)
        self.assertEqual(f.read_bytes(), b"new\n")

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
