# SPDX-License-Identifier: MPL-2.0
"""Replay pinned preview, validation, export and engine HTTP routes on a local Git corpus.

Run from backend with python -m scripts.audit_classic CHECKOUT --output audit.json.
Synthetic fixtures only. Does not publish a result or send an artifact to a receiver.
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
from collections import Counter
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

from app.config import get_settings
from app.dependencies import get_fetcher
from app.main import create_application
from fastapi.testclient import TestClient
from scripts.audit_template_coverage import analyze_schema
from scripts.build_studio_catalogue import OUTPUT, UPSTREAM, repository
from scripts.classic_profiles import FORMATS, PROFILES, build_profile
from scripts.classic_readback import (
    canonical,
    concept_delta,
    field_delta,
    file_delta,
    identity_issues,
    read_output,
    read_source,
    sha,
    strict_reopen,
)

PINS = dict(
    line.split("==", 1)
    for line in (Path(__file__).resolve().parents[1] / "constraints-classic.txt")
    .read_text(encoding="utf-8")
    .splitlines()
    if line and not line.startswith("#")
)


class Source:
    """Expose the exact AASX through the application's normal fetcher dependency."""

    def __init__(self):
        self.path = ""
        self.raw = b""

    async def fetch_template_aasx(self, path: str) -> bytes:
        if path != self.path:
            raise ValueError(f"Unexpected release requested {path}")
        return self.raw

    async def describe_template(self, path: str) -> dict:
        if path != self.path:
            raise ValueError(f"Unexpected release described {path}")
        status, name, release = path.split("/")
        return {"name": name, "status": status, "version": release}


def pinned_file(files: dict, release: dict, filename: str) -> bytes:
    info = next(row for row in release["files"] if row["name"] == filename)
    data = files[release["path"] + "/" + filename]
    if not data or sha(data) != info["sha256"]:
        raise ValueError(f"Unverified release file {release['path']}/{filename}")
    return data


def engine(client: TestClient, data: bytes, fmt: str) -> dict:
    """Keep AAS 3.0 CLI evidence separate from 3.1 SDK verification."""
    extension = "json" if fmt == "json" else "aasx"
    response = client.post(
        "/api/conformance/check",
        files={"file": (f"sample.{extension}", data, "application/octet-stream")},
    )
    if response.status_code != 200:
        return {
            "http": response.status_code,
            "passed": False,
            "errors": [response.json()["message"]],
        }
    report = response.json()
    if report["engine_version"] != "aas-test-engines " + PINS["aas-test-engines"]:
        raise ValueError("Unexpected CLI version")
    return {
        "http": 200,
        "passed": report["passed"],
        "errors": [item["message"] for item in report["errors"]],
        "warnings": [item["message"] for item in report["warnings"]],
    }


def cli_diagnostics(proof: dict) -> list[str]:
    """The CLI propagates a child failure to its headings. Keep the raw report too."""
    diagnostics = [
        message
        for message in proof["errors"]
        if message
        not in {"Check", "Check meta model", "Checking AASX package", "Checking files"}
        and not message.startswith("Checking aasx/")
    ]
    return diagnostics or proof["errors"]


def classify_cli(proof: dict, original: dict | None) -> str:
    """Compare exact messages. A new message alone does not establish a cause."""
    if proof["http"] != 200:
        return "request-failure"
    if proof["passed"]:
        return "pass"
    observed = cli_diagnostics(proof)
    if observed and all(
        "invalid namespace" in message and "https://admin-shell.io/aas/3/1" in message
        for message in observed
    ):
        return "namespace-limit"
    if original is None:
        return "no-companion"
    if observed and set(observed) <= set(cli_diagnostics(original)):
        return "source-match"
    return "new-message"


def _comparison_labels(check: dict) -> list:
    labels = []
    if check["identity"]:
        labels.append("identity")
    if check["fields"]["differences"]:
        labels.append("values")
    if check.get("files", {}).get("issues"):
        labels.append("files")
    if any(check["concepts"][name] for name in ("missing", "changed", "added")):
        labels.append("concepts")
    if check.get("strictReader"):
        labels.append("strict-reader")
    if check["sdk31"]:
        labels.append("model-3.1")
    return labels


