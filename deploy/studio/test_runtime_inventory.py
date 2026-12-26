# SPDX-License-Identifier: MPL-2.0
"""Exercise offline image notice checks with small in-memory layers."""

import hashlib
import io
import tarfile
import unittest
from pathlib import Path

from runtime_inventory import (
    DPKG,
    EXTRA,
    MAX_FILE,
    PYTHON,
    SITE,
    SUPPLEMENTS,
    Inventory,
    lock_pins,
    reconcile,
)

ROOT = Path(__file__).resolve().parents[2]
LOCK = "deploy/studio/requirements.lock"
WHEEL = SITE + "test_example-1.0.dist-info/"
NOTICE = WHEEL + "licenses/LICENSE"
DEB = "usr/share/doc/base/copyright"


def observe(inv: Inventory, name: str, data: bytes = b"example", link=None):
    entry = tarfile.TarInfo(name)
    entry.size = len(data)
    if link:
        entry.type = tarfile.SYMTYPE
        entry.linkname = link
        entry.size = 0
    layer = io.BytesIO()
    with tarfile.open(fileobj=layer, mode="w") as archive:
        archive.addfile(entry, io.BytesIO(data))
    layer.seek(0)
    with tarfile.open(fileobj=layer, mode="r|") as archive:
        for member in archive:
            inv.observe(member, archive)


def package(name, version, purl):
    return {
        "name": name,
        "SPDXID": "SPDXRef-" + name,
        "versionInfo": version,
        "licenseDeclared": "NOASSERTION",
        "externalRefs": [
            {"referenceType": "purl", "referenceLocator": purl + name + "@" + version}
        ],
    }


class NoticeTest(unittest.TestCase):
    def setUp(self):
        self.inv = Inventory()
        self.source = {LOCK: b"test-example==1.0\n"}
        self.packages = [
            package("test-example", "1.0", "pkg:pypi/"),
            package("library", "5", "pkg:deb/debian/"),
        ]
        for name, data in {
            PYTHON: b"Interpreter",
            WHEEL + "METADATA": b"Name: Test_Example\nVersion: 1.0\n",
            NOTICE: b"Distribution notice",
            DEB: b"Base notice",
            DPKG: b"Package: library\nStatus: install ok installed\nVersion: 5\n",
        }.items():
            observe(self.inv, name, data)
        observe(self.inv, "usr/share/doc/library", link="base")

    def test_notice_bytes_and_debian_alias_match_the_inventory(self):
        report, text = self.inv.report(self.source)
        self.assertIn(b"Distribution notice", text)
        self.assertNotIn(b"Name: Test_Example", text)
        self.assertEqual(report["debianPackages"]["library"]["files"], [DEB])
        self.assertEqual(
            report["sha256"][NOTICE], hashlib.sha256(b"Distribution notice").hexdigest()
        )
        review = reconcile(self.packages, report, text)
        self.assertEqual([x["files"] for x in review], [[DEB], [NOTICE]])
        self.assertEqual(self.packages[0]["licenseDeclared"], "NOASSERTION")

    def test_pinned_sdk_notices(self):
        version = lock_pins((ROOT / LOCK).read_bytes())["basyx-python-sdk"]
        for filename, expected in {
            "LICENSE": "44b523c99a9f324fe974287c2538b70ee03fe0aa6d73e7dbb98614bcae13afe4",
            "NOTICE": "5ef42c2b39bca2578b8bbb8217296733481ec29c53804cf81fedbec7e60f6612",
        }.items():
            name = f"basyx-python-sdk/{version}/{filename}"
            data = (ROOT / SUPPLEMENTS / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), expected)
            self.source[SUPPLEMENTS + name] = data
            observe(self.inv, EXTRA + name, data)
        self.source[LOCK] += f"basyx-python-sdk=={version}\n".encode()
        observe(
            self.inv,
            SITE + f"basyx_python_sdk-{version}.dist-info/METADATA",
            f"Name: basyx-python-sdk\nVersion: {version}\n".encode(),
        )
        report, _ = self.inv.report(self.source)
        self.assertEqual(
            len(report["webDistributions"]["basyx-python-sdk"]["files"]), 2
        )
        self.source[SUPPLEMENTS + name] += b"modified"
        with self.assertRaisesRegex(ValueError, "supplement"):
            self.inv.report(self.source)

    def test_missing_notice_or_metadata_is_blocking(self):
        for name in (NOTICE, DEB, WHEEL + "METADATA", DPKG, PYTHON):
            data = self.inv.files.pop(name)
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.inv.report(self.source)
            self.inv.files[name] = data

    def test_changed_lock_and_new_marker_are_blocking(self):
        for lock in (
            b"test-example==2.0",
            b"other==1.0",
            b"test-example==1.0 ; sys_platform == 'linux'",
            b"test-example==1.0\ntest_example==1.0",
        ):
            with self.subTest(lock=lock), self.assertRaises(ValueError):
                self.inv.report({LOCK: lock})

    def test_notice_replacements_and_ambiguous_paths_are_blocking(self):
        for name in (
            NOTICE,
            SITE + ".wh.test_example-1.0.dist-info",
            "usr/share/.wh.doc",
            "usr/share/doc/.wh..wh..opq",
            "usr/share/doc/../moved",
            "/usr/share/doc/base/copyright",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                observe(self.inv, name)
        observe(self.inv, "usr/local/bin/.wh.pip")
        with self.assertRaises(ValueError):
            observe(self.inv, "usr/share/doc/other", link="../base")
        with self.assertRaises(ValueError):
            observe(self.inv, EXTRA + "unknown", b"x" * (MAX_FILE + 1))

    def test_missing_spdx_record_or_installer_is_blocking(self):
        report, text = self.inv.report(self.source)
        for entries in (
            self.packages[1:],
            self.packages[:1],
            self.packages + [package("pip", "1", "pkg:pypi/")],
            self.packages + [package("Simple Launcher", "1", "pkg:generic/")],
        ):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                reconcile(entries, report, text)
        self.packages[0]["versionInfo"] = "2"
        with self.assertRaises(ValueError):
            reconcile(self.packages, report, text)

    def test_unmatched_rows_remain_visible_to_the_reviewer(self):
        report, text = self.inv.report(self.source)
        self.packages.append(package("unknown", "5", "pkg:generic/"))
        review = reconcile(self.packages, report, text)
        self.assertEqual(review[-1]["name"], "unknown")
        self.assertEqual(review[-1]["files"], [])
        self.assertIn("locate", review[-1]["basis"])
