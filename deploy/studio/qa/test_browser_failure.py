# SPDX-License-Identifier: MPL-2.0
"""Only known rehearsal stages, numeric statuses and local line numbers may escape."""

import re
import unittest
from pathlib import Path

import rehearse


class BrowserFailureTests(unittest.TestCase):
    def test_denial_has_location_without_identity_or_callback(self):
        message = rehearse.browser_failure(
            "Checking account without a role\n"
            "Checking monitor account\n"
            "Sign-in step authentication 302\n"
            "page.waitForResponse: timeout at https://localhost/login?code=private\n"
            "    at enterAs (file:///home/runner/private/studio-web-lab.mjs:162:12)\n"
            "    at login (/qa/scripts/qualify-studio-web.mjs:129:17)\n"
            "Authorization: Bearer private\n"
        )
        self.assertEqual(
            message,
            "Checking monitor account failed. Sign-in step authentication 302."
            " See studio-web-lab.mjs line 162. Inspect the local synthetic run.",
        )

    def test_other_text_including_forged_markers_never_passes_through(self):
        for message in (
            "Checking private credentials",
            "Sign-in step exchange 200 private",
            "Sign-in step private 403",
            "Sign-in step session 999",
            "Sign-in step submit?state=private",
            "    at /scripts/private.mjs:14:1",
            "    at /scripts/studio-keyboard.mjs:123456:42",
            "    at /scripts/studio-keyboard.mjs:77:42?code=private",
            "invalid input\nChecking monitor account (private)",
        ):
            with self.subTest(message=message):
                self.assertEqual(
                    rehearse.browser_failure(message),
                    "Browser start failed. Inspect the local synthetic run.",
                )

    def test_issuer_navigation_has_only_fixed_diagnostics(self):
        for state in ("pending", "failed", "503"):
            with self.subTest(state=state):
                result = rehearse.browser_failure(
                    "Checking account without a role\n"
                    "Sign-in step discovery 200\n"
                    f"Sign-in step authorization {state}\n"
                    "Sign-in step authorization failed https://issuer/?state=private\n"
                    "Sign-in step authorization pending?code=private\n"
                    "Sign-in step session pending\n"
                )
                self.assertEqual(
                    result,
                    "Checking account without a role failed."
                    f" Sign-in step authorization {state}. Inspect the local synthetic run.",
                )

    def test_submission_state_excludes_issuer_and_form_values(self):
        for state in ("pending", "failed", "302"):
            with self.subTest(state=state):
                result = rehearse.browser_failure(
                    "Checking account without a role\n"
                    "Sign-in step submit\n"
                    f"Sign-in step authentication {state}\n"
                    "Sign-in step authentication failed?state=private\n"
                    "Sign-in step authentication pending private\n"
                    "Sign-in step session pending\n"
                    "    at enterAs (/qa/scripts/studio-web-lab.mjs:183:7)\n"
                )
                self.assertEqual(
                    result,
                    "Checking account without a role failed."
                    f" Sign-in step authentication {state}."
                    " See studio-web-lab.mjs line 183. Inspect the local synthetic run.",
                )

    def test_stage_changes_reset_status(self):
        message = rehearse.browser_failure(
            "Checking account without a role\nSign-in step submit\n"
            "Checking buyer issuance\n    at /qa/scripts/studio-keyboard.mjs:87:5"
        )
        self.assertEqual(
            message,
            "Checking buyer issuance failed. See studio-keyboard.mjs line 87."
            " Inspect the local synthetic run.",
        )

    def test_all_named_stages_are_known(self):
        script = Path(
            rehearse.FRONTEND, "scripts", "qualify-studio-web.mjs"
        ).read_text()
        stages = set(re.findall(r"progress\('([^']+)'\)", script))
        self.assertEqual(
            stages | {"account without a role", "monitor account"}, rehearse._STEPS
        )