def expected_issues(check: dict, case: dict, source: dict) -> list[str]:
    """Derive the result from the evidence, including cross-format checks."""
    if check["http"] != 200:
        return ["export-refused"]
    issues = _comparison_labels(check)
    if case["unsupported"]:
        issues.append("profile-limited")
    if any(
        "missing from the form" in warning or "reader shortened" in warning
        for warning in source.get("readWarnings") or []
    ):
        issues.append("source-read")
    baseline = case["exports"]["json"].get("modelSha256")
    if baseline and check["modelSha256"] != baseline:
        issues.append("encoding-difference")
    return issues


def export_check(
    client: TestClient,
    fmt: str,
    params: dict,
    schema: dict,
    form: dict,
    original: dict,
    source_files: dict,
    upstream: dict,
    *,
    cli: bool,
    packages: dict[str, bytes] | None = None,
    checked_json: bool = False,
) -> dict:
    started = perf_counter()
    body = {k: v for k, v in form.items() if k != "attachments" or fmt != "json"}
    wire_format = fmt
    if checked_json:
        wire_format = {"json": "json-3.1", "aasx": "aasx-json-3.1"}.get(fmt, fmt)
    response = client.post(
        "/api/export/pinned", params={**params, "format": wire_format}, json=body
    )
    check = {
        "http": response.status_code,
        "durationMs": round((perf_counter() - started) * 1000, 1),
    }
    if response.status_code != 200:
        message = response.json().get("message", "Unknown error")
        check.update(issues=["export-refused"], message=message)
        return check
    data = response.content
    doc, sdk, package = read_output(data, fmt)
    check.update(
        identity=identity_issues(original, doc, form["metadata"]),
        fields=field_delta(schema, form, doc, source=original),
        concepts=concept_delta(original, doc),
        modelSha256=sha(canonical(doc)),
        artifactSha256=sha(data),
        sdk31=sdk,
        bytes=len(data),
    )
    if package is not None:
        if packages is not None:
            # Keep the actual HTTP body only when the local receiver exercise requests it.
            packages[check["artifactSha256"]] = data
        check["files"] = file_delta(package, source_files, form, fmt, doc)
        check["strictReader"] = strict_reopen(package, doc)
    check["issues"] = _comparison_labels(check)
    if cli:
        proof = engine(client, data, fmt)
        source = upstream.get("json30" if fmt == "json" else "aasx30")
        proof["classification"] = classify_cli(proof, source)
        previous = set(cli_diagnostics(source)) if source else set()
        proof["alsoSeenInSource"] = [s for s in cli_diagnostics(proof) if s in previous]
        proof["newMessages"] = [s for s in cli_diagnostics(proof) if s not in previous]
        proof["hasComparableSource"] = source is not None
        check["engine30"] = proof
    return check


def leaf_count(value: object) -> int:
    """Number of non-empty scalar inputs including supplied semantic references."""
    if isinstance(value, dict):
        return sum(leaf_count(child) for child in value.values())
    if isinstance(value, list):
        return sum(leaf_count(child) for child in value)
    return int(value is not None and value != "")


