# SPDX-License-Identifier: MPL-2.0
"""Build a stable, reviewable Classic test matrix from the full on-disk audit."""

from __future__ import annotations

import argparse
import csv
import io
import json
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from scripts.audit_classic import PINS, classify_cli, expected_issues, summary
from scripts.build_studio_catalogue import OUTPUT, UPSTREAM
from scripts.classic_profiles import FORMATS, PROFILES
from scripts.classic_readback import canonical, sha

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "docs/reference/conformance.md"
LOCK = ROOT / "backend/scripts/classic-baseline.csv"
KEYS = {
    "export-refused": "Hold",
    "concepts": "CD",
    "model-3.1": "AAS",
    "strict-reader": "Read",
    "source-read": "Source",
    "encoding-difference": "Diff",
    "files": "File",
    "identity": "ID",
    "values": "Data",
    "profile-limited": "Part",
}
NAMES = {
    "json": "Standalone JSON",
    "aasx": "AASX with JSON",
    "aasx-xml": "AASX with XML",
}
PROFILES_LABEL = {"required": "Required", "full": "Expanded", "examples": "Examples"}


def validate(report: dict, catalogue: dict) -> None:
    if (
        not report.get("legacyCLI")
        or report.get("checkedJson", False) is not False
        or report["upstream"] != catalogue["commit"]
        or report["upstream"] != UPSTREAM
        or report["profiles"] != list(PROFILES)
        or report["tools"] != PINS
        or report["uncommittedApplicationOrScripts"]
    ):
        raise ValueError(
            "Run all profiles with the default JSON routes, a clean application, "
            "audit scripts and the pinned readers."
        )
    expected = [
        (e["status"], e["number"] + "@" + e["releases"][0]["version"])
        for e in catalogue["entries"]
    ]
    if expected != [(r["status"], r["line"]) for r in report["rows"]]:
        raise ValueError("The audit does not match the ordered release inventory")
    for record, entry in zip(report["rows"], catalogue["entries"], strict=True):
        source = record["source"]
        release = entry["releases"][0]
        hashes = {f["name"]: f["sha256"] for f in release["files"]}
        if source["sha256"] != hashes[release["primary"]]:
            raise ValueError("Unexpected source digest")
        companion = release["primary"].rsplit(".", 1)[0] + ".json"
        if source.get("jsonSha256") != hashes.get(companion):
            raise ValueError("Companion digest mismatch")
        if [p["profile"] for p in record["profiles"]] != list(PROFILES):
            raise ValueError("Missing or repeated profiles")
        proofs = [source["aasx30"]]
        if companion in hashes:
            proofs.append(source["json30"])
        for case in record["profiles"]:
            valid = case["validation"]["valid"]
            if not isinstance(valid, bool) or valid == bool(case["validation"]["errors"]):
                raise ValueError("Form verdict and validation errors disagree")
            wanted = set(FORMATS) if valid else set()
            if set(case["exports"]) != wanted:
                raise ValueError("Missing export checks")
            for fmt, check in case["exports"].items():
                if check["http"] == 200:
                    cli = check["engine30"]
                    companion = source.get("json30" if fmt == "json" else "aasx30")
                    if cli["classification"] != classify_cli(cli, companion):
                        raise ValueError("CLI classification and diagnostics disagree")
                    proofs.append(cli)
                    if not check.get("modelSha256") or not check.get("artifactSha256"):
                        raise ValueError("Missing read-back digest")
                    if fmt != "json" and (
                        not isinstance(check.get("strictReader"), list)
                        or not isinstance(check.get("files", {}).get("issues"), list)
                    ):
                        raise ValueError("Missing package read-back checks")
                elif check["http"] not in (400, 422):
                    raise ValueError(f"Unexpected export status for {record['line']}")
                if check["issues"] != expected_issues(check, case, source):
                    raise ValueError(
                        f"Export verdict disagrees with evidence for {record['line']} ({fmt})"
                    )
                if set(check["issues"]) - set(KEYS):
                    raise ValueError("Unrecognised issue class")
        for proof in proofs:
            if (
                proof["http"] != 200
                or not isinstance(proof["passed"], bool)
                or not isinstance(proof["errors"], list)
                or proof["passed"] == bool(proof["errors"])
            ):
                raise ValueError(f"CLI verdict and diagnostics disagree for {record['line']}")
    if report["summary"] != summary(report["rows"]):
        raise ValueError("The totals do not match the evidence")


def outcome(case: dict, fmt: str) -> str:
    if not case["validation"]["valid"]:
        if any(e.get("code") == "source_incomplete" for e in case["validation"]["errors"]):
            return "Source"
        return "Form"
    check = case["exports"][fmt]
    if check["http"] != 200:
        return KEYS["export-refused"]
    issues = check["issues"]
    return "+".join(KEYS[item] for item in issues) if issues else "OK"


