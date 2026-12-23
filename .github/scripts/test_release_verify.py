# SPDX-License-Identifier: MPL-2.0
import contextlib
import io
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import verify_release as vr
from release_evidence import COMPONENTS, IMAGE_PREFIX, REPOSITORY

TAG, VERSION = "v1.2.3", "1.2.3"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
SHA = "sha256:" + "ab" * 32
ISSUER = "https://token.actions.githubusercontent.com"


def fake_evidence(component, sha, version, commit):
    return {
        f"idta-submodel-editor-{component}-{version}.{ext}.json": f"{component}:{ext}:{sha}:{commit}".encode()
        for ext in ("spdx", "provenance")
    }


class VerifyReleaseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dir = self.root / "release"
        self.dir.mkdir()
        self.command = self.enterContext(mock.patch.object(vr.subprocess, "run"))
        self.enterContext(mock.patch.object(vr, "evidence", side_effect=fake_evidence))
        self.refs = [f"{IMAGE_PREFIX}-{c}@{SHA}" for c in COMPONENTS]
        self.write_images(self.refs)
        for c in COMPONENTS:
            for name, data in fake_evidence(c, SHA, VERSION, COMMIT).items():
                (self.dir / name).write_bytes(data)
        self.write_source(COMMIT)
        (self.dir / vr.BUNDLE).write_text("{}")
        self.write_sums()

    def write_images(self, refs):
        (self.dir / "images.txt").write_text("".join(r + "\n" for r in refs), encoding="ascii")

    def write_source(self, commit):
        buf = io.BytesIO()
        with tarfile.open(
            fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": commit}
        ) as tar:
            data = f"{VERSION}\n".encode()
            info = tarfile.TarInfo(f"idta-submodel-editor-{VERSION}/VERSION")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        (self.dir / f"idta-submodel-editor-{VERSION}-source.tar.gz").write_bytes(buf.getvalue())

    def write_sums(self):
        (self.dir / vr.SUMS).write_bytes(vr.checksums(self.dir, VERSION))

    def verify(self):
        with contextlib.redirect_stdout(io.StringIO()):
            vr.verify(self.dir, TAG, COMMIT)

    def test_verify_manifest_first_and_both_images_with_exact_identity(self):
        self.verify()
        self.assertEqual(self.command.call_count, 3)
        for i, call in enumerate(self.command.call_args_list):
            cmd = call.args[0]
            self.assertEqual(cmd[:2], ["cosign", "verify" if i else "verify-blob"])
            self.assertTrue(call.kwargs["check"])
            self.assertEqual(cmd[cmd.index("--certificate-oidc-issuer") + 1], ISSUER)
            self.assertEqual(
                cmd[cmd.index("--certificate-identity") + 1],
                f"https://github.com/{REPOSITORY}/.github/workflows/release.yml@refs/tags/{TAG}",
            )
            self.assertEqual(cmd[cmd.index("--certificate-github-workflow-sha") + 1], COMMIT)
            self.assertFalse(any(str(arg).startswith("--insecure") for arg in cmd))
            if i:
                self.assertEqual(cmd[-1], self.refs[i - 1])
            else:
                self.assertEqual(cmd[cmd.index("--bundle") + 1], self.dir / vr.BUNDLE)
                self.assertEqual(cmd[-1], self.dir / vr.SUMS)

    def test_no_unsigned_fallback(self):
        (self.dir / vr.SUMS).write_text("deliberately malformed")
        self.command.side_effect = subprocess.CalledProcessError(1, ["cosign"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.verify()
        self.command.assert_called_once()

    def test_identity_validation(self):
        self.assertIn(
            f"https://github.com/{REPOSITORY}/.github/workflows/release.yml@refs/tags/v1.0.0-rc.2",
            vr.identity("v1.0.0-rc.2", COMMIT),
        )
        for tag, commit in [("v1.2.3/extra", COMMIT), ("1.2.3", COMMIT), (TAG, COMMIT[:7])]:
            with self.subTest(tag=tag, commit=commit), self.assertRaises((ValueError, vr.VersionError)):
                vr.identity(tag, commit)

    def test_every_missing_file_and_every_modified_payload_fails(self):
        for path in list(self.dir.iterdir()):
            saved = path.read_bytes()
            path.unlink()
            with self.subTest(missing=path.name), self.assertRaises(ValueError):
                self.verify()
            if path.name != vr.BUNDLE:
                path.write_bytes(saved + b"x")
                with self.subTest(modified=path.name), self.assertRaisesRegex(ValueError, "checksums"):
                    self.verify()
            path.write_bytes(saved)

    def test_superfluous_and_symlinked_files(self):
        (self.dir / ".extra").touch()
        with self.assertRaises(ValueError):
            self.verify()
        (self.dir / ".extra").unlink()
        images = self.dir / "images.txt"
        target = images.rename(self.root / "other")
        images.symlink_to(target)
        with self.assertRaises(ValueError):
            self.verify()
        self.command.assert_not_called()

    def test_rehashed_wrong_sources_and_images(self):
        self.write_source("0" * 40)
        self.write_sums()
        with self.assertRaisesRegex(ValueError, "source archive commit"):
            self.verify()
        self.write_source(COMMIT)
        for refs in [
            self.refs[::-1],
            self.refs[:1],
            self.refs + self.refs,
            [self.refs[0] + ":tag", self.refs[1]],
            [self.refs[0].replace("ghcr.io", "example.org"), self.refs[1]],
        ]:
            self.write_images(refs)
            self.write_sums()
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                self.verify()

    def test_rehashed_fabricated_inventory_cannot_replace_registry_evidence(self):
        next(self.dir.glob("*.spdx.json")).write_text("{}")
        self.write_sums()
        with self.assertRaisesRegex(ValueError, "differs from the signed image"):
            self.verify()

    def test_duplicate_or_traversal_in_manifest(self):
        path = self.dir / vr.SUMS
        saved = path.read_bytes()
        for bad in [saved + saved, saved.replace(b"images.txt", b"../images.txt"), b"", saved[:-1]]:
            path.write_bytes(bad)
            with self.assertRaisesRegex(ValueError, "checksums"):
                self.verify()
