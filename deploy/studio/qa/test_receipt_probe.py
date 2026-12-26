# SPDX-License-Identifier: MPL-2.0
"""The buyer probe compares the installed package with the approved wheel."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import receipt_probe as probe


class InstallationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.root = home / "lib"
        self.package = self.root / "idta_smt"
        self.wheel = home / "buyer.whl"
        self.files = {
            "idta_smt/__init__.py": b"",
            "idta_smt/verifier.py": b"# buyer",
            "idta_smt/guides/sample.json": b"{}",
            "idta_smt-1.dist-info/METADATA": b"Name: idta-smt\nVersion: 1\n",
        }
        with ZipFile(self.wheel, "w") as archive:
            for name, body in self.files.items():
                target = self.root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)
                archive.writestr(name, body)
        self.environment = SimpleNamespace(
            prefix=str(home), base_prefix="/base", flags=SimpleNamespace(isolated=1)
        )
        self.enterContext(patch.object(probe, "sys", self.environment))
        self.enterContext(
            patch.object(
                probe.metadata,
                "distribution",
                return_value=SimpleNamespace(
                    version="1", locate_file=self.root.joinpath
                ),
            )
        )

    def test_compare_every_source_resource_and_distribution_version(self):
        self.assertEqual(probe.installed(self.wheel), ("1", self.package))
        for name, body in self.files.items():
            path = self.root / name
            path.write_bytes(body + b"\n")
            with self.subTest(name=name), self.assertRaises(ValueError):
                probe.installed(self.wheel)
            path.write_bytes(body)
        self.assertEqual(probe.installed(self.wheel), ("1", self.package))

    def test_only_the_unused_cache_may_contain_extra_bytecode(self):
        cache = self.package / "__pycache__"
        cache.mkdir()
        (cache / "verifier.cpython-311.pyc").write_bytes(b"cache")
        self.assertEqual(probe.installed(self.wheel), ("1", self.package))
        for name in ("extra.py", "extra.pyc", "extra.json", "__pycache__/extra.py"):
            path = self.package / name
            path.write_bytes(b"extra")
            with self.subTest(name=name), self.assertRaises(ValueError):
                probe.installed(self.wheel)
            path.unlink()

    def test_isolation_and_location_are_required(self):
        with (
            patch.object(self.environment.flags, "isolated", 0),
            self.assertRaises(ValueError),
        ):
            probe.installed(self.wheel)
        for prefix in (self.environment.base_prefix, str(self.root / "other")):
            with (
                patch.object(self.environment, "prefix", prefix),
                self.assertRaises(ValueError),
            ):
                probe.installed(self.wheel)
        (self.package / "alias").symlink_to(self.package / "verifier.py")
        with self.assertRaises(ValueError):
            probe.installed(self.wheel)
