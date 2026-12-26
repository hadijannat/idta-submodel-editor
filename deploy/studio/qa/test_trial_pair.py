# SPDX-License-Identifier: MPL-2.0
"""Only two distinct local copies may be reported as a paired trial."""

import socket
import unittest
from contextlib import ExitStack
from unittest.mock import patch

from lab import LOOPBACK, Lab
from trial_pair import service


class PairTest(unittest.TestCase):
    def test_gateway_only_sends_to_next_local_copy_without_duplicate_bytes(self):
        lab = Lab()
        with ExitStack() as stack:
            peers = []

            def launch(image, *, paired_port, peer=False):
                self.assertEqual(image, "test")
                self.assertEqual(peer, bool(peers))
                listener = stack.enter_context(
                    socket.create_server((LOOPBACK, paired_port))
                )
                listener.settimeout(3)
                peers.append(listener)

            with (
                patch.object(lab, "start_web", side_effect=launch),
                service(lab, "test", True),
            ):
                self.assertEqual(len(peers), 2)
                for i in range(4):
                    data = bytes([i, 0, 9, 13, 255])
                    with socket.create_connection(
                        (LOOPBACK, lab.web_port), timeout=3
                    ) as client:
                        client.sendall(data)
                        connection, _ = peers[i % 2].accept()
                        with connection:
                            connection.settimeout(3)
                            self.assertEqual(
                                connection.makefile("rb").read(len(data)), data
                            )
                            connection.sendall(data[::-1])
                            self.assertEqual(
                                client.makefile("rb").read(len(data)), data[::-1]
                            )
            with self.assertRaises(OSError):
                socket.create_connection((LOOPBACK, lab.web_port), timeout=1)

    def test_direct_service_is_still_the_default(self):
        lab = Lab()
        with patch.object(lab, "start_web") as start, service(lab, "test", False):
            start.assert_called_once_with("test")

    def test_reject_ambiguous_destinations(self):
        lab = Lab()
        for bad in (True, 443, "80", 65536):
            with self.assertRaises(ValueError):
                lab.start_web("test", paired_port=bad)
        with self.assertRaises(ValueError):
            lab.start_web("test", peer=True)
        with (
            patch.object(lab, "start_web"),
            patch("trial_pair._port", return_value=23456),
            self.assertRaises(RuntimeError),
            service(lab, "test", True),
        ):
            self.fail("Duplicate destinations are not a pair.")
