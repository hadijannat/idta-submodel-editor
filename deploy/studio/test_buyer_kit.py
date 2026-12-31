# SPDX-License-Identifier: MPL-2.0
"""A trimmed release must still carry the original signature and exact buyer pins."""

import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import buyer_kit as kit
import buyer_wheels as wheels
import candidate
from contents import buyer_materials, distribution

VERSION = "1.1.0-rc.3"
COMMIT = "4" * 40
PRINCIPAL = "release@example.invalid"
TARGET = "linux/arm64/cp314"


def wheel(
    name, version, *, license_text="Example notice", requires="", tag="py3-none-any"
):
    raw = io.BytesIO()
    directory = f"{name}-{version.replace('-rc.', 'rc')}.dist-info/"
    metadata = f"Metadata-Version: 2.3\nName: {name}\nVersion: {version}\n{requires}"
    with ZipFile(raw, "w") as archive:
        archive.writestr(directory + "METADATA", metadata)
        archive.writestr(directory + "WHEEL", f"Wheel-Version: 1.0\nTag: {tag}\n")
        if license_text is not None:
            archive.writestr(directory + "licenses/LICENCE.txt", license_text)
    return raw.getvalue()


def pin(data):
    return f"sample==1.0 \\\n    --hash=sha256:{wheels.digest(data)}\n".encode()


