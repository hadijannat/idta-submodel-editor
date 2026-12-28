# SPDX-License-Identifier: MPL-2.0
"""Exercise the data and access checks without requiring a Docker daemon."""

import hashlib
import unittest
from unittest.mock import patch

import identity_recovery as recovery
from cryptography.fernet import Fernet


class RecoveryTest(unittest.TestCase):
    def test_compare_access_before_reopening(self):
        old = {"author": True, "old": False, "departed": True}
        approved = dict(old, departed=False)
        self.assertEqual(recovery.pending(old, approved), ["departed"])
        self.assertEqual(recovery.pending(approved, approved), [])
        self.assertTrue(old["departed"])
        with self.assertRaisesRegex(ValueError, "re-enable"):
            recovery.pending(approved, old)

    def test_account_set_must_be_exact_and_unambiguous(self):
        current = {"author": True, "old": False}
        for other in (
            {"author": True},
            dict(current, extra=False),
            dict(current, old=0),
            dict(current, author="true"),
        ):
            with self.subTest(other=other), self.assertRaises(ValueError):
                recovery.pending(current, other)

    def test_only_the_expected_complete_encrypted_backup_can_be_used(self):
        key = Fernet(Fernet.generate_key())
        test = b"PGDMP synthetic checking bytes"
        payload = key.encrypt(test)
        receipt = hashlib.sha256(payload).digest()
        self.assertEqual(recovery.open_backup(payload, receipt, key), test)
        with self.assertRaisesRegex(ValueError, "receipt"):
            recovery.open_backup(payload[:-1], receipt, key)
        with self.assertRaisesRegex(ValueError, "opened"):
            recovery.open_backup(payload, receipt, Fernet(Fernet.generate_key()))
        other = key.encrypt(b"not an archive")
        with self.assertRaisesRegex(ValueError, "PostgreSQL"):
            recovery.open_backup(other, hashlib.sha256(other).digest(), key)

    def test_stale_recovery_point_cannot_stop_a_running_service(self):
        lab = recovery.IdentityLab()
        lab.checkpoint_time = 100
        with (
            patch.object(recovery, "web_log", return_value=""),
            patch.object(recovery.time, "monotonic", return_value=1001),
            patch.object(lab, "stop") as stop,
        ):
            with self.assertRaisesRegex(RuntimeError, "too old"):
                lab.replace_identity()
            stop.assert_not_called()

    def test_recovery_operator_cannot_modify_a_normal_author(self):
        lab = recovery.IdentityLab()
        with patch.object(lab, "_operator") as service:
            with self.assertRaises(ValueError):
                lab.disable("author")
            service.assert_not_called()
