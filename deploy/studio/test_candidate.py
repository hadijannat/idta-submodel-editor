# SPDX-License-Identifier: MPL-2.0
"""Exercise offline receipt rules without publishing or using signing credentials."""

import io
import json
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import candidate
from contents import _files, dependency, distribution
from release_version import VersionError

VERSION = "1.1.0-rc.1"
COMMIT = "a" * 40
PLATFORM = "linux/arm64"


class CandidateTest(unittest.TestCase):
    def test_release_and_candidate_names_are_deterministic(self):
        self.assertEqual(
            distribution(VERSION),
            ("idta_smt-1.1.0rc1-py3-none-any.whl", "idta_smt-1.1.0rc1.tar.gz"),
        )
        self.assertEqual(len(candidate.names("1.2.3")), 8)
        for version in ("../1.0.0", "1.2.3+gamma", "v1.2.3", "1.0.0-rc.z"):
            with self.subTest(version=version), self.assertRaises(VersionError):
                candidate.names(version)

    def test_approved_dependency_name_and_specifier_order(self):
        self.assertEqual(
            dependency("aas-core3.1>=1.1,<2"), dependency("aas-core3-1<2,>=1.1")
        )
        with self.assertRaises(ValueError):
            dependency("other @ https://example.invalid/other")

    def test_tar_requires_unique_plain_files(self):
        for kind in (tarfile.SYMTYPE, tarfile.REGTYPE):
            archive = io.BytesIO()
            with tarfile.open(fileobj=archive, mode="w") as tar:
                tar.addfile(tarfile.TarInfo("studio/file"))
                extra = tarfile.TarInfo("studio/file")
                extra.type = kind
                tar.addfile(extra)
            archive.seek(0)
            with tarfile.open(fileobj=archive) as item, self.assertRaises(ValueError):
                _files(item, "studio")

    def test_unexpected_and_corrupt_oci_entries_are_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            for name in ("blobs/sha256/" + "a" * 64, "unexpected"):
                archive = folder / "studio.oci.tar"
                with tarfile.open(archive, mode="w") as tar:
                    tar.addfile(tarfile.TarInfo(name))
                with self.assertRaisesRegex(ValueError, "OCI"):
                    candidate.inspect_image(archive, VERSION, COMMIT, PLATFORM, {})

    @unittest.skipUnless(
        shutil.which("ssh-keygen"),
        "OpenSSH is needed for detached signature verification",
    )
    def test_real_private_signature_and_recipient_checks(self):
        # A fresh throwaway fixture never leaves the temporary directory.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "candidate"
            folder.mkdir()
            for name in candidate.names(VERSION):
                (folder / name).write_bytes(b"{}")
            index = folder / candidate.SUMS
            index.write_bytes(candidate.checksums(folder, VERSION))
            key = root / "ephemeral"
            subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-t",
                    "ed25519",
                    "-N",
                    "",
                    "-C",
                    "temporary-test",
                    "-f",
                    key,
                ],
                check=True,
            )
            policy = root / "allowed"
            policy.write_text(
                "test@example.invalid " + key.with_suffix(".pub").read_text()
            )
            subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-Y",
                    "sign",
                    "-n",
                    candidate.NAMESPACE,
                    "-f",
                    key,
                    index,
                ],
                check=True,
            )

            def receive(principal="test@example.invalid"):
                return candidate.verify(
                    folder, VERSION, COMMIT, PLATFORM, policy, principal
                )

            with patch.object(
                candidate, "_evidence", return_value={"NOTICES.txt": b"{}"}
            ) as compare:
                self.assertEqual(receive(), {})
                compare.assert_called_once()
                with self.assertRaises(subprocess.CalledProcessError):
                    receive("different@example.invalid")
                extra = folder / "extra"
                extra.touch()
                with self.assertRaisesRegex(ValueError, "exact signed"):
                    receive()
                extra.unlink()
                (folder / "candidate.json").write_text(json.dumps({"changed": True}))
                with self.assertRaisesRegex(ValueError, "checksums differ"):
                    receive()
                compare.assert_called_once()
                index.write_bytes(candidate.checksums(folder, VERSION))
                with self.assertRaises(subprocess.CalledProcessError):
                    receive()
                compare.assert_called_once()
