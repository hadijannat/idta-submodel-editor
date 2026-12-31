# SPDX-License-Identifier: MPL-2.0
"""Only known rehearsal stages, numeric statuses and local line numbers may escape."""

import io
import os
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

    def test_rotation_checks_the_new_network_before_releasing_chromium(self):
        events = []
        for engine in ("chromium", "firefox", "webkit"):
            events.clear()
            lab = Mock(client="c" * 64)
            lab.replace_identity.side_effect = lambda: events.append("replace")
            child = Mock()
            child.stdout = io.StringIO('{"event":"replace-identity"}\n')
            child.communicate.return_value = ("{}", "")
            child.returncode = 0

            def write(line):
                events.append("ready" if "identity-ready" in line else "launch")

            child.stdin.write.side_effect = write
            with (
                self.subTest(engine=engine),
                patch("rehearse.lab_config", return_value={}),
                patch("rehearse.subprocess.Popen") as start,
                patch("rehearse.selectors.DefaultSelector") as selector,
                patch(
                    "rehearse.require_login_form",
                    side_effect=lambda _: events.append("issuer"),
                ),
                patch(
                    "rehearse._wait_for_browser_network",
                    side_effect=lambda **kwargs: events.append("network"),
                ),
            ):
                start.return_value.__enter__.return_value = child
                selector.return_value.__enter__.return_value.select.return_value = [1]
                rehearse.browser(lab, rotate=True, engine=engine)
                guard = ["network"] if engine == "chromium" else []
                self.assertEqual(
                    events,
                    [*guard, "issuer", "launch", "replace", *guard, "issuer", "ready"],
                )
                child.communicate.assert_called_once_with(timeout=180)
                start.assert_called_once()

    @patch.dict(os.environ, RUNNER_ENVIRONMENT="github-hosted", RUNNER_OS="Linux")
    def test_rotation_waits_for_a_tentative_address_and_keeps_issuer_failures(self):
        with (
            patch("rehearse._pending_docker_address", side_effect=[True, False]),
            patch("rehearse.time.sleep") as pause,
            patch("sys.stdout", new_callable=io.StringIO) as output,
            patch(
                "rehearse.require_login_form", side_effect=RuntimeError("issuer")
            ) as form,
            self.assertRaisesRegex(RuntimeError, "^issuer$"),
        ):
            self.rotate('{"event":"replace-identity"}\n')
        pause.assert_called_once_with(0.1)
        self.assertIn("after identity replacement", output.getvalue())
        self.lab.replace_identity.assert_called_once_with()
        form.assert_called_once_with(self.lab)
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


class BrowserNetworkTests(unittest.TestCase):
    def test_only_pending_virtual_addresses_are_relevant(self):
        for flags, device, expected in (
            (b"80", b"veth0011abc", False),
            (b"c0", b"veth0011abc", True),
            (b"40", b"br-000011112222", True),
            (b"40", b"eth0", False),
            (b"40", b"lo", False),
            (b"08", b"veth0011abc", False),
            (b"??", b"veth0011abc", False),
        ):
            row = b"0" * 32 + b" 02 40 20 " + flags + b" " + device
            with (
                self.subTest(flags=flags, device=device),
                patch.object(Path, "read_bytes", return_value=b"short\n" + row),
            ):
                self.assertIs(rehearse._pending_docker_address(), expected)

    def test_missing_ipv6_table_never_replaces_browser_checks(self):
        with patch.object(Path, "read_bytes", side_effect=OSError("private")):
            self.assertFalse(rehearse._pending_docker_address())

    def test_no_host_probe_outside_hosted_linux(self):
        for host, platform in (
            ("", ""),
            ("self-hosted", "Linux"),
            ("github-hosted", "macOS"),
        ):
            with (
                self.subTest(host=host, platform=platform),
                patch.dict(os.environ, RUNNER_ENVIRONMENT=host, RUNNER_OS=platform),
                patch.object(rehearse, "_pending_docker_address") as pending,
            ):
                rehearse._wait_for_browser_network()
                pending.assert_not_called()

    @patch.dict(os.environ, RUNNER_ENVIRONMENT="github-hosted", RUNNER_OS="Linux")
    def test_waits_only_during_a_transition_and_keeps_details_private(self):
        pending = b"private 02 40 20 c0 vethprivate\n"
        for rows, sleeps in (([b""], 0), ([pending, pending, b""], 2)):
            with (
                self.subTest(sleeps=sleeps),
                patch.object(Path, "read_bytes", side_effect=rows),
                patch.object(rehearse.time, "sleep") as pause,
                patch("sys.stdout", new_callable=io.StringIO) as output,
            ):
                rehearse._wait_for_browser_network()
                self.assertEqual(pause.call_count, sleeps)
                self.assertNotIn("private", output.getvalue())

    @patch.dict(os.environ, RUNNER_ENVIRONMENT="github-hosted", RUNNER_OS="Linux")
    def test_a_persistent_transition_is_bounded_and_still_probes_the_issuer(self):
        with (
            patch.object(rehearse, "_pending_docker_address", return_value=True),
            patch.object(rehearse.time, "monotonic", side_effect=[2, 4.95, 5]),
            patch.object(rehearse.time, "sleep") as pause,
            patch("sys.stdout", new_callable=io.StringIO) as output,
            patch.object(
                rehearse, "require_login_form", side_effect=RuntimeError("issuer")
            ) as form,
            patch.object(subprocess, "Popen") as process,
        ):
            with self.assertRaisesRegex(RuntimeError, "^issuer$"):
                rehearse.browser(Mock())
            pause.assert_called_once()
            self.assertAlmostEqual(pause.call_args.args[0], 0.05)
            self.assertIn("reached its limit", output.getvalue())
            form.assert_called_once()
            process.assert_not_called()

    def test_one_shot_chromium_checks_the_network_once_before_launch(self):
        events = []
        script = rehearse.FRONTEND / "scripts/studio-access.mjs"
        failure = subprocess.CompletedProcess([], 1, "", "private")

        def launch(*args, **kwargs):
            events.append("launch")
            return failure

        with (
            patch.object(
                rehearse,
                "_wait_for_browser_network",
                side_effect=lambda: events.append("network"),
            ),
            patch.object(subprocess, "run", side_effect=launch) as process,
        ):
            result = rehearse.run_chromium(script, "{}\n", timeout=240)
        self.assertIs(result, failure)
        self.assertEqual(events, ["network", "launch"])
        process.assert_called_once_with(
            ["node", str(script)],
            cwd=rehearse.ROOT,
            input="{}\n",
            text=True,
            capture_output=True,
            timeout=240,
            check=False,
        )

    def test_guard_applies_before_local_chromium_only(self):
        for engine in ("chromium", "firefox", "webkit"):
            events = []

            def probe(_lab):
                events.append("issuer")
                raise RuntimeError("issuer")

            with (
                self.subTest(engine=engine),
                patch.object(
                    rehearse,
                    "_wait_for_browser_network",
                    side_effect=lambda: events.append("network"),
                ),
                patch.object(rehearse, "require_login_form", side_effect=probe),
                self.assertRaisesRegex(RuntimeError, "^issuer$"),
            ):
                rehearse.browser(Mock(client="c" * 64), engine=engine)
            self.assertEqual(
                events, ["network", "issuer"] if engine == "chromium" else ["issuer"]
            )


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