def exercise(
    client: TestClient,
    profile: str,
    line: str,
    params: dict,
    schema: dict,
    original: dict,
    files: dict,
    upstream: dict,
    *,
    cli: bool,
    packages: dict[str, bytes] | None = None,
    checked_json: bool = False,
) -> dict:
    form, coverage = build_profile(schema, line, profile)
    values = {k: v for k, v in form.items() if k != "attachments"}

    def validate() -> dict:
        response = client.post(
            "/api/editor/validate/pinned", params=params, json=values
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"Validation HTTP {response.status_code} for {line}/{profile}"
            )
        return response.json()

    checked = validate()
    choices = schema.get("conceptChoices") or []
    selected = {}
    repair = bool(schema.get("textListProposals"))
    if repair:
        if not any(x["code"] == "list_type" for x in checked["errors"]):
            raise RuntimeError(f"Unapproved list repair did not block {line}")
        form["metadata"]["acceptTextListsFor"] = schema["templateSha256"]
        checked = validate()
    if choices:
        blocked = {
            e["field"] for e in checked["errors"] if e["code"] == "concept_selection"
        }
        if blocked != {"metadata.conceptSelections." + c["key"] for c in choices}:
            raise RuntimeError(f"Unresolved concept choices did not block {line}")
        selected = {c["key"]: c["options"][0]["sha256"] for c in choices}
        form["metadata"]["conceptSelections"] = selected
        checked = validate()
    approval = any(
        x["field"] == "metadata.confirmSpecificAssetIds" for x in checked["errors"]
    )
    if approval:
        # The source and request are isolated public examples. Never infer
        # this approval for real data or transfer it to another release.
        form["metadata"]["confirmSpecificAssetIds"] = True
        checked = validate()
    result = {
        "profile": profile,
        "nonemptyLeaves": leaf_count(form["elements"]),
        "fixtureSha256": sha(canonical(form)),
        "uploads": len(form.get("attachments", [])),
        "syntheticIdApproval": approval,
        "syntheticConceptSelections": selected,
        "syntheticListTypeApproval": repair,
        **coverage,
        "validation": checked,
        "exports": {},
    }
    if not checked["valid"]:
        return result
    for fmt in FORMATS:
        result["exports"][fmt] = export_check(
            client,
            fmt,
            params,
            schema,
            form,
            original,
            files,
            upstream,
            cli=cli,
            packages=packages,
            checked_json=checked_json,
        )
    for record in result["exports"].values():
        record["issues"] = expected_issues(record, result, schema)
    return result


def line_report(
    client: TestClient,
    fetcher: Source,
    files: dict,
    entry: dict,
    profiles: list[str],
    *,
    cli: bool,
    packages: dict[str, bytes] | None = None,
    checked_json: bool = False,
) -> dict:
    release = entry["releases"][0]
    primary = release["primary"]
    line = entry["number"] + "@" + release["version"]
    params = {"status": entry["status"], "version": release["version"]}
    fetcher.path = f"{entry['status']}/pinned/{release['version']}"
    data = fetcher.raw = pinned_file(files, release, primary)
    original, namespace, issues, parts = read_source(data)
    response = client.get("/api/editor/templates/pinned/schema", params=params)
    if response.status_code != 200 or response.json().get("templateSha256") != sha(
        data
    ):
        raise RuntimeError(f"Source digest or HTTP schema mismatch for {line}")
    schema = response.json()
    analysis = analyze_schema(schema)
    upstream = {
        "path": release["path"] + "/" + primary,
        "sha256": sha(data),
        "version": namespace,
        "sdkIssues": issues,
        "readWarnings": schema.get("readWarnings") or [],
        "textListProposals": schema.get("textListProposals", {}),
        "fileIssues": schema.get("fileIssues", []),
        "conceptCount": len(original.get("conceptDescriptions", [])),
        "nodeCount": analysis["totalNodes"],
        "incompleteSource": schema.get("incompleteSource", False),
        "modelTypes": analysis["modelTypes"],
        "unknownModelTypes": analysis["unknownModelTypes"],
        "missingRequiredMetadata": analysis["missingRequiredMetadata"],
    }
    if cli:
        upstream["aasx30"] = engine(client, data, "aasx")
        twin = primary.rsplit(".", 1)[0] + ".json"
        if twin in {f["name"] for f in release["files"]}:
            companion = pinned_file(files, release, twin)
            upstream["jsonSha256"] = sha(companion)
            upstream["json30"] = engine(client, companion, "json")
    return {
        "line": line,
        "status": entry["status"],
        "name": entry["name"],
        "source": upstream,
        "profiles": [
            exercise(
                client,
                p,
                line,
                params,
                schema,
                original,
                parts,
                upstream,
                cli=cli,
                packages=packages,
                checked_json=checked_json,
            )
            for p in profiles
        ],
    }