def gate(rows: list[dict]) -> str:
    """Track every existing result, including expected refusals and review holds."""
    target = io.StringIO()
    writer = csv.writer(target, lineterminator="\n")
    writer.writerow(
        [
            "Line",
            "Status",
            "Profile",
            "Standalone",
            "JSON package",
            "XML package",
            "Source SHA-256",
            "Fixture SHA-256",
            "Result SHA-256",
        ]
    )
    for row in rows:
        source = row["source"]
        for p in row["profiles"]:
            checks = {}
            for fmt, record in p["exports"].items():
                cli = record.get("engine30", {})
                checks[fmt] = {
                    "http": record["http"],
                    "model": record.get("modelSha256"),
                    "issues": sorted(record["issues"]),
                    "fields": record.get("fields"),
                    "files": record.get("files"),
                    "concepts": record.get("concepts"),
                    "sdk31": record.get("sdk31"),
                    "reader": record.get("strictReader"),
                    "identity": record.get("identity"),
                    "engine": cli.get("classification"),
                    "passed30": cli.get("passed"),
                    "legacyErrors": sorted(cli.get("errors", [])),
                    "legacyWarnings": sorted(cli.get("warnings", [])),
                    "refusal": record.get("message"),
                }
            evidence = {
                "checks": checks,
                "formErrors": p["validation"]["errors"],
                "unsupported": p["unsupported"],
                "exclusive": p["exclusiveAlternatives"],
                "specificAssetIds": p["syntheticIdApproval"],
                "selection": p["syntheticConceptSelections"],
                "listReview": p["syntheticListTypeApproval"],
                "sourceModelIssues": source["sdkIssues"],
                "sourceCli": source["aasx30"]["passed"],
                "companionCli": source.get("json30", {}).get("passed"),
                "inputVersion": source["version"],
                "schemaNodes": source["nodeCount"],
                "companion": source.get("jsonSha256"),
            }
            writer.writerow(
                [
                    row["line"],
                    row["status"],
                    p["profile"],
                    *[outcome(p, fmt) for fmt in FORMATS],
                    source["sha256"],
                    p["fixtureSha256"],
                    sha(canonical(evidence)),
                ]
            )
    return target.getvalue()


def cell(case: dict) -> str:
    if not case["validation"]["valid"]:
        return outcome(case, "json")
    return " / ".join(outcome(case, fmt) for fmt in FORMATS)


