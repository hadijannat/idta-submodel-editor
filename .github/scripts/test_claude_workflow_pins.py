from __future__ import annotations

import functools
import io
import os
import re
import subprocess
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import call, patch

try:
    import yaml
except ImportError:  # pragma: no cover - CI installs yamllint, which brings PyYAML.
    yaml = None


REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
CLAUDE_WORKFLOW = WORKFLOWS / "claude.yml"
ACTION_METADATA_URL_TEMPLATE = (
    "https://raw.githubusercontent.com/anthropics/claude-code-action/{sha}/action.yml"
)
CLAUDE_ACTION_USES_PATTERN = re.compile(
    r"^anthropics/claude-code-action@([0-9a-f]{40})$"
)


def _load_yaml_mapping(text: str, source: str) -> dict[str, Any]:
    if yaml is None:
        raise unittest.SkipTest("PyYAML is required to parse workflow YAML.")

    loaded = yaml.safe_load(text) or {}
    if not isinstance(loaded, dict):
        raise TypeError(f"{source} did not parse as a YAML mapping.")
    return loaded


def _iter_workflow_steps(workflow: dict[str, Any]):
    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict):
        return

    for job in jobs.values():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps", [])
        if not isinstance(steps, list):
            continue
        for step in steps:
            if isinstance(step, dict):
                yield step


def _claude_action_sha(step: dict[str, Any]) -> str | None:
    uses = step.get("uses")
    if not isinstance(uses, str) or not uses.lower().startswith(
        "anthropics/claude-code-action@"
    ):
        return None
    match = CLAUDE_ACTION_USES_PATTERN.fullmatch(uses)
    if not match:
        raise AssertionError(f"Pin {uses} to a full commit SHA.")
    return match.group(1)


def _claude_config() -> tuple[str, set[str]]:
    """Reject extra invocations, including retries and new workflows."""
    pin = None
    inputs: set[str] = set()
    for path in WORKFLOWS.iterdir():
        if path.suffix not in {".yml", ".yaml"}:
            continue
        workflow = _load_yaml_mapping(path.read_text(), str(path))
        for step in _iter_workflow_steps(workflow):
            sha = _claude_action_sha(step)
            if sha is None:
                continue
            if path != CLAUDE_WORKFLOW:
                raise AssertionError(f"Unexpected Claude invocation in {path.name}.")
            if pin is not None:
                raise AssertionError(
                    "Only one Claude invocation is allowed per request."
                )
            pin = sha
            with_block = step.get("with")
            if not isinstance(with_block, dict) or not with_block:
                raise AssertionError("Missing Claude action inputs.")
            inputs.update(with_block)

    if pin is None:
        raise AssertionError("Missing on-demand Claude action.")
    return pin, inputs


def _read_action_metadata(url: str) -> str:
    """Retry the read-only request only for a temporary upstream failure."""
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                return response.read().decode("utf-8")
        except OSError as exc:
            temporary = (
                isinstance(exc, urllib.error.HTTPError)
                and exc.code in {500, 502, 503, 504}
            ) or isinstance(getattr(exc, "reason", exc), TimeoutError)
            if attempt == 3 or not temporary:
                raise AssertionError(
                    "Network-dependent Claude action metadata check failed while fetching "
                    f"{url}: {exc}. Retry CI or verify the pinned action inputs manually."
                ) from exc
            time.sleep(attempt)
    raise RuntimeError("Unreachable retry state")


@functools.lru_cache(maxsize=1)
def _fetch_supported_inputs(sha: str) -> set[str]:
    url = ACTION_METADATA_URL_TEMPLATE.format(sha=sha)
    action_metadata = _read_action_metadata(url)

    metadata = _load_yaml_mapping(action_metadata, url)
    inputs = metadata.get("inputs", {})
    if not isinstance(inputs, dict):
        raise TypeError(f"Failed to parse inputs from {url}.")

    input_names = {str(name) for name in inputs}
    if not input_names:
        raise AssertionError(f"Failed to parse inputs from {url}.")

    return input_names