def summary(rows: list) -> list[dict]:
    counts = []
    for status in ("published", "deprecated"):
        for profile in PROFILES:
            cases = [
                r
                for line in rows
                if line["status"] == status
                for r in line["profiles"]
                if r["profile"] == profile
            ]
            if not cases:
                continue
            for fmt in FORMATS:
                records = [
                    case["exports"][fmt]
                    for case in cases
                    if case["validation"]["valid"]
                ]
                ok = [r for r in records if r["http"] == 200]
                counts.append(
                    {
                        "status": status,
                        "profile": profile,
                        "format": fmt,
                        "lines": len(cases),
                        "accepted": len(records),
                        "downloaded": len(ok),
                        "clean31": sum(not r["issues"] for r in ok),
                        "passed30": sum(r["engine30"]["passed"] for r in ok)
                        if ok and "engine30" in ok[0]
                        else None,
                        "issues": dict(
                            Counter(label for r in records for label in r["issues"])
                        ),
                    }
                )
    return counts


def audit(
    checkout: Path,
    profiles: list[str],
    lines: list[str],
    *,
    cli: bool,
    packages: dict[str, bytes] | None = None,
    checked_json: bool = False,
) -> dict:
    pin = json.loads(OUTPUT.read_bytes())
    if pin["commit"] != UPSTREAM:
        raise ValueError("Regenerate the Studio catalogue for this upstream commit")
    settings = get_settings()
    if (
        settings.export_submodel_kind != "instance"
        or settings.semantic_embed_concept_descriptions
    ):
        raise ValueError(
            "Use instance output with optional semantic embedding disabled"
        )
    versions = {name: version(name) for name in PINS}
    if versions != PINS:
        raise ValueError(
            f"Use the pinned validation dependencies: {PINS}. Found {versions}"
        )
    entries = [
        e
        for e in pin["entries"]
        if not lines or e["number"] + "@" + e["releases"][0]["version"] in lines
    ]
    if not entries or set(lines) - {
        e["number"] + "@" + e["releases"][0]["version"] for e in entries
    }:
        raise ValueError("Unknown IDTA line. Use its number@version.")
    repo = Path(__file__).resolve().parents[2]
    commit = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()
    changes = subprocess.check_output(
        [
            "git",
            "-C",
            str(repo),
            "status",
            "--porcelain",
            "--",
            "backend/app",
            "backend/scripts",
        ],
        text=True,
    )
    files = repository(checkout)
    app = create_application()
    fetcher = Source()
    app.dependency_overrides[get_fetcher] = lambda: fetcher
    rows = []
    client = TestClient(app)
    try:
        for n, entry in enumerate(entries, start=1):
            row = line_report(
                client, fetcher, files, entry, profiles, cli=cli, packages=packages,
                checked_json=checked_json,
            )
            rows.append(row)
            print(f"{n}/{len(entries)} {entry['status']} {row['line']}", flush=True)
    finally:
        client.close()
    return {
        "commit": commit,
        "uncommittedApplicationOrScripts": bool(changes.strip()),
        "upstream": UPSTREAM,
        "tools": versions,
        "legacyCLI": cli,
        "checkedJson": checked_json,
        "profiles": profiles,
        "generatedUTC": datetime.now(UTC).isoformat(timespec="seconds"),
        "summary": summary(rows),
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", choices=PROFILES, action="append")
    parser.add_argument(
        "--line", action="append", help="Select an exact number@version"
    )
    parser.add_argument(
        "--skip-cli",
        action="store_true",
        help="Development only. Skip HTTP AAS 3.0 engine checks.",
    )
    parser.add_argument(
        "--checked-json",
        action="store_true",
        help="Exercise AAS 3.1 JSON checks before both forms of JSON download.",
    )
    args = parser.parse_args()
    logging.disable(logging.WARNING)
    report = audit(
        args.checkout,
        list(dict.fromkeys(args.profile or PROFILES)),
        args.line or [],
        cli=not args.skip_cli,
        checked_json=args.checked_json,
    )
    destination = args.output.resolve()
    destination.parent.mkdir(exist_ok=True, parents=True)
    staged = destination.with_suffix(destination.suffix + ".tmp")
    staged.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    staged.replace(destination)
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