class WheelReviewTest(unittest.TestCase):
    def test_pins_and_wheel_notices_are_reproducible(self):
        actual = buyer_materials(lambda name: (candidate.ROOT / name).read_bytes())
        pins = wheels.pinned_artifacts(actual["buyer.lock"])
        self.assertIn("basyx-python-sdk", pins)
        self.assertNotIn("idta-smt", pins)
        version = pins["basyx-python-sdk"][0]
        for name in ("NOTICE", "LICENSE"):
            path = (
                candidate.ROOT
                / f"deploy/studio/third-party/basyx-python-sdk/{version}/{name}"
            )
            self.assertIn(path.read_bytes(), actual["buyer-notices.txt"])

    def test_no_missing_or_ambiguous_pin(self):
        for lock in (
            b"sample==1\n",
            pin(b"one") * 2,
            pin(b"one").replace(b"sha256:", b"sha1:"),
            pin(b"one").replace(b"1.0", b"1.0 ; sys_platform == 'linux'"),
            pin(b"one").replace(b"sample", b"idta-smt"),
            b"--extra-index-url nowhere",
        ):
            with self.subTest(lock=lock), self.assertRaises(ValueError):
                wheels.pinned_artifacts(lock)

    def test_only_declared_wheel_identity_and_notice_records(self):
        path = Path("sample-1.0-py3-none-any.whl")
        for raw in (
            wheel("another", "1.0"),
            wheel("sample", "1.1"),
            wheel("sample", "1.0", tag="cp314-none-macosx_11_0_arm64"),
            wheel("sample", "1.0", license_text=None),
            wheel("sample", "1.0", license_text=" "),
            wheel(
                "sample",
                "1.0",
                requires="Requires-Dist: other @ https://example.invalid/other\n",
            ),
            wheel("sample", "1.0", requires="Version: 1.0\n"),
        ):
            with self.assertRaises(ValueError):
                wheels.describe(raw, path, "sample", "1.0")
        row, notes = wheels.describe(wheel("sample", "1.0"), path, "sample", "1.0")
        self.assertEqual(len(row["noticeHashes"]), 1)
        self.assertIn(b"Example notice", notes[0])

    def test_no_extra_wheels_subdirectories_or_duplicate_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "sample-1.0-py3-none-any.whl").touch()
            self.assertEqual(set(wheels.wheel_set(directory, {"sample"})), {"sample"})
            for name in (
                "extra.txt",
                "Sample-1.1-py3-none-any.whl",
                "second-1.1-py3-none-any.whl",
            ):
                (directory / name).touch()
                with self.assertRaises(ValueError):
                    wheels.wheel_set(directory, {"sample"})
                (directory / name).unlink()
            (directory / "other").mkdir()
            with self.assertRaises(ValueError):
                wheels.wheel_set(directory, {"sample"})

    def test_install_plan_refuses_skipped_or_changed_wheels(self):
        planned = []
        rows = [{"name": "sample", "sha256": "a" * 64}]

        def simulate(command, *, cwd, env, **kwargs):
            self.assertIn("--dry-run", command)
            self.assertIn("--no-index", command)
            self.assertIn("--require-hashes", command)
            self.assertIn("--require-virtualenv", command)
            self.assertNotIn("--ignore-installed", command)
            self.assertNotIn("PIP_IGNORE_INSTALLED", env)
            path = Path(command[command.index("--report") + 1])
            path.write_text(json.dumps({"install": planned}))
            return subprocess.CompletedProcess(command, 0)

        def verify():
            kit.check_resolution(Path.cwd(), rows, before_install=True)

        with (
            patch.dict("os.environ", PIP_IGNORE_INSTALLED="1"),
            patch.object(kit.subprocess, "run", side_effect=simulate),
        ):
            with self.assertRaisesRegex(ValueError, "skip or change"):
                verify()
            planned.append(
                {
                    "metadata": {"name": "sample"},
                    "download_info": {"archive_info": {"hashes": {"sha256": "b" * 64}}},
                }
            )
            with self.assertRaisesRegex(ValueError, "skip or change"):
                verify()
            planned[0]["download_info"]["archive_info"]["hashes"]["sha256"] = "a" * 64
            verify()
            planned.append(planned[0])
            with self.assertRaisesRegex(ValueError, "skip or change"):
                verify()

    def test_offline_resolution_must_select_exact_hashes_and_ignore_pip_environment(
        self,
    ):
        def simulate(command, *, cwd, env, **kwargs):
            self.assertNotIn("PIP_FIND_LINKS", env)
            self.assertIn("--no-index", command)
            self.assertIn("--only-binary=:all:", command)
            self.assertIn("--ignore-installed", command)
            self.assertNotIn("--require-virtualenv", command)
            self.assertIn("--require-hashes", command)
            self.assertIn("--dry-run", command)
            path = Path(command[command.index("--report") + 1])
            path.write_text(
                json.dumps(
                    {
                        "install": [
                            {
                                "metadata": {"name": "sample"},
                                "download_info": {
                                    "archive_info": {"hashes": {"sha256": "a" * 64}}
                                },
                            }
                        ]
                    }
                )
            )
            return subprocess.CompletedProcess(command, 0)

        rows = [{"name": "sample", "sha256": "a" * 64}]
        with (
            patch.dict("os.environ", PIP_FIND_LINKS="https://example.invalid"),
            patch.object(kit.subprocess, "run", side_effect=simulate),
        ):
            kit.check_resolution(Path.cwd(), rows)
            with self.assertRaises(ValueError):
                kit.check_resolution(Path.cwd(), [dict(rows[0], sha256="b" * 64)])
        with (
            patch.object(
                kit.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(
                    [], 1, stderr=b"No module named pip"
                ),
            ),
            self.assertRaisesRegex(ValueError, "virtual environment"),
        ):
            kit.check_resolution(Path.cwd(), rows)


