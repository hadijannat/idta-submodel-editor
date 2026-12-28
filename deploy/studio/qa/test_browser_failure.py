# SPDX-License-Identifier: MPL-2.0
"""Only known rehearsal stages, numeric statuses and local line numbers may escape."""

import io
import re
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
import rehearse


class RotationHandshakeTests(unittest.TestCase):
    def setUp(self):
        self.lab = Mock()
        self.process = Mock()
        self.process.stdin = io.StringIO()
        self.process.communicate.return_value = (
            "",
            "Checking signing key replacement in the synthetic realm\n"
            "Sign-in step authorization timeout\n"
            "https://login.invalid/callback?code=private\n"
            "    at /qa/scripts/qualify-studio-web.mjs:402:4\n",
        )

    def rotate(self, line):
        self.process.stdout = io.StringIO(line)
        with patch("rehearse.selectors.DefaultSelector") as selector:
            selector.return_value.__enter__.return_value.select.return_value = [1]
            rehearse._rotate(self.lab, self.process)

    def test_browser_exit_before_rotation_keeps_only_safe_diagnostics(self):
        with self.assertRaises(RuntimeError) as failure:
            self.rotate("")
        self.assertEqual(
            str(failure.exception),
            "Checking signing key replacement in the synthetic realm failed."
            " Sign-in step authorization timeout."
            " See qualify-studio-web.mjs line 402. Inspect the local synthetic run.",
        )
        self.lab.replace_identity.assert_not_called()
        self.assertEqual(self.process.stdin.getvalue(), "")

    def test_exit_timeout_cannot_leak_browser_output_or_issue_a_command(self):
        self.process.communicate.side_effect = subprocess.TimeoutExpired(
            ["node"], 5, stderr="private"
        )
        with self.assertRaisesRegex(RuntimeError, "^The browser closed its output"):
            self.rotate("")
        self.lab.replace_identity.assert_not_called()
        self.assertEqual(self.process.stdin.getvalue(), "")

    def test_invalid_messages_never_trigger_rotation(self):
        for line in (
            "partial",
            "null\n",
            '{"event":"other"}\n',
            '{"event":"replace-identity","extra":1}\n',
        ):
            with (
                self.subTest(line=line),
                self.assertRaisesRegex(RuntimeError, "^The browser is not ready"),
            ):
                self.rotate(line)
        self.lab.replace_identity.assert_not_called()
        self.assertEqual(self.process.stdin.getvalue(), "")

    def test_browser_receives_acknowledgement_only_after_readiness(self):
        with patch("rehearse.require_login_form") as ready:
            self.rotate('{"event":"replace-identity"}\n')
        self.lab.replace_identity.assert_called_once_with()
        ready.assert_called_once_with(self.lab)
        self.assertEqual(self.process.stdin.getvalue(), '{"event":"identity-ready"}\n')


class IssuerFormTests(unittest.TestCase):
    def setUp(self):
        self.lab = SimpleNamespace(
            origin="https://localhost:4321", login_port=8443, trust=object()
        )

    def test_form_probe_is_one_local_get_without_credentials_or_redirects(self):
        response = httpx.Response(
            200,
            headers={"content-type": "text/html;charset=utf-8"},
            content=b'<form id="kc-form-login"><input name="username">'
            b'<input name="password" type="password"></form>',
        )
        with patch.object(httpx, "get", return_value=response) as get:
            rehearse.require_login_form(self.lab)
        get.assert_called_once()
        args, kwargs = get.call_args
        self.assertEqual(
            args, ("https://127.0.0.1:8443/realms/site/protocol/openid-connect/auth",)
        )
        self.assertIs(kwargs["verify"], self.lab.trust)
        self.assertFalse(kwargs["trust_env"])
        self.assertFalse(kwargs["follow_redirects"])
        self.assertEqual(kwargs["headers"], {"Host": "login.studio.localhost:8443"})
        self.assertNotIn("auth", kwargs)
        self.assertNotIn("cookies", kwargs)
        params = dict(kwargs["params"])
        self.assertRegex(params.pop("code_challenge"), r"^[A-Za-z0-9_-]{43}$")
        self.assertEqual(
            params,
            {
                "client_id": "studio-web",
                "response_type": "code",
                "scope": "openid",
                "prompt": "login",
                "redirect_uri": "https://localhost:4321/studio-assets/signed-in.html",
                "code_challenge_method": "S256",
            },
        )

    def test_discovery_or_error_pages_do_not_count_as_login_readiness(self):
        for status, content_type, body in (
            (302, "text/html", b"private redirect"),
            (503, "text/html", b"private server error"),
            (200, "application/json", b'{"issuer":"private"}'),
            (200, "text/html", b"<html>not ready</html>"),
            (200, "text/html", b'<form id="kc-form-login"><input name="username">'),
        ):
            response = httpx.Response(
                status, headers={"content-type": content_type}, content=body
            )
            with (
                self.subTest(status=status),
                patch.object(httpx, "get", return_value=response) as get,
            ):
                with self.assertRaisesRegex(
                    RuntimeError, "^The synthetic sign-in form was not ready\\.$"
                ):
                    rehearse.require_login_form(self.lab)
                get.assert_called_once()

    def test_private_request_details_stay_out_of_probe_failures(self):
        with patch.object(
            httpx, "get", side_effect=httpx.ConnectError("private")
        ) as get:
            with self.assertRaisesRegex(
                RuntimeError, "^The synthetic sign-in form was unreachable\\.$"
            ):
                rehearse.require_login_form(self.lab)
            get.assert_called_once()