def render(report: dict) -> str:
    rows = report["rows"]
    active = [r for r in rows if r["status"] == "published"]
    n = len(active)
    qualified = sum(
        all(
            outcome(case, fmt) == "OK"
            for case in row["profiles"][:2]
            for fmt in FORMATS
        )
        for row in active
    )
    title = "Classic export checks"
    parts = [
        f"# {title}",
        "",
        (
            f"**{qualified} of {n} published lines** met the checks below for both required and "
            "expanded synthetic data in all three formats. Some fixtures use recorded test choices. "
            "Check the separate [unattended catalogue results](studio-guides.md), the actual "
            "business values and the receiving software before choosing a delivery route."
        ),
        "",
        (
            f"The [input snapshot](https://github.com/admin-shell-io/submodel-templates/tree/{report['upstream']}) "
            f"covers {n} published and {len(rows) - n} deprecated lines. Each entry uses the newest "
            "patch of its release line. The runner checks source file hashes before using the editor HTTP API."
        ),
        "",
        "## How to read the tests",
        "",
        "- **Required** uses synthetic values in mandatory fields and new product identifiers.",
        (
            "- **Expanded** also populates optional fields, exercises repetitions and sends a small text attachment "
            "for each selected File. A mutually exclusive group uses its first alternative. "
            "Capabilities receive translated names and descriptions. Events receive a direction, state, "
            "topic and intervals. These changes apply to the model only. Read-only elements count as partial coverage."
        ),
        "- **Examples** keeps the original example field values. Many templates intentionally leave mandatory fields empty.",
        (
            "- **Choices** records decisions made for this test only. Assets confirms additional asset IDs. "
            "Text accepts the text type for otherwise untyped empty Property lists. Concepts selects the first "
            "definition in a source conflict and still flags differences against the original inventory."
        ),
        "",
        "### Published results",
        "",
        "| Profile | Format | Forms accepted | Downloads | Checks met | CLI 3.0 passes |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for item in report["summary"]:
        if item["status"] != "published":
            continue
        parts.append(
            f"| {PROFILES_LABEL[item['profile']]} | {NAMES[item['format']]} | "
            f"{item['accepted']} / {n} | {item['downloaded']} | {item['clean31']} | {item['passed30'] or 0} |"
        )
    cli = Counter(
        check["engine30"]["classification"]
        for r in active
        for case in r["profiles"]
        for check in case["exports"].values()
        if check["http"] == 200
    )
    parts.extend(
        [
            "",
            (
                f"The separate aas-test-engines {PINS['aas-test-engines']} check targets AAS 3.0. "
                f"Among {cli.total()} downloads it returned {cli['pass']} passes and {cli['namespace-limit']} "
                f"errors limited to the AAS 3.1 XML namespace. The number of files with substantive messages "
                f"that also occurred on the original was {cli['source-match']}. {cli['new-message']} had at least one new message and "
                f"{cli['no-companion']} lacked a source counterpart. Message matches alone cannot establish cause."
            ),
            "",
            "### Release lines",
            "",
            (
                "Each cell lists **standalone JSON / AASX with JSON / AASX with XML** in that order. "
                "The separate 3.0 result never substitutes for the AAS 3.1 checks."
            ),
            "",
            (
                "- **OK** means the AAS 3.1 SDK, requested fields, instance IDs, concept comparison and encoding "
                "checks succeeded. Packages also passed an independent BaSyx read and attachment checks. "
                "JSON has no embedded attachments. These results do not establish template certification or buyer acceptance."
            ),
            (
                "- **Form** means the form was rejected before download. **Hold** means the server refused that export. "
                "**Source** means a source element, name or concept definition could not be preserved. **Part** marks limited input coverage."
            ),
            (
                "- **CD** marks a difference in the original concept inventory. **AAS** marks a 3.1 model problem. "
                "**Read** means a strict reader problem. **Diff** marks a cross-format model difference."
            ),
            "- **ID**, **Data** and **File** mark an identity, submitted value or attachment mismatch.",
        ]
    )
    for status in ("published", "deprecated"):
        parts.extend(
            [
                "",
                f"#### {status.capitalize()}",
                "",
                "| IDTA and release | Name | Required | Expanded | Examples | Choices |",
                "|---|---|---|---|---|---|",
            ]
        )
        for row in rows:
            if row["status"] != status:
                continue
            url = (
                "https://github.com/admin-shell-io/submodel-templates/tree/"
                + report["upstream"]
                + "/"
                + quote(row["source"]["path"].rsplit("/", 1)[0])
            )
            name = row["name"].replace("|", "&#124;")
            flags = [
                label
                for key, label in (
                    ("syntheticIdApproval", "Assets"),
                    ("syntheticConceptSelections", "Concepts"),
                    ("syntheticListTypeApproval", "Text"),
                )
                if any(p[key] for p in row["profiles"])
            ]
            parts.append(
                f"| [{row['line']}]({url}) | {name} | "
                + " | ".join(cell(p) for p in row["profiles"])
                + " | "
                + (", ".join(flags) or "—")
                + " |"
            )
    parts.extend(
        [
            "",
            "## Repeat this check",
            "",
            "The table uses the default JSON routes and checked XML. For a separate trial",
            "with the [checked JSON formats](api-endpoints.md#choose-the-encoding-inside-aasx),",
            "add `--checked-json` to the audit command and use a separate output file.",
            "The resulting report marks `checkedJson` as true. Keep the approved baseline",
            "on the default routes so a refused download cannot be mistaken for an improvement",
            "in the checked file count.",
            "",
            (
                "Run the following commands at the repository root in an isolated Python 3.11 environment. "
                "Use a local Git checkout of the IDTA repository that contains the pinned commit. "
                "The complete output includes the editor revision, test fixture hashes, per-file diagnostics and download timings."
            ),
            "",
            "\x60\x60\x60sh",
            "python -m pip install -c backend/constraints-classic.txt -r backend/requirements.txt",
            "cd backend",
            "python -m scripts.audit_classic /path/to/submodel-templates --output /tmp/conformance.json",
            "python -m scripts.classic_table /tmp/conformance.json --check",
            "\x60\x60\x60",
            "",
            (
                "Review result changes in the generated table and the per-line fingerprints. To regenerate both after review, "
                "run the last command without \x60--check\x60. The comparison excludes elapsed time, ZIP timestamps and local paths. "
                "A changed fingerprint requires inspection of the full JSON before adopting a new baseline."
            ),
            "",
        ]
    )
    return "\n".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = json.loads(args.audit.read_bytes())
    validate(report, json.loads(OUTPUT.read_bytes()))
    for destination, text in [(PAGE, render(report)), (LOCK, gate(report["rows"]))]:
        if args.check:
            if (
                not destination.exists()
                or destination.read_text(encoding="utf-8") != text
            ):
                raise SystemExit(
                    f"Review the changed Classic results in {destination.name}"
                )
        else:
            destination.write_text(text, encoding="utf-8")
    print(
        f"Verified {len(report['rows'])} lines, {len(PROFILES)} profiles and {len(FORMATS)} output formats."
    )


if __name__ == "__main__":
    main()
