# SPDX-License-Identifier: MPL-2.0
"""Check that the offline review follows files, versions and parent identities."""

import base64
import copy
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from notice_sources import AUDIT, DPKG, SITE, Sources, sha
from review_notices import Evidence, main
from test_runtime_inventory import observe, package

PREFIX = SITE + "pillow-3.0.dist-info/"
AUDIT_FILE = PREFIX + AUDIT
LIBRARY = SITE + "pillow.libs/libXau-ffad71a.so.6.0.0"
LICENSE = PREFIX + "licenses/LICENSE"
RECORD = PREFIX + "RECORD"
URL = "pkg:pypi/pillow@3.0?file_name=sample.whl"
XAU = "pkg:rpm/almalinux/libXau@1.2"


def wheel_line(path, data):
    encoded = base64.urlsafe_b64encode(bytes.fromhex(sha(data))).rstrip(b"=").decode()
    return f"{path.removeprefix(SITE)},sha256={encoded},{len(data)}\n".encode()


def pointer(pkg, *paths):
    return {
        "id": pkg["SPDXID"],
        "name": pkg["name"],
        "version": pkg.get("versionInfo"),
        "files": list(paths),
    }


def relation(source, kind, target):
    return {
        "spdxElementId": source,
        "relationshipType": kind,
        "relatedSpdxElement": target,
    }


def bundled(name, data):
    return b"\n--- " + name.encode() + b" ---\n" + data + b"\n"


