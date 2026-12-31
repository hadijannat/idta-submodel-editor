# SPDX-License-Identifier: MPL-2.0
"""Exercise only synthetic data on new TLS containers, never a deployed site."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import selectors
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from lab import CLIENT, KEYCLOAK, LOGIN, LOOPBACK, Lab, docker, require_local
from recover_audit import decode, restore

ROOT = Path(__file__).resolve().parents[3]
FRONTEND = ROOT / "frontend"
AXE = FRONTEND / "node_modules/axe-core/axe.min.js"


def lab_config(lab: Lab) -> dict:
    return {
        "origin": lab.origin,
        "issuer": lab.issuer,
        "pins": lab.pins,
        "users": lab.users,
    }


def image_id(image: str) -> str:
    require_local()
    if not image or image.startswith("-"):
        raise ValueError("Provide a local image.")
    identifier = docker("image", "inspect", "--format", "{{.Id}}", image)
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", identifier):
        raise ValueError("Expected one installed image.")
    return identifier


def require_login_form(lab: Lab) -> None:
    """Require the new realm to render its form before starting a browser journey."""
    # Discovery can answer before the login theme has ever been rendered. Use
    # the fixture's TLS endpoint and a throwaway challenge, without a password,
    # callback, token exchange or cookies shared with the browser.
    try:
        response = httpx.get(
            f"https://{LOOPBACK}:{lab.login_port}/realms/site/protocol/openid-connect/auth",
            headers={"Host": f"{LOGIN}:{lab.login_port}"},
            params={
                "client_id": CLIENT,
                "response_type": "code",
                "scope": "openid",
                "prompt": "login",
                "redirect_uri": lab.origin + "/studio-assets/signed-in.html",
                "code_challenge_method": "S256",
                "code_challenge": secrets.token_urlsafe(32),
            },
            verify=lab.trust,
            trust_env=False,
            follow_redirects=False,
            timeout=30,
        )
    except httpx.HTTPError:
        raise RuntimeError("The synthetic sign-in form was unreachable.") from None
    media = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    markers = (b'id="kc-form-login"', b'name="username"', b'name="password"')
    if (
        response.status_code != 200
        or media != "text/html"
        or not all(item in response.content for item in markers)
    ):
        raise RuntimeError("The synthetic sign-in form was not ready.")


def _rotate(lab: Lab, process: subprocess.Popen, *, engine: str = "chromium") -> None:
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        if not selector.select(timeout=60):
            raise TimeoutError("The first sign-in did not finish.")
    message = process.stdout.readline()
    if not message:
        # The child can exit before the handshake. Keep its allowlisted stage
        # and line number without exposing the browser's callback URL.
        try:
            _, errors = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                "The browser closed its output before rotation."
            ) from None
        raise RuntimeError(browser_failure(errors))
    try:
        event = json.loads(message)
    except json.JSONDecodeError:
        event = None
    if event != {"event": "replace-identity"}:
        raise RuntimeError("The browser is not ready for a signing key replacement.")
    lab.replace_identity()
    # Restoring the identity service can create new Docker interfaces while
    # the original browser is still open. Check before releasing its next page.
    if engine == "chromium":
        _wait_for_browser_network(after_rotation=True)
    require_login_form(lab)
    process.stdin.write('{"event":"identity-ready"}\n')
    process.stdin.flush()


_STEPS = {
    "account without a role",
    "monitor account",
    "buyer issuance",
    "supplier authoring, postal correction and backup",
    "workspace lock, account change and reauthentication",
    "restore into empty browser storage",
    "incoming inspection and digest comparison",
    "signing key replacement in the synthetic realm",
    "disabled accounts after identity restore",
}


def is_sign_in_step(line: str) -> bool:
    """Accept only the fixed labels and statuses emitted by the browser lab."""
    return (
        re.fullmatch(
            r"Sign-in step (?:start|submit|(?:authorization|authentication) (?:pending|failed)|"
            r"authorization (?:aborted|closed|reset|refused|dns|tls|protocol|timeout|"
            r"empty-response|network-changed|unreachable|blocked|request-failed|navigation-failed)|"
            r"popup (?:opening|closed|timeout|navigation-failed)|discovery pending|"
            r"(?:discovery GET|authentication POST) (?:aborted|closed|reset|refused|dns|tls|protocol|"
            r"timeout|empty-response|network-changed|unreachable|blocked|request-failed)|"
            r"(?:discovery|authorization|authentication|"
            r"callback|exchange|session) [1-5][0-9]{2})",
            line,
        )
        is not None
    )


def browser_failure(errors: str) -> str:
    """Keep predefined stages and script line numbers, never browser messages."""
    step, sign_in, line_number = "Browser start", "", ""
    for line in errors.splitlines():
        if line.startswith("Checking ") and line[9:] in _STEPS:
            step, sign_in = line, ""
        if is_sign_in_step(line):
            sign_in = " " + line + "."
        if not line_number:
            found = re.fullmatch(
                r"\s+at .*/(qualify-studio-web|studio-web-lab|studio-keyboard|"
                r"studio-browser-container)\.mjs:([1-9][0-9]{0,3}):[0-9]{1,4}\)?",
                line,
            )
            if found:
                line_number = f" See {found[1]}.mjs line {found[2]}."
    return f"{step} failed.{sign_in}{line_number} Inspect the local synthetic run."


def _pending_docker_address() -> bool:
    # Linux if_inet6 columns end with address flags (hex) and device name.
    # Check IFA_F_TENTATIVE on virtual links. Never log the host's address table.
    try:
        table = Path("/proc/net/if_inet6").read_bytes()
    except OSError:
        return False
    for line in table.splitlines():
        fields = line.split()
        if (
            len(fields) == 6
            and fields[5].startswith((b"veth", b"br-"))
            and re.fullmatch(rb"[0-9a-fA-F]{2}", fields[4])
            and int(fields[4], 16) & 0x40
        ):
            return True
    return False


def _wait_for_browser_network(*, after_rotation: bool = False) -> None:
    """Let the hosted Linux runner settle after Docker adds an interface."""
    if (
        os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
        or os.getenv("RUNNER_OS") != "Linux"
        or not _pending_docker_address()
    ):
        return
    phase = (
        "after identity replacement" if after_rotation else "before Chromium startup"
    )
    print(f"A Docker address is still tentative {phase}.", flush=True)
    deadline = time.monotonic() + 3
    while (remaining := deadline - time.monotonic()) > 0:
        time.sleep(min(0.1, remaining))
        if not _pending_docker_address():
            print(f"The pending address check cleared {phase}.", flush=True)
            return
    # Keep the original issuer and browser checks, including their failure
    # behavior, even on a busy runner.
    print("Address check reached its limit. Running the browser checks.", flush=True)


def run_chromium(
    script: Path, payload: str, *, timeout: int
) -> subprocess.CompletedProcess[str]:
    """Start a one-shot Studio script after the same check as the interactive lab."""
    _wait_for_browser_network()
    return subprocess.run(
        ["node", str(script)],
        cwd=ROOT,
        input=payload,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def browser(
    lab: Lab,
    *,
    replay=None,
    rotate=False,
    recovery=False,
    language="en",
    keyboard_viewport: dict | None = None,
    appearance="normal",
    witness=None,
    engine="chromium",
) -> dict:
    if engine not in {"chromium", "firefox", "webkit"}:
        raise ValueError("Unknown browser engine.")
    command = ["node", str(FRONTEND / "scripts/qualify-studio-web.mjs")]
    if engine != "chromium":
        if not re.fullmatch(r"[a-f0-9]{64}", lab.client):
            raise ValueError("Start a local browser container first.")
        command = [
            "docker",
            "exec",
            "-i",
            lab.client,
            "node",
            "/qa/scripts/qualify-studio-web.mjs",
        ]
    if engine == "chromium":
        _wait_for_browser_network()
    require_login_form(lab)
    request = dict(
        lab_config(lab),
        engine=engine,
        auditWitness=witness is not None,
        axe=str(AXE)
        if engine == "chromium"
        else "/qa/node_modules/axe-core/axe.min.js",
        capture=not replay and keyboard_viewport is None,
        keys=keyboard_viewport is not None,
        viewport=keyboard_viewport,
        appearance=appearance,
        replay=replay,
        rotate=rotate,
        recovery=recovery,
        language=language,
    )
    # Keep order bytes inside the lab. Browser failure messages can include
    # callback addresses, so allowlist the diagnostics on failure.
    with subprocess.Popen(
        command,
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            process.stdin.write(json.dumps(request) + "\n")
            process.stdin.flush()
            if rotate:
                _rotate(lab, process, engine=engine)
            output, errors = process.communicate(timeout=180)
        finally:
            if process.poll() is None:
                process.kill()
        if process.returncode:
            raise RuntimeError(browser_failure(errors))
    proof = json.loads(output)
    if witness is not None:
        witness.extend(proof.pop("witness"))
    return proof


def web_log(lab: Lab) -> str:
    process = subprocess.run(
        ["docker", "logs", lab.web],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return process.stdout + "\n" + process.stderr


def audit(lab: Lab, witness=None) -> dict:
    return check_audit(lab, web_log(lab), witness)


def check_audit(lab: Lab, log: str, witness=None) -> dict:
    """Apply the same redaction and event checks across Docker and Kubernetes."""
    if any(
        fragment in log
        for fragment in (
            "Bearer ",
            "access_token",
            "code=",
            "P-402 buyer trial",
            *lab.users.values(),
        )
    ):
        raise RuntimeError("Review log redaction before continuing.")
    records = []
    for line in log.splitlines():
        if "studio.request" not in line:
            continue
        try:
            start = line.index('{"event":"studio.request"')
            records.append(decode((line[start:] + "\n").encode()))
        except ValueError as exc:
            raise RuntimeError("Unexpected audit fields.") from exc
    statuses = {
        str(code): sum(e["status"] == code for e in records)
        for code in (200, 401, 403, 500, 503)
    }
    if not statuses["200"] or not statuses["403"] or statuses["500"]:
        raise RuntimeError("Incomplete or failed audit trail.")
    result = {
        "requests": len(records),
        "selectedStatuses": statuses,
        "checkedForTestData": True,
    }
    if witness is not None:
        result["recovery"] = reconcile(records, witness)
    return result


def reconcile(events: list, witness: list) -> dict:
    """Compare every API response, including permission refusals, after a fresh restore."""
    if len(events) != len(witness):
        raise RuntimeError(
            f"Audit count mismatch. Received {len(events)} service records and "
            f"{len(witness)} browser responses."
        )
    with tempfile.TemporaryDirectory() as root:
        store = Path(root)
        exports = {}
        for label, rows in (("events", events), ("witness", witness)):
            path = store / label
            data = b"".join(
                (json.dumps(item, separators=(",", ":")) + "\n").encode()
                for item in rows
            )
            exports[label] = path
            exports[label + "_sha256"] = hashlib.sha256(data).hexdigest()
            path.write_bytes(data)
        return restore(
            **exports, output=store / "rebuilt.sqlite", incident=int(time.time())
        )


def rehearse(image: str, previous: str | None) -> dict:
    if not AXE.is_file():
        raise FileNotFoundError("Run npm ci in frontend before the rehearsal.")
    current = image_id(image)
    prior = image_id(previous) if previous else current
    result = {
        "started": datetime.now(UTC).isoformat(),
        "scope": "Synthetic Keycloak realm and disposable Docker containers on loopback. No customer site.",
        "identityImage": KEYCLOAK,
        "image": current,
        "previousImage": prior,
        "distinctUpgrade": prior != current,
    }
    with Lab() as lab:
        lab.start_web(prior)
        witness = []
        basis = browser(lab, witness=witness)
        archive = basis.pop("archive")
        result["baseline"] = basis
        result["baselineAudit"] = audit(lab, witness)
        start = time.monotonic()
        lab.stop("web")
        lab.start_web(current)
        result["readySeconds"] = round(time.monotonic() - start, 2)
        witness = []
        checked = browser(lab, replay=archive, rotate=True, witness=witness)
        if checked["recovered"]["originalDelivery"] != basis["deliverySha256"]:
            raise RuntimeError("The wrong receipt was inspected.")
        result["candidateRestore"] = checked
        result["candidate"] = browser(lab, witness=witness)
        fresh = result["candidate"].pop("archive")
        german = browser(lab, language="de", witness=witness)
        german.pop("archive")
        if german["productSha256"] != result["candidate"]["productSha256"]:
            raise RuntimeError("The two language journeys produced different products.")
        result["candidateGerman"] = german
        result["candidateAudit"] = audit(lab, witness)
        start = time.monotonic()
        lab.stop("web")
        lab.start_web(prior)
        result["rollbackReadySeconds"] = round(time.monotonic() - start, 2)
        witness = []
        restored = browser(lab, replay=fresh, witness=witness)
        if (
            restored["recovered"]["originalDelivery"]
            != result["candidate"]["deliverySha256"]
        ):
            raise RuntimeError("The rollback did not inspect the candidate delivery.")
        result["rollbackRestore"] = restored
        result["rollbackVerifiedSeconds"] = round(time.monotonic() - start, 2)
        result["rollbackAudit"] = audit(lab, witness)
    result["finished"] = datetime.now(UTC).isoformat()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument(
        "--previous",
        help="Earlier local Studio web image. Omit for a same-image restart.",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new report file.")
    result = rehearse(args.image, args.previous)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
