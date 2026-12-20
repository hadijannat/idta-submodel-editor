# SPDX-License-Identifier: MPL-2.0
"""Check the rendered host bindings without pulling or starting any image."""

import json
import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class LocalEndpoints(unittest.TestCase):
    def services(self, **overrides):
        result = subprocess.run(
            [
                "docker", "compose", "--env-file", os.devnull, "--profile", "dataspace", "--profile", "mnestix",
                "--profile", "plc", "config", "--format", "json",
            ],
            cwd=ROOT, check=True, capture_output=True,
            env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], **overrides},
        )
        return json.loads(result.stdout)["services"]

    def bindings(self, **overrides):
        return {
            port["target"]: port.get("host_ip")
            for service in self.services(**overrides).values()
            for port in service.get("ports", [])
        }

    def test_local_endpoints_bind_only_to_loopback_by_default(self):
        bindings = self.bindings()
        for port in (3000, 4001, 4002, 4003, 19192, 19291, 8200, 5432, 8090):
            with self.subTest(port=port):
                self.assertEqual(bindings[port], "127.0.0.1")

    def test_explicit_bind_address_does_not_change_other_services(self):
        bindings = self.bindings(EDC_MANAGEMENT_HOST_BIND="192.0.2.31")
        self.assertEqual(bindings[19192], "192.0.2.31")
        self.assertEqual(bindings[4001], "127.0.0.1")
        self.assertEqual(bindings[19291], "127.0.0.1")

    def test_mnestix_probes_its_ipv4_listener(self):
        # BusyBox on this image prefers ::1 for localhost. Next listens on 0.0.0.0.
        health = self.services()["mnestix"]["healthcheck"]["test"]
        self.assertIn("http://127.0.0.1:3000", health)