def file_record(name, data):
    return {
        "fileName": name,
        "SPDXID": "file-" + name,
        "checksums": [{"algorithm": "SHA256", "checksumValue": sha(data)}],
    }


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.owner = package("pillow", "3.0", "pkg:pypi/")
        self.owner["externalRefs"][0]["referenceLocator"] = URL
        self.xau = package("libXau", "1.2", "pkg:rpm/almalinux/")
        self.root = {"name": "sbom", "SPDXID": "SPDXRef-DocumentRoot-Directory-sbom"}
        parent = {"name": "pillow", "version": "3.0", "purl": URL, "bom-ref": "parent"}
        library = {
            "name": "libXau",
            "version": "1.2",
            "purl": XAU,
            "bom-ref": "library",
        }
        self.bom = {
            "bomFormat": "CycloneDX",
            "metadata": {"component": parent},
            "components": [copy.deepcopy(parent), library],
            "dependencies": [{"ref": "parent", "dependsOn": ["library"]}],
        }
        self.sources = Sources()
        self.spdx = {
            "SPDXID": "document",
            "packages": [self.root, self.owner, self.xau],
            "relationships": [
                relation("document", "DESCRIBES", self.root["SPDXID"]),
                relation(self.xau["SPDXID"], "DEPENDENCY_OF", self.owner["SPDXID"]),
                *[
                    relation(pkg["SPDXID"], "OTHER", "file-" + AUDIT_FILE)
                    for pkg in (self.owner, self.xau)
                ],
            ],
        }
        self.pointers = [
            pointer(self.root),
            pointer(self.owner, LICENSE),
            pointer(self.xau, LICENSE),
        ]
        self.contents = {
            PREFIX
            + "METADATA": b"Name: Pillow\nVersion: 3.0\nLicense-Expression: MIT-CMU\nLicense-File: LICENSE\n",
            LICENSE: b"Upstream\nXAU\nThird-party terms\n",
            LIBRARY: b"Compare the file bytes without loading a library.",
        }
        self.make_image()

    def make_image(self):
        self.sources = Sources()
        self.contents[AUDIT_FILE] = json.dumps(self.bom).encode()
        self.spdx["files"] = [file_record(AUDIT_FILE, self.contents[AUDIT_FILE])]
        for key, data in self.contents.items():
            observe(self.sources, key, data)
        observe(
            self.sources,
            RECORD,
            b"".join(wheel_line(name, data) for name, data in self.contents.items()),
        )
        self.combined = b"Header\n" + bundled(LICENSE, self.contents[LICENSE])
        self.inventory = {
            "webDistributions": {"pillow": {"version": "3.0", "files": [LICENSE]}},
            "debianPackages": {},
            "sha256": {LICENSE: sha(self.contents[LICENSE])},
        }

    def report(self):
        return Evidence(self.spdx, self.sources, self.inventory, self.combined).report(
            self.pointers
        )

    def test_verifies_owner_notices_and_library_without_inheriting_license(self):
        before = copy.deepcopy(self.spdx)
        root, owner, child = self.report()
        self.assertEqual(root["category"], "document-root")
        self.assertEqual(owner["licenseExpression"], "MIT-CMU")
        self.assertEqual(owner["scannerDeclared"], "NOASSERTION")
        self.assertNotIn("licenseExpression", child)
        self.assertEqual(child["xauHeadingLine"], 5)
        self.assertEqual(child["componentRef"], "library")
        self.assertEqual(
            child["recordVerified"][1]["sha256"], sha(self.contents[LIBRARY])
        )
        self.assertEqual(len(child["recordVerified"]), 3)
        self.assertEqual(self.spdx, before)

    def test_same_name_and_version_are_separate_scanner_entries(self):
        second = {**self.owner, "SPDXID": "other", "licenseDeclared": "MIT-CMU"}
        self.spdx["packages"].append(second)
        self.assertEqual(
            self.report()[1]["otherEntriesForThisVersion"],
            [{"id": "other", "declared": "MIT-CMU"}],
        )

    def test_unknowns_stay_unmapped(self):
        item = package("yet-to-review", "1", "pkg:generic/")
        self.spdx["packages"].append(item)
        self.pointers.append(pointer(item))
        self.assertEqual(self.report()[-1]["category"], "unmapped")

    def test_rejects_duplicate_or_omitted_scanner_entries(self):
        for pointers in (self.pointers[:-1], [self.pointers[0]] * 3):
            with self.assertRaisesRegex(ValueError, "exactly once"):
                Evidence(self.spdx, self.sources, self.inventory, self.combined).report(
                    pointers
                )
        self.spdx["packages"].append(dict(self.owner))
        with self.assertRaisesRegex(ValueError, "Repeated SPDX"):
            self.report()

    def test_owner_identity_and_relationships_must_agree(self):
        for index in range(len(self.spdx["relationships"])):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.setUp()
                self.spdx["relationships"].pop(index)
                self.report()

    def test_bom_changes_fail_even_with_recomputed_file_digests(self):
        for change in (
            lambda doc: doc["dependencies"][0].update(dependsOn=[]),
            lambda doc: doc["components"][1].update(version="7"),
            lambda doc: doc["components"][1].update(purl="pkg:rpm/other/libXau@1.2"),
            lambda doc: doc["components"][0].update(name="conflicting-owner"),
            lambda doc: doc["components"].append(doc["components"][1]),
            lambda doc: doc["metadata"]["component"].update(version="4.0"),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.setUp()
                change(self.bom)
                self.make_image()
                self.report()

    def test_missing_or_repeated_xau_heading_remains_open(self):
        for data in (b"Example terms\n", b"Missing\nXAU\nOther\nXAU\n"):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "XAU"):
                self.contents[LICENSE] = data
                self.make_image()
                self.report()

    def test_matching_name_with_wrong_content_or_size_is_rejected(self):
        record = self.sources.files[RECORD]
        for bad in (
            record.replace(b"sha256=", b"sha256=x"),
            record.replace(
                b"," + str(len(self.contents[LIBRARY])).encode() + b"\n", b",0\n"
            ),
            record + record,
            b"short,entry\n",
            b"",
        ):
            with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                self.sources.files[RECORD] = bad
                self.report()

    def test_spdx_digests_must_match_the_image(self):
        self.spdx["files"][0]["checksums"][0]["checksumValue"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "scanner digest"):
            self.report()

    def test_printed_notice_bytes_and_headings_must_match(self):
        original = self.combined
        for content in (
            b"",
            original + original,
            original.replace(b"Upstream", b"Changed!"),
        ):
            with self.subTest(size=len(content)), self.assertRaises(ValueError):
                self.combined = content
                self.report()

    def test_duplicate_and_linked_wheel_files_are_rejected(self):
        for name in (LIBRARY, RECORD, AUDIT_FILE):
            with self.subTest(name=name), self.assertRaises(ValueError):
                observe(self.sources, name)
            with self.subTest(link=name), self.assertRaises(ValueError):
                observe(Sources(), name, link="other")

    def test_debian_alias_is_joined_to_the_correct_source_and_version(self):
        name = "libdemo++"
        copyright_path = "usr/share/doc/demo/copyright"
        status = b"Package: libdemo++\nSource: demo\nVersion: 1:3.0\nArchitecture: arm64\nStatus: install ok installed\n"
        pkg = package(name, "1:3.0", "pkg:deb/debian/")
        pkg["externalRefs"][0]["referenceLocator"] = (
            "pkg:deb/debian/libdemo%2B%2B@1%3A3.0?arch=arm64"
        )
        self.inventory["debianPackages"][name] = {
            "version": "1:3.0",
            "files": [copyright_path],
        }
        observe(self.sources, "usr/share/doc/" + name, link="demo")
        self.inventory["sha256"][copyright_path] = sha(b"Notice")
        self.combined += bundled(copyright_path, b"Notice")
        self.spdx["packages"].append(pkg)
        self.pointers.append(pointer(pkg, copyright_path))
        for path, data in ((copyright_path, b"Notice"), (DPKG, status)):
            observe(self.sources, path, data)
            self.spdx["files"].append(file_record(path, data))
            self.spdx["relationships"].append(
                relation(pkg["SPDXID"], "OTHER", "file-" + path)
            )
        item = self.report()[-1]
        self.assertEqual(
            (item["source"], item["documentationDirectory"]), ("demo", "demo")
        )
        self.sources.files[DPKG] = status.replace(b"1:3.0", b"1:8.0")
        with self.assertRaisesRegex(ValueError, "Debian installed version"):
            self.report()

    def test_document_status_cannot_be_applied_to_an_unrelated_id(self):
        self.root["SPDXID"] = "other"
        self.pointers[0] = pointer(self.root)
        self.assertEqual(self.report()[0]["category"], "unmapped")

    def test_cli_distinguishes_unmapped_from_invalid_input(self):
        args = [
            "review_notices",
            "kit",
            "--version",
            "1.1.0",
            "--commit",
            "a" * 40,
            "--platform",
            "linux/arm64",
            "--signers",
            "policy",
            "--identity",
            "review@example.invalid",
        ]
        with (
            patch("sys.argv", args),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            with patch(
                "review_notices.review",
                return_value={"unmapped": 1, "releaseApproved": False},
            ):
                self.assertEqual(main(), 1)
            self.assertFalse(json.loads(out.getvalue())["releaseApproved"])
            with (
                patch("sys.stderr", new_callable=io.StringIO),
                patch("review_notices.review", side_effect=ValueError("Invalid input")),
            ):
                self.assertEqual(main(), 2)

    def test_manifest_digest_checked_before_opening_image(self):
        with self.assertRaisesRegex(ValueError, "manifest digest"):
            Sources.from_image(Path("never-opened"), "invalid")


if __name__ == "__main__":
    unittest.main()
