# SPDX-License-Identifier: MPL-2.0
"""Offline controls for the optional, connected Debian version check."""

import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import check_os_updates as check
import debian_archive as archive

NOW = datetime(2026, 12, 26, 19, 0, tzinfo=UTC)
BINARY = {
    "apt": {"version": "3.0.4", "architecture": "arm64"},
    "tzdata": {"version": "2026e-1", "architecture": "all"},
}
INSTALLED = {
    k: {"version": v["version"], "files": ["copyright"]} for k, v in BINARY.items()
}
DATABASE = b"""Package: apt
Status: install ok installed
Architecture: arm64
Version: 3.0.4

Package: tzdata
Status: install ok installed
Architecture: all
Version: 2026e-1

Package: removed
Status: deinstall ok config-files
Architecture: arm64
Version: 2:1~deb13
"""
CATALOGUE = """  apt | 3.0.4 | https://deb.debian.org/debian trixie/main arm64 Packages
  apt | 3.0.4 | https://deb.debian.org/debian-security trixie-security/main arm64 Packages
  tzdata | 2026f-0+deb13u1 | https://deb.debian.org/debian trixie-updates/main arm64 Packages
"""


class DebianArchiveTests(unittest.TestCase):
    def test_require_the_installed_architecture_and_signed_inventory(self):
        self.assertEqual(check.installed(DATABASE, INSTALLED, "arm64"), BINARY)
        for db in (
            DATABASE * 2,
            DATABASE.replace(b"arm64", b"amd64"),
            DATABASE.replace(b"3.0.4", b"3.0.5"),
            DATABASE.replace(b"install ok installed", b"install ok unpacked"),
            DATABASE.replace(b"Package: apt", b"Package: apt\nPackage: other"),
            DATABASE.replace(b"Architecture: all", b"Architecture: i386"),
            DATABASE.split(b"\n\n")[0],
        ):
            with self.subTest(db=db), self.assertRaises(ValueError):
                check.installed(db, INSTALLED, "arm64")
        with self.assertRaises(ValueError):
            check.installed(b"", {}, "arm64")

    def test_bounded_literal_names_and_versions(self):
        for name, version in (
            ("--config", "3"),
            ("abc*", "3"),
            ("ab", "-"),
            ("x:y", "1.0"),
            ("a" * 300, "1"),
            ("ab", "1\nX: data"),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                archive.validate(
                    {name: {"version": version, "architecture": "all"}}, "arm64"
                )
        archive.validate(
            {"libx11-6": {"version": "2:1.9.9~deb13+u1", "architecture": "amd64"}},
            "amd64",
        )

    @patch.object(archive, "compare", return_value=1)
    def test_preserve_equal_origins_and_compare_latest_with_installed(self, compare):
        result = archive.versions(BINARY, "arm64", CATALOGUE)
        self.assertEqual(result["apt"]["suites"], ["trixie", "trixie-security"])
        self.assertEqual(result["apt"]["status"], "current")
        self.assertEqual(result["tzdata"]["status"], "upgrade")
        compare.assert_called_once_with("2026f-0+deb13u1", "2026e-1")

    @patch.object(archive, "compare", return_value=-1)
    def test_missing_and_newer_local_versions_do_not_count_as_current(self, _compare):
        result = archive.versions(
            BINARY, "arm64", CATALOGUE.splitlines()[0].replace("3.0.4", "3.0")
        )
        self.assertEqual(result["apt"]["status"], "ahead")
        self.assertEqual(result["tzdata"]["status"], "unlisted")

    def test_unexpected_packages_architectures_or_mirrors_are_invalid(self):
        for item in (
            "apt | 1 | missing",
            CATALOGUE.replace("apt |", "unknown |"),
            CATALOGUE.replace("arm64", "amd64"),
            CATALOGUE.replace("deb.debian.org", "mirror.invalid"),
            CATALOGUE.replace("trixie/", "testing/"),
            CATALOGUE.replace("3.0.4", "--config"),
        ):
            with self.subTest(row=item), self.assertRaises(ValueError):
                archive.versions(BINARY, "arm64", item)

    def test_all_three_authenticated_indexes_are_mandatory(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for suite in archive.SUITES:
                name = f"deb.debian.org_{archive.SUITES[suite]}_dists_{suite}"
                (directory / (name + "_main_binary-arm64_Packages.lz4")).write_bytes(
                    b"fixture"
                )
                content = (
                    "-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA256\n\nOrigin: Debian\n"
                    f"Codename: {suite}\nDate: Sat, 26 Dec 2026 10:00:00 UTC\n"
                )
                if suite != "trixie":
                    content += "Valid-Until: Sat, 02 Jan 2027 10:00:00 UTC\n"
                (directory / (name + "_InRelease")).write_text(content)
            self.assertEqual(
                set(archive.indexes(directory, "arm64", NOW)), set(archive.SUITES)
            )
            target = next(directory.glob("*trixie-security_InRelease"))
            good = target.read_text()
            for data in (
                good.replace("02 Jan 2027", "26 Dec 2026"),
                good.replace("26 Dec 2026", "29 Dec 2026"),
                good.split("Valid-Until")[0],
                good.replace("trixie-security", "trixie-updates"),
                good + "Codename: other\n",
            ):
                target.write_text(data)
                with self.assertRaises(ValueError):
                    archive.indexes(directory, "arm64", NOW)
            target.write_text(good)
            next(directory.glob("*trixie-updates*Packages*")).unlink()
            with self.assertRaises(ValueError):
                archive.indexes(directory, "arm64", NOW)

    def test_dpkg_errors_never_mean_equal(self):
        with (
            patch.object(
                subprocess, "run", return_value=subprocess.CompletedProcess([], 2)
            ),
            self.assertRaises(ValueError),
        ):
            archive.compare("1", "2")


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        now = datetime.now(UTC)
        self.indexes = {
            suite: {
                "published": (now - timedelta(hours=3)).isoformat(),
                "inReleaseSha256": "1" * 64,
                "validUntil": (now + timedelta(days=2)).isoformat()
                if suite != "trixie"
                else None,
            }
            for suite in archive.SUITES
        }
        self.ready = {
            "checked": now.isoformat(),
            "architecture": "arm64",
            "indexes": self.indexes,
            "packages": {
                name: {
                    **v,
                    "available": v["version"],
                    "suites": ["trixie"],
                    "status": "current",
                }
                for name, v in BINARY.items()
            },
        }
        self.release = b'NAME="Debian GNU/Linux"\nVERSION_ID="13"\nID=debian\nVERSION_CODENAME=trixie\n'

    def test_require_the_actual_distribution_before_network_access(self):
        check.require_trixie(self.release)
        for data in (
            b"",
            self.release * 2,
            self.release.replace(b"trixie", b"bookworm"),
            self.release.replace(b"debian", b"ubuntu"),
            self.release.replace(b"13", b"12"),
        ):
            with self.assertRaises(ValueError):
                check.require_trixie(data)

    def test_require_all_current_no_unknowns(self):
        self.assertEqual(
            check.summarize(BINARY, self.ready, "arm64")["status"], "current"
        )
        row = self.ready["packages"]["apt"]
        for state, latest in (
            ("upgrade", "3.0.5"),
            ("unlisted", None),
            ("ahead", "3.0.2"),
        ):
            row.update(
                status=state, available=latest, suites=["trixie"] if latest else []
            )
            record = check.summarize(BINARY, self.ready, "arm64")
            self.assertEqual(record["status"], "hold")
            self.assertEqual(record["counts"][state], 1)
            self.assertEqual(record["counts"]["current"], 1)

    def test_partial_stale_or_misattributed_proofs_fail_closed(self):
        for mutate in (
            lambda v: v.update(architecture="amd64"),
            lambda v: v.update(checked=NOW.replace(year=2001).isoformat()),
            lambda v: v.update(releaseApproved=True),
            lambda v: v["packages"].pop("apt"),
            lambda v: v["packages"]["apt"].update(status="unknown"),
            lambda v: v["packages"]["apt"].update(version="1.0"),
            lambda v: v["packages"]["apt"].update(architecture="amd64"),
            lambda v: v["packages"]["apt"].update(available="3.0.5"),
            lambda v: v["packages"]["apt"].update(suites=["testing"]),
            lambda v: v["indexes"].pop("trixie-security"),
            lambda v: v["indexes"]["trixie"].update(inReleaseSha256="broken"),
            lambda v: v["indexes"]["trixie-updates"].update(
                validUntil=NOW.replace(year=2001).isoformat()
            ),
            lambda v: v["indexes"]["trixie"].update(
                published=(datetime.now(UTC) + timedelta(days=1)).isoformat()
            ),
        ):
            item = json.loads(json.dumps(self.ready))
            mutate(item)
            with self.assertRaises(ValueError):
                check.summarize(BINARY, item, "arm64")

    def test_recheck_signed_files_after_network_operation(self):
        receipt = {
            "format": 2,
            "imageManifest": "sha256:" + "c" * 64,
            "indexDigest": "sha256:" + "a" * 64,
            "runtimeInventory": {"installedNotices": {"debianPackages": INSTALLED}},
        }
        args = (Path("kit"), "1.0", "a" * 40, "linux/arm64", Path("policy"), "buyer")
        with (
            patch.object(check.candidate, "verify_signature", return_value=b"sums"),
            patch.object(check.candidate, "verify", return_value=receipt),
            patch.object(check.Sources, "from_image") as source,
            patch.object(check, "probe", return_value=self.ready) as probe,
            patch.object(check.candidate, "checksums", return_value=b"sums") as verify,
        ):
            source.return_value.files = {
                check.DPKG: DATABASE,
                "usr/lib/os-release": self.release,
            }
            result = check.review(*args)
            self.assertEqual(result["indexDigest"], receipt["indexDigest"])
            self.assertEqual(result["status"], "current")
            self.assertFalse(result["releaseApproved"])
            probe.assert_called_once_with(BINARY, "arm64")
            verify.return_value = b"different"
            with self.assertRaises(ValueError):
                check.review(*args)
            probe.reset_mock()
            source.return_value.files["usr/lib/os-release"] = b"ID=other"
            with self.assertRaises(ValueError):
                check.review(*args)
            probe.assert_not_called()


class CandidateTests(unittest.TestCase):
    def test_no_docker_before_trust_and_inventory_verification(self):
        with (
            patch.object(check.candidate, "verify_signature", return_value=b"sums"),
            patch.object(
                check.candidate, "verify", side_effect=ValueError("not trusted")
            ),
            patch.object(check, "probe") as probe,
        ):
            with self.assertRaises(ValueError):
                check.review(
                    Path("kit"), "1.0", "a" * 40, "linux/arm64", Path("policy"), "buyer"
                )
            probe.assert_not_called()

    def test_pinned_read_only_helper_receives_only_package_metadata(self):
        with patch.object(
            subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"{}")
        ) as run:
            check.probe(BINARY, "arm64")
        command = run.call_args.args[0]
        self.assertIn("--read-only", command)
        self.assertIn("--pull=never", command)
        self.assertIn("--cap-drop=ALL", command)
        self.assertIn("--security-opt=no-new-privileges", command)
        self.assertIn("65534:65534", command)
        self.assertIn(check.CHECKER, command)
        self.assertIn(
            "FROM " + check.CHECKER, Path(__file__).with_name("Dockerfile").read_text()
        )
        self.assertNotIn("-v", command)
        self.assertNotIn("--mount", command)
        self.assertEqual(json.loads(run.call_args.kwargs["input"]), BINARY)

    def test_exit_statuses_separate_current_held_and_invalid(self):
        for status, expected in (("current", 0), ("hold", 1), ("invalid", 2)):
            with (
                self.subTest(status=status),
                patch(
                    "sys.argv",
                    [
                        "check_os_updates.py",
                        "kit",
                        "--platform",
                        "linux/amd64",
                        "--version",
                        "1.0",
                        "--commit",
                        "a" * 40,
                        "--signers",
                        "policy",
                        "--identity",
                        "review@example.invalid",
                    ],
                ),
                patch.object(
                    check,
                    "review",
                    return_value={"status": status},
                    side_effect=ValueError("private diagnostic")
                    if expected == 2
                    else None,
                ),
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as err,
            ):
                self.assertEqual(check.main(), expected)
                if expected == 2:
                    self.assertEqual(out.getvalue(), "")
                    self.assertNotIn("private diagnostic", err.getvalue())
                else:
                    self.assertEqual(json.loads(out.getvalue())["status"], status)


if __name__ == "__main__":
    unittest.main()
