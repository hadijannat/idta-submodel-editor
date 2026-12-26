# SPDX-License-Identifier: MPL-2.0
"""Administrative evidence cannot be inferred from a protected ref alone."""

import json
import subprocess
import unittest
from copy import deepcopy
from unittest.mock import patch

import release_policy as policy


def rule(number):
    create = number == 1
    return {
        "id": number,
        "enforcement": "active",
        "target": "tag",
        "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
        "source": policy.REPOSITORY,
        "source_type": "Repository",
        "bypass_actors": [
            {"actor_type": "RepositoryRole", "actor_id": 5, "bypass_mode": "always"}
        ]
        if create
        else [],
        "rules": [{"type": "creation"}]
        if create
        else [{"type": "deletion"}, {"type": "update"}],
    }


class ReleasePolicyTest(unittest.TestCase):
    def setUp(self):
        self.repo = {
            "permissions": {"admin": True},
            "full_name": policy.REPOSITORY,
            "default_branch": "main",
            "archived": False,
        }
        self.main = {"protected": True, "name": "main", "commit": {"sha": "a" * 40}}
        self.settings = {"enabled": True}
        self.rules = [rule(1), rule(2)]
        self.pages = [[deepcopy(self.rules[0])], [deepcopy(self.rules[1])]]

        def read(path, *, pages=False):
            if path == "/rulesets?includes_parents=true&per_page=100":
                self.assertTrue(pages)
                return self.pages
            self.assertFalse(pages)
            return {
                "": self.repo,
                "/branches/main": self.main,
                "/immutable-releases": self.settings,
                "/rulesets/1?includes_parents=true": self.rules[0],
                "/rulesets/2?includes_parents=true": self.rules[1],
            }[path]

        self.enterContext(patch.object(policy, "read", side_effect=read))

    def test_exact_approved_profile(self):
        self.rules[1]["rules"][1]["parameters"] = {
            "update_allows_fetch_and_merge": False
        }
        result = policy.assess()
        self.assertTrue(result["matchesApprovedControls"])
        self.assertEqual(
            result["rulesets"],
            [{"id": 1, "control": "adminCreation"}, {"id": 2, "control": "noChanges"}],
        )
        self.assertNotIn("actor", json.dumps(result))

    def test_never_infer_missing_or_contradictory_permissions(self):
        for i, k, v in (
            (0, "bypass_actors", []),
            (1, "bypass_actors", policy.ADMINS),
            (0, "bypass_actors", [{**policy.ADMINS[0], "actor_id": 4}]),
            (0, "bypass_actors", [{**policy.ADMINS[0], "actor_type": "Integration"}]),
            (0, "source", "another/repo"),
            (0, "source_type", "Organization"),
            (1, "rules", [{"type": "deletion"}]),
            (1, "rules", [{"type": "update"}]),
            (
                1,
                "rules",
                [
                    {
                        "type": "update",
                        "parameters": {"update_allows_fetch_and_merge": True},
                    },
                    {"type": "deletion"},
                ],
            ),
            (
                0,
                "conditions",
                {
                    "ref_name": {
                        "include": ["refs/tags/v*"],
                        "exclude": ["refs/tags/v1.*"],
                    }
                },
            ),
        ):
            with self.subTest(field=k), patch.dict(self.rules[i], {k: v}):
                self.assertFalse(policy.assess()["matchesApprovedControls"])
        for r in self.rules:
            with patch.dict(r):
                r.pop("bypass_actors")
                self.assertFalse(policy.assess()["matchesApprovedControls"])
        for obj, key in [(self.settings, "enabled"), (self.main, "protected")]:
            for value in (False, 1, "true"):
                with patch.dict(obj, {key: value}):
                    self.assertFalse(policy.assess()["matchesApprovedControls"])

    def test_missing_or_unstable_sources(self):
        with patch.dict(self.repo, permissions={}), self.assertRaises(ValueError):
            policy.assess()
        with (
            patch.dict(self.rules[0], enforcement="evaluate"),
            self.assertRaises(ValueError),
        ):
            policy.assess()
        self.pages = [[self.rules[0]]]
        self.assertFalse(policy.assess()["matchesApprovedControls"])
        self.pages.append(self.pages[0])
        with self.assertRaises(ValueError):
            policy.assess()


class ReadOnlyTest(unittest.TestCase):
    def test_fixed_upstream_and_get(self):
        with patch.object(
            subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"[]")
        ) as run:
            self.assertEqual(policy.read("/rulesets", pages=True), [])
            arguments = run.call_args.args[0]
            self.assertEqual(
                arguments[:6],
                ["gh", "api", "--hostname", "github.com", "--method", "GET"],
            )
            self.assertEqual(
                arguments[-1], "repos/hadijannat/idta-submodel-editor/rulesets"
            )
            self.assertIn("--paginate", arguments)
            self.assertIn("--slurp", arguments)
