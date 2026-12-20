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

    def assert_bindings(self, services, management="127.0.0.1"):
        expected = {
            "mnestix": 3000, "basyx-aas-server": 4001, "basyx-registry": 4002,
            "dtr": 4003, "edc-control-plane": 19192, "edc-data-plane": 19291,
            "vault": 8200, "postgres-dataspace": 5432, "plc4x-bridge": 8090,
        }
        for name, target in expected.items():
            with self.subTest(service=name, target=target):
                bindings = services[name]["ports"]
                self.assertIn(target, [port["target"] for port in bindings])
                for port in bindings:
                    host = management if (name, port["target"]) == ("edc-control-plane", 19192) else "127.0.0.1"
                    self.assertEqual(port.get("host_ip"), host)

    def test_local_endpoints_bind_only_to_loopback_by_default(self):
        self.assert_bindings(self.services())

    def test_explicit_bind_address_does_not_change_other_services(self):
        self.assert_bindings(self.services(EDC_MANAGEMENT_HOST_BIND="192.0.2.31"), "192.0.2.31")

    def test_mnestix_probes_its_ipv4_listener(self):
        # BusyBox on this image prefers ::1 for localhost. Next listens on 0.0.0.0.
        health = self.services()["mnestix"]["healthcheck"]["test"]
        self.assertIn("http://127.0.0.1:3000", health)
