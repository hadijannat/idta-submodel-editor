# SPDX-License-Identifier: MPL-2.0
"""Verify the boundary between the local driver and a disposable worker."""

import subprocess
import unittest
from unittest.mock import Mock, call, patch

from lab import Lab
from notification_sink import ROUTES, TOKENS, Receiver


class PrivateInputTest(unittest.TestCase):
    def setUp(self):
        self.lab = Lab()
        self.cid = "a" * 64
        self.start = self.enterContext(
            patch.object(self.lab, "_run", return_value=self.cid)
        )
        self.send = self.enterContext(patch("lab.subprocess.run"))
        self.docker = self.enterContext(patch("lab.docker", return_value=self.lab.id))

    def launch(self, *lines):
        return self.lab._start_private(
            "--read-only",
            image="pinned-fixture",
            uid=1000,
            prepare="IFS= read -r first; IFS= read -r second",
            lines=lines,
            command=("fixture", "--local"),
        )

    def test_only_stdin_contains_the_input(self):
        lines = ("synthetic-value", 'second with "quotes" and $symbols')
        self.assertEqual(self.launch(*lines), self.cid)
        creation = self.start.call_args.args
        transfer = self.send.call_args.args[0]
        self.assertIn("--read-only", creation)
        self.assertIn("--tmpfs", creation)
        self.assertIn("uid=1000,mode=0700", creation[creation.index("--tmpfs") + 1])
        self.assertEqual(transfer[:4], ["docker", "exec", "-i", self.cid])
        for value in lines:
            self.assertNotIn(value, " ".join((*creation, *transfer)))
        options = self.send.call_args.kwargs
        self.assertEqual(options["input"], ("\n".join(lines) + "\n").encode())
        self.assertEqual(options["stdout"], subprocess.DEVNULL)
        self.assertEqual(options["stderr"], subprocess.DEVNULL)
        self.assertTrue(options["check"])
        self.assertGreater(options["timeout"], 0)
        self.docker.assert_not_called()

    def test_empty_or_multi_line_fields_do_not_start_a_worker(self):
        for values in ((), ("",), ("a\nb",), ("a\rb",), ("a\0b",)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.launch(*values)
        self.start.assert_not_called()
        self.send.assert_not_called()

    def test_timeout_removes_only_the_new_owned_worker(self):
        self.send.side_effect = subprocess.TimeoutExpired("docker", 30)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.launch("one", "two")
        self.assertEqual(
            self.docker.call_args_list,
            [
                call("inspect", "-f", '{{index .Config.Labels "studio.qa"}}', self.cid),
                call("rm", "-f", self.cid),
            ],
        )

    def test_transfer_failure_cannot_remove_another_lab(self):
        self.send.side_effect = subprocess.CalledProcessError(1, ["docker"])
        self.docker.return_value = "different-lab"
        with self.assertRaisesRegex(RuntimeError, "owner"):
            self.launch("one", "two")
        self.docker.assert_called_once()
        self.assertEqual(self.docker.call_args.args[0], "inspect")


class DestinationTest(unittest.TestCase):
    def test_credentials_have_distinct_fixed_destinations(self):
        self.assertEqual(set(TOKENS), set(ROUTES))
        self.assertEqual(str(TOKENS["/operations"]), "/run/studio/operations-token")
        self.assertEqual(str(TOKENS["/access"]), "/run/studio/access-token")

    def test_unknown_destination_stops_before_reading_any_key(self):
        request = Mock(path="/unknown")
        with patch("notification_sink.Path.read_text") as read:
            Receiver.do_POST(request)
        read.assert_not_called()
        request.reply.assert_called_once_with(404)
