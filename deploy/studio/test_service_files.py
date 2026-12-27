# SPDX-License-Identifier: MPL-2.0
"""Check the service identity's access without loading or running an image."""

import io
import tarfile
import unittest

import contents


def member(mode, *, directory=False, uid=0, gid=0):
    entry = tarfile.TarInfo(
        "srv/studio/assets" if directory else "srv/studio/assets/main.js"
    )
    entry.mode = mode
    entry.uid, entry.gid = uid, gid
    if directory:
        entry.type = tarfile.DIRTYPE
    return entry


class ServiceFileTests(unittest.TestCase):
    def test_application_entries_are_readable_by_the_service(self):
        for entry in (
            member(0o644),
            member(0o444),
            member(0o755, directory=True),
            member(0o555, directory=True),
            member(0o400, uid=10001),
            member(0o640, gid=10001),
            member(0o750, directory=True, gid=10001),
        ):
            with self.subTest(entry=entry):
                contents.check_service_access(entry)

    def test_an_owner_only_checkout_cannot_be_approved_for_an_unrelated_user(self):
        for entry in (
            member(0o600),
            member(0o640),
            member(0o700, directory=True),
            member(0o644, directory=True),
            member(0o744, directory=True),
            member(0o711, directory=True),
            member(0o044, uid=10001, gid=10001),
            member(0o604, gid=10001),
        ):
            with (
                self.subTest(entry=entry),
                self.assertRaisesRegex(ValueError, "service account"),
            ):
                contents.check_service_access(entry)

    def test_a_link_mode_does_not_prove_access_to_the_target(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE):
            entry = member(0o777)
            entry.type = kind
            with self.assertRaises(ValueError):
                contents.check_service_access(entry)

    def test_the_layer_scan_also_covers_generated_browser_assets(self):
        layer = io.BytesIO()
        with tarfile.open(fileobj=layer, mode="w") as archive:
            archive.addfile(member(0o600))
        outer = io.BytesIO()
        digest = "a" * 64
        with tarfile.open(fileobj=outer, mode="w") as archive:
            blob = tarfile.TarInfo("blobs/sha256/" + digest)
            blob.size = layer.tell()
            layer.seek(0)
            archive.addfile(blob, layer)
        outer.seek(0)
        files = dict.fromkeys(contents.NOTICES, b"example")
        files["VERSION"] = b"example"
        with (
            tarfile.open(fileobj=outer, mode="r") as oci,
            self.assertRaisesRegex(ValueError, "service account"),
        ):
            contents.runtime_notices(oci, [{"digest": "sha256:" + digest}], files)
