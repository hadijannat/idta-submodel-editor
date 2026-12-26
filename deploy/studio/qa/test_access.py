# SPDX-License-Identifier: MPL-2.0
"""Evidence for the managed route and permission matrix."""

import json
import re
import unittest
from unittest.mock import patch

import access


def capture():
    checks = {}
    witness = []
    actions = access.matrix()
    for name in access.ACCOUNTS:
        checks[name] = {}
        for op in actions:
            request = f"{len(witness):032x}"
            status = access.expected(name, op)
            checks[name][op["id"]] = {"request": request, "status": status}
            path = op["path"].split("?")[0]
            witness.append(
                {
                    "request": request,
                    "method": op["method"],
                    "route": re.sub(
                        r"/(guides|requirements/fields)/[^/]+$", r"/\1/{code}", path
                    ),
                    "status": status,
                }
            )
    return checks, witness


class AccessTest(unittest.TestCase):
    def test_signed_in_and_signed_out_profiles(self):
        report = access.reconcile(*capture())
        self.assertEqual(report["statuses"], {"200": 59, "401": 22, "403": 73})
        self.assertEqual(report["requests"], 154)
        rows = report["byAccount"]
        self.assertEqual(rows["monitor"]["metrics"], 200)
        self.assertEqual(rows["full"]["metrics"], 403)
        self.assertEqual(rows["issue"]["request"], 200)
        self.assertEqual(rows["issue"]["open"], 403)
        self.assertEqual(rows["inspect"]["send"], 403)
        self.assertEqual(rows["author"]["inspect"], 403)
        self.assertEqual(rows["denied"]["request"], 403)

    def test_partial_or_repeated_observations(self):
        for fault in ("omit", "extra", "reuse", "missing", "account", "action", "id"):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                checks, witness = capture()
                if fault == "omit":
                    witness.pop()
                elif fault == "extra":
                    witness.append(witness[1])
                elif fault == "reuse":
                    checks["author"]["draft"] = checks["author"]["delivery"]
                elif fault == "missing":
                    checks["anonymous"]["session"]["request"] = None
                elif fault == "account":
                    del checks["denied"]
                elif fault == "action":
                    del checks["inspect"]["plant"]
                else:
                    checks["anonymous"]["session"]["request"] = "bad-id"
                    witness[0]["request"] = "bad-id"
                access.reconcile(checks, witness)

    def test_even_matching_witnesses_cannot_override_the_policy(self):
        checks, witness = capture()
        entry = checks["inspect"]["open"]
        entry["status"] = 200
        next(r for r in witness if r["request"] == entry["request"])["status"] = 200
        with self.assertRaises(ValueError):
            access.reconcile(checks, witness)

    def test_witness_must_match_action(self):
        for key, value in (
            ("method", "POST"),
            ("route", "/ops/metrics"),
            ("status", 403),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                checks, witness = capture()
                witness[0][key] = value
                access.reconcile(checks, witness)

    def test_unsafe_targets_and_unknown_grants_are_rejected_before_login(self):
        for key, value in (
            ("path", "//example.invalid/api"),
            ("path", "/api/../../ops/metrics"),
            ("path", "/api/studio#ignore"),
            ("path", "/api/studio%2ftemplates"),
            ("roles", ["denied"]),
            ("roles", ["issue", "issue"]),
            ("roles", []),
            ("id", "metrics"),
            ("method", "DELETE"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                data = json.loads(access.ACCESS.read_bytes())
                data["operations"][0][key] = value
                with patch.object(access, "ACCESS") as file:
                    file.read_bytes.return_value = json.dumps(data).encode()
                    access.matrix()