class BrowserFailureTests(unittest.TestCase):
    def test_authorization_transport_has_only_fixed_diagnostics(self):
        for state in (
            "aborted",
            "closed",
            "reset",
            "refused",
            "dns",
            "tls",
            "protocol",
            "timeout",
            "empty-response",
            "network-changed",
            "unreachable",
            "blocked",
            "request-failed",
            "navigation-failed",
        ):
            result = rehearse.browser_failure(
                f"Checking account without a role\nSign-in step authorization {state}\n"
                "Sign-in step authorization reset https://issuer/?state=private\n"
                "Sign-in step authorization reset?code=private\n"
                "Sign-in step authentication aborted\n"
                "Sign-in step authorization request-failed https://private.invalid\n"
                "Sign-in step authorization network-changed?code=private\n"
                "Sign-in step authentication navigation-failed\n"
            )
            self.assertEqual(
                result,
                "Checking account without a role failed."
                f" Sign-in step authorization {state}. Inspect the local synthetic run.",
            )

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

    def test_pre_form_diagnostics_are_closed_to_unknown_values(self):
        for stage in (
            "popup opening",
            "popup closed",
            "popup timeout",
            "popup navigation-failed",
            "discovery pending",
            "discovery GET refused",
            "discovery GET empty-response",
            "discovery GET request-failed",
            "discovery GET dns",
            "discovery GET reset",
            "discovery 503",
        ):
            with self.subTest(stage=stage):
                line = f"Sign-in step {stage}"
                self.assertEqual(
                    rehearse.browser_failure(
                        f"{line}\n{line}?state=private\n{line} private\n"
                    ),
                    f"Browser start failed. {line}. Inspect the local synthetic run.",
                )

    def test_popup_and_discovery_details_never_pass_through(self):
        for value in (
            "popup private",
            "popup navigation-failed?state=private",
            "discovery POST reset",
            "discovery GET 503",
            "discovery GET failed https://issuer/",
            "discovery GET net::ERR_ABORTED",
            "discovery GET navigation-failed",
            "discovery GET unknown",
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    rehearse.browser_failure(f"Sign-in step {value}"),
                    "Browser start failed. Inspect the local synthetic run.",
                )

    def test_authentication_post_has_a_closed_vocabulary(self):
        for state in (
            "aborted",
            "closed",
            "reset",
            "refused",
            "dns",
            "tls",
            "protocol",
            "timeout",
            "empty-response",
            "network-changed",
            "unreachable",
            "blocked",
            "request-failed",
        ):
            with self.subTest(state=state):
                label = f"Sign-in step authentication POST {state}"
                result = rehearse.browser_failure(
                    "Checking account without a role\n"
                    f"{label}\n"
                    "Sign-in step authentication POST reset?state=private\n"
                    "    at enterAs (/qa/scripts/studio-web-lab.mjs:211:7)\n"
                )
                self.assertEqual(
                    result,
                    "Checking account without a role failed."
                    f" {label}. See studio-web-lab.mjs line 211."
                    " Inspect the local synthetic run.",
                )

    def test_authentication_post_excludes_parameters_and_other_methods(self):
        for state in (
            "POST aborted private",
            "POST dns?state=private",
            "POST navigation-failed",
            "POST net::ERR_ABORTED",
            "POST unknown",
            "GET reset",
            "POST 200",
            "POST tls https://issuer.invalid",
        ):
            with self.subTest(state=state):
                result = rehearse.browser_failure(
                    "Checking account without a role\n"
                    "Sign-in step authentication pending\n"
                    f"Sign-in step authentication {state}\n"
                )
                self.assertEqual(
                    result,
                    "Checking account without a role failed."
                    " Sign-in step authentication pending."
                    " Inspect the local synthetic run.",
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