@unittest.skipUnless(
    shutil.which("ssh-keygen"), "OpenSSH signature checks require ssh-keygen"
)
class SignedKitTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        source = root / "release"
        source.mkdir()
        deps = root / "download"
        deps.mkdir()
        sample = wheel("sample", "1.0")
        materials = {"buyer.lock": pin(sample), "buyer-notices.txt": b"test notices"}
        self.dep = "sample-1.0-py3-none-any.whl"
        (deps / self.dep).write_bytes(sample)
        for name in candidate.names(VERSION):
            (source / name).write_bytes(b"fixture")
        (source / distribution(VERSION)[0]).write_bytes(wheel("idta_smt", VERSION))
        record = {
            "version": VERSION,
            "format": 3,
            "platform": "linux/amd64",
            "commit": COMMIT,
            "buyerMaterials": {k: wheels.digest(v) for k, v in materials.items()},
        }
        (source / "candidate.json").write_text(json.dumps(record))
        sums = source / candidate.SUMS
        sums.write_bytes(candidate.checksums(source, VERSION))
        key = root / "fixture"
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "fixture", "-f", key],
            check=True,
        )
        policy = root / "signers"
        policy.write_text(
            f'{PRINCIPAL} namespaces="{candidate.NAMESPACE}" '
            + key.with_suffix(".pub").read_text()
        )
        subprocess.run(
            [
                "ssh-keygen",
                "-q",
                "-Y",
                "sign",
                "-f",
                key,
                "-n",
                candidate.NAMESPACE,
                sums,
            ],
            check=True,
        )
        self.trust = {
            "version": VERSION,
            "commit": COMMIT,
            "image_platform": "linux/amd64",
            "identity": PRINCIPAL,
            "signers": policy,
        }
        self.folder = root / "kit"
        # This small fixture omits the OCI image reconstruction only.
        with (
            patch.object(candidate, "_evidence", return_value={}),
            patch.object(kit, "buyer_materials", return_value=materials),
        ):
            prepared = kit.prepare(source, deps, self.folder, TARGET, **self.trust)
        self.approved = prepared["inventorySha256"]
        self.assertEqual(prepared["wheels"], 2)

    def receive(self, target=TARGET, **override):
        with (
            patch.object(kit, "local_target", return_value=target),
            patch.object(kit, "check_resolution") as resolve,
        ):
            result = kit.verify(
                self.folder, self.approved, **{**self.trust, **override}
            )
            resolve.assert_called_once()
            self.assertIs(
                resolve.call_args.kwargs.get("before_install", False),
                override.get("before_install", False),
            )
            return result

    def test_install_plan_and_transfer_audit_are_distinct(self):
        self.assertNotIn("installationPlan", self.receive())
        self.assertEqual(
            self.receive(before_install=True)["installationPlan"], "all wheels selected"
        )

    def test_subset_and_separate_target(self):
        self.assertEqual(self.receive()["target"], TARGET)
        self.assertFalse(any(self.folder.rglob("*.oci.tar")))
        self.assertEqual(len(list((self.folder / "wheels").iterdir())), 2)
        for change in (
            {"target": "linux/amd64/cp314"},
            {"target": "linux/arm64/cp311"},
            {"version": "1.0.0"},
            {"commit": "a" * 40},
            {"image_platform": "linux/arm64"},
            {"signers": self.folder / "buyer.lock"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.receive(**change)
        with self.assertRaises(subprocess.CalledProcessError):
            self.receive(identity="different@example.invalid")

    def test_modified_files_are_refused_before_resolution(self):
        names = [
            *sorted(kit.FILES - {"wheels"}),
            "wheels/" + self.dep,
            "wheels/" + distribution(VERSION)[0],
        ]
        for name in names:
            path = self.folder / name
            original = path.read_bytes()
            # Change a byte, including signed documents, the pins and rendered instructions.
            path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
            with (
                self.subTest(name=name),
                self.assertRaises((ValueError, subprocess.CalledProcessError)),
            ):
                self.receive()
            path.write_bytes(original)
        self.receive()

    def test_inventory_must_come_from_review_and_be_reconstructed(self):
        self.approved = "1" * 64
        with self.assertRaisesRegex(ValueError, "independently approved"):
            self.receive()
        file = self.folder / "inventory.json"
        file.write_bytes(file.read_bytes() + b"\n")
        self.approved = wheels.digest(file.read_bytes())
        with self.assertRaisesRegex(ValueError, "inventory.json"):
            self.receive()

    def test_refuse_added_missing_and_linked_files(self):
        extra = self.folder / "instructions"
        extra.write_bytes(b"test")
        with self.assertRaises(ValueError):
            self.receive()
        extra.unlink()
        item = self.folder / "wheels" / self.dep
        copy = self.folder.parent / self.dep
        item.rename(copy)
        with self.assertRaises(ValueError):
            self.receive()
        try:
            item.symlink_to(copy)
        except OSError:
            self.skipTest("Links unavailable on this system")
        with self.assertRaises(ValueError):
            self.receive()