class ActionMetadataFetchTests(unittest.TestCase):
    def setUp(self) -> None:
        _fetch_supported_inputs.cache_clear()
        self.addCleanup(_fetch_supported_inputs.cache_clear)
        self.sha = "a" * 40
        self.url = ACTION_METADATA_URL_TEMPLATE.format(sha=self.sha)

    def http_error(self, code: int) -> urllib.error.HTTPError:
        return urllib.error.HTTPError(self.url, code, "test response", {}, None)

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_temporary_outage_retries_only_the_pinned_metadata(self, fetch, wait):
        fetch.side_effect = [
            self.http_error(503),
            TimeoutError(),
            io.BytesIO(b"inputs:\n  github_token: {}\n"),
        ]
        self.assertEqual(_fetch_supported_inputs(self.sha), {"github_token"})
        self.assertEqual(fetch.call_args_list, [call(self.url, timeout=10)] * 3)
        self.assertEqual(wait.call_args_list, [call(1), call(2)])

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_persistent_outage_still_fails(self, fetch, wait):
        fetch.side_effect = [self.http_error(503) for _ in range(3)]
        with self.assertRaisesRegex(AssertionError, "HTTP Error 503"):
            _fetch_supported_inputs(self.sha)
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(wait.call_args_list, [call(1), call(2)])

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_missing_revision_and_invalid_inputs_fail_immediately(self, fetch, wait):
        fetch.side_effect = [
            self.http_error(404),
            io.BytesIO(b"inputs: []"),
            io.BytesIO(b"- invalid"),
        ]
        with self.assertRaisesRegex(AssertionError, "HTTP Error 404"):
            _fetch_supported_inputs(self.sha)
        with self.assertRaisesRegex(TypeError, "Failed to parse inputs"):
            _fetch_supported_inputs(self.sha)
        with self.assertRaisesRegex(TypeError, "did not parse as a YAML mapping"):
            _fetch_supported_inputs(self.sha)
        self.assertEqual(fetch.call_count, 3)
        wait.assert_not_called()


class ClaudeWorkflowPinTests(unittest.TestCase):
    def test_claude_is_on_demand_only(self) -> None:
        workflow = _load_yaml_mapping(CLAUDE_WORKFLOW.read_text(), str(CLAUDE_WORKFLOW))
        # PyYAML treats an unquoted "on" as True under YAML 1.1.
        self.assertEqual(
            workflow.get("on", workflow.get(True)),
            {
                "issue_comment": {"types": ["created"]},
                "pull_request_review_comment": {"types": ["created"]},
                "issues": {"types": ["opened"]},
                "pull_request_review": {"types": ["submitted"]},
            },
        )
        jobs = workflow["jobs"]
        self.assertEqual(set(jobs), {"claude"})
        _, inputs = _claude_config()
        self.assertFalse(
            {"prompt", "assignee_trigger", "label_trigger", "trigger_phrase"} & inputs
        )

    def test_claude_limits_access_to_untrusted_content(self) -> None:
        workflow = _load_yaml_mapping(CLAUDE_WORKFLOW.read_text(), str(CLAUDE_WORKFLOW))
        step = next(s for s in _iter_workflow_steps(workflow) if _claude_action_sha(s))
        inputs = step["with"]
        self.assertEqual(inputs.get("allow_fork_prs"), "false")
        self.assertEqual(inputs.get("restrict_untrusted_prs"), "true")
        self.assertFalse({"allowed_bots", "allowed_non_write_users"} & inputs.keys())

    def test_job_checks_the_message_and_its_author(self) -> None:
        workflow = _load_yaml_mapping(CLAUDE_WORKFLOW.read_text(), str(CLAUDE_WORKFLOW))
        script = Path(__file__).with_name("test_claude_guard.mjs")
        subprocess.run(
            ["node", str(script)],
            input=workflow["jobs"]["claude"]["if"],
            text=True,
            check=True,
        )

    def test_claude_uses_one_pinned_action(self) -> None:
        pinned_sha, _ = _claude_config()
        self.assertRegex(pinned_sha, r"^[0-9a-f]{40}$")
        with self.assertRaises(AssertionError):
            _claude_action_sha({"uses": "anthropics/claude-code-action@main"})

    @unittest.skipUnless(
        os.environ.get("CI") or os.environ.get("VERIFY_CLAUDE_ACTION_INPUTS"),
        "network-dependent upstream action metadata check; set VERIFY_CLAUDE_ACTION_INPUTS=1 to run locally",
    )
    def test_pinned_claude_action_supports_all_workflow_inputs(self) -> None:
        pinned_sha, used_inputs = _claude_config()
        supported_inputs = _fetch_supported_inputs(pinned_sha)

        missing_inputs = used_inputs - supported_inputs
        self.assertFalse(
            missing_inputs,
            f"Unsupported Claude inputs for {pinned_sha}: {sorted(missing_inputs)}",
        )


if __name__ == "__main__":
    unittest.main()
