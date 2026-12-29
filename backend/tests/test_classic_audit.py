# SPDX-License-Identifier: MPL-2.0
"""Exercise the audit on small, public-style packages without any GitHub dependency."""

import io
import json
from zipfile import ZipFile

import pytest
from app.dependencies import get_fetcher
from app.main import create_application
from fastapi.testclient import TestClient
from scripts.audit_classic import (
    Source,
    classify_cli,
    leaf_count,
    line_report,
    pinned_file,
    summary,
)
from scripts.classic_profiles import FORMATS, PROFILES, build_profile
from scripts.classic_readback import (
    concept_delta,
    field_delta,
    file_delta,
    identity_issues,
    sha,
)
from scripts.classic_table import cell, outcome

from tests.test_aasx_reader_templates import CARDINALITY_ONE, _environment_xml, _package


def synthetic():
    part = f"""
    <property><idShort>Title</idShort>{CARDINALITY_ONE}<valueType>xs:string</valueType>
    <value>Provided</value></property>
    <file><idShort>Photo</idShort><contentType>text/plain</contentType></file>
    """
    raw = _package(_environment_xml(part))
    release = {
        "path": "published/Example/1",
        "version": "1.0",
        "primary": "example.aasx",
        "files": [{"name": "example.aasx", "sha256": sha(raw)}],
    }
    return {"published/Example/1/example.aasx": raw}, {
        "name": "Test",
        "status": "published",
        "number": "90000",
        "releases": [release],
    }


def test_three_profiles_call_real_http_and_reopen_the_downloads():
    data, entry = synthetic()
    fetcher = Source()
    app = create_application()
    app.dependency_overrides[get_fetcher] = lambda: fetcher
    client = TestClient(app)
    try:
        packages = {}
        row = line_report(client, fetcher, data, entry, PROFILES, cli=False, packages=packages)
    finally:
        client.close()
    expected = {
        result["artifactSha256"]
        for profile in row["profiles"]
        for fmt, result in profile["exports"].items()
        if fmt != "json" and result["http"] == 200
    }
    assert packages and set(packages) == expected
    assert all(sha(data) == digest for digest, data in packages.items())
    assert row["source"]["nodeCount"] == 2
    assert {r["profile"] for r in row["profiles"]} == set(PROFILES)
    assert len({r["fixtureSha256"] for r in row["profiles"]}) == 3
    full = row["profiles"][1]
    assert full["uploads"] == 1
    assert set(full["exports"]) == set(FORMATS)
    for result in full["exports"].values():
        assert result["http"] == 200
        assert not result["issues"], result
        assert result["fields"]["checked"] >= 5
        assert result["artifactSha256"]
    assert full["exports"]["aasx"]["files"] == {
        "requested": 1,
        "declared": 1,
        "targets": 1,
        "issues": [],
    }
    rows = summary([row])
    assert len(rows) == len(PROFILES) * len(FORMATS)
    assert all(r["passed30"] is None for r in rows)


def test_pinned_input_cannot_be_substituted():
    data, entry = synthetic()
    release = entry["releases"][0]
    assert pinned_file(data, release, release["primary"])
    data[next(iter(data))] += b" "
    with pytest.raises(ValueError, match="Unverified"):
        pinned_file(data, release, release["primary"])


def test_deterministic_full_fixture_respects_alternatives_and_read_only_elements():
    schema = {
        "elements": [
            {
                "idShort": "A",
                "modelType": "Property",
                "eitherOr": "choice",
                "repeatable": True,
            },
            {"idShort": "B", "modelType": "Property", "eitherOr": "choice"},
            {"idShort": "C", "modelType": "Capability", "readOnly": True},
            {"idShort": "D", "modelType": "Capability"},
            {"idShort": "Report", "modelType": "File"},
        ]
    }
    form, details = build_profile(schema, "90000@1.2", "full")
    assert build_profile(schema, "90000@1.2", "full") == (form, details)
    assert details["exclusiveAlternatives"] == ["B"] and "B" not in form["elements"]
    assert details["unsupported"] == ["C (read-only Capability)"]
    assert not form["elements"]["C"]
    assert form["elements"]["D"]["capability"]["displayName"]["en"]
    assert len(form["elements"]["A"]["occurrences"]) == 1
    assert leaf_count({"v": 0, "flag": False, "empty": ["", None]}) == 2


def test_comparison_detects_content_change_repeated_id_and_misrouted_links():
    source = {"conceptDescriptions": [{"id": "urn:x", "text": "old"}] * 2}
    revised = {"conceptDescriptions": [{"id": "urn:x", "text": "replaced"}]}
    delta = concept_delta(source, revised)
    assert delta["missing"] == ["urn:x"] and delta["changed"] == ["urn:x"]
    schema = {
        "submodelId": "urn:old",
        "elements": [
            {
                "idShort": "Index",
                "modelType": "ReferenceElement",
                "referenceTargets": {"value": {"prefix": ["urn:old", "Positions"]}},
            },
            {
                "idShort": "Serial",
                "modelType": "Property",
                "valueType": "xs:unsignedLong",
            },
        ],
    }
    data = {
        "metadata": {"submodelId": "urn:new"},
        "elements": {"Index": {"value": "0"}, "Serial": {"value": "9007199254740993"}},
    }
    out = {
        "submodels": [
            {
                "id": "urn:new",
                "submodelElements": [
                    {
                        "idShort": "Index",
                        "modelType": "ReferenceElement",
                        "value": {
                            "type": "ModelReference",
                            "keys": [{"value": v} for v in ("urn:new", "Other", "0")],
                        },
                    },
                    {
                        "idShort": "Serial",
                        "modelType": "Property",
                        "valueType": "xs:unsignedLong",
                        "value": "9007199254740992",
                    },
                ],
            }
        ]
    }
    assert field_delta(schema, data, out)["differences"] == [
        "model.Index.value.prefix",
        "model.Serial.value",
    ]
    assert "shell ID" in identity_issues(
        {},
        out,
        {
            "submodelId": "urn:new",
            "aasId": "urn:a",
            "globalAssetId": "urn:b",
            "assetKind": "Instance",
        },
    )


def test_unrelated_or_dropped_attachments_cannot_pass():
    bytes_ = io.BytesIO()
    with ZipFile(bytes_, "w") as archive:
        archive.writestr("aasx/data.json", json.dumps({}))
        archive.writestr("aasx/extra.txt", "extra")
    wanted = {
        "modelType": "File",
        "value": "/aasx/input.txt",
        "contentType": "text/plain",
    }
    form = {"attachments": [{"path": wanted["value"], "sha256": sha(b"missing")}]}
    result = file_delta(bytes_.getvalue(), {}, form, "aasx", wanted)
    assert result["issues"] == [
        "model file not related /aasx/input.txt",
        "upload omitted /aasx/input.txt",
        "unlinked parts aasx/extra.txt",
    ]


def test_cli_comparison_never_calls_an_unknown_failure_an_upstream_defect():
    message = "Missing contentType @ /submodels/0"
    failed = {
        "http": 200,
        "passed": False,
        "errors": ["Check", "Check meta model", message],
    }
    assert classify_cli(failed, failed) == "source-match"
    assert classify_cli(failed, None) == "no-companion"
    assert classify_cli(failed, {**failed, "errors": ["Check"]}) == "new-message"
    namespace = (
        "invalid namespace, got '{https://admin-shell.io/aas/3/1}environment' @ /"
    )
    assert (
        classify_cli({**failed, "errors": ["Checking aasx/data.xml", namespace]}, None)
        == "namespace-limit"
    )
    assert (
        classify_cli({**failed, "errors": [namespace, message]}, failed)
        == "new-message"
    )


@pytest.fixture(scope="module")
def published_report():
    from scripts import audit_classic

    data, entry = synthetic()
    fetcher = Source()
    app = create_application()
    app.dependency_overrides[get_fetcher] = lambda: fetcher
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            audit_classic,
            "engine",
            lambda *args: {"http": 200, "passed": True, "errors": [], "warnings": []},
        )
        client = TestClient(app)
        try:
            row = line_report(client, fetcher, data, entry, PROFILES, cli=True)
        finally:
            client.close()
    corpus = {"entries": [entry], "commit": audit_classic.UPSTREAM}
    report = {
        "profiles": list(PROFILES),
        "legacyCLI": True,
        "tools": audit_classic.PINS,
        "uncommittedApplicationOrScripts": False,
        "upstream": audit_classic.UPSTREAM,
        "rows": [row],
        "summary": summary([row]),
    }
    return report, corpus


def test_published_table_requires_all_profiles_and_hashes_the_substantive_results(
    published_report,
):
    from copy import deepcopy

    from scripts.classic_table import gate, render, validate

    report, corpus = deepcopy(published_report)
    row = report["rows"][0]
    validate(report, corpus)
    assert "90000@1.0" in render(report)
    assert "--checked-json" in render(report)
    validate({**report, "checkedJson": False}, corpus)
    frozen = gate([row])
    rerun = deepcopy(row)
    result = rerun["profiles"][1]["exports"]["aasx"]
    result["durationMs"] += 12
    result["artifactSha256"] = "0" * 64
    assert gate([rerun]) == frozen
    result["modelSha256"] = "f" * 64
    assert gate([rerun]) != frozen
    for changes in (
        {"legacyCLI": False},
        {"checkedJson": True},
        {"checkedJson": "false"},
        {"uncommittedApplicationOrScripts": True},
        {"summary": []},
        {"rows": []},
        {"profiles": ["full"]},
    ):
        with pytest.raises(ValueError):
            validate(report | changes, corpus)
    row["profiles"][0]["exports"]["json"]["engine30"]["http"] = 503
    with pytest.raises(ValueError, match="CLI"):
        validate(report, corpus)


@pytest.mark.parametrize(
    ("section", "path", "replacement"),
    [
        ("case", "exports.aasx", {"http": 422, "issues": []}),
        ("export", "sdk31", ["invalid"]),
        ("export", "engine30.classification", "namespace-limit"),
        ("export", "engine30.errors", ["unexpected issue"]),
        ("export", "strictReader", ["could not reopen"]),
        ("export", "strictReader", None),
        ("export", "files", None),
        ("export", "files.issues", ["missing part"]),
        ("export", "fields.differences", ["different value"]),
        ("export", "identity", ["stale identifier"]),
        ("export", "concepts.changed", ["different definition"]),
        ("case", "unsupported", ["read-only"]),
        ("source", "readWarnings", ["Element missing from the form"]),
        ("export", "modelSha256", "0" * 64),
        ("case", "validation.errors", [{"code": "required"}]),
    ],
)
def test_inconsistent_verdict_fails_even_with_recomputed_totals(
    published_report, section, path, replacement
):
    from copy import deepcopy

    from scripts.classic_table import validate

    report, corpus = deepcopy(published_report)
    row = report["rows"][0]
    case = row["profiles"][1]
    result = case["exports"]["aasx"]
    assert result["issues"] == []
    target = {"case": case, "source": row["source"], "export": result}[section]
    *parents, key = path.split(".")
    for parent in parents:
        target = target[parent]
    if replacement is None:
        del target[key]
    else:
        target[key] = replacement
    report["summary"] = summary(report["rows"])
    with pytest.raises(ValueError, match="disagree|Missing package"):
        validate(report, corpus)


@pytest.mark.parametrize("status", [400, 422])
def test_refused_download_never_displays_as_ok(status):
    record = {"http": status, "issues": []}
    case = {"validation": {"valid": True}, "exports": {"json": record}}
    assert outcome(case, "json") == "Hold"


def test_readme_and_guide_count_only_six_clean_published_checks():
    import csv
    from collections import defaultdict

    from scripts.classic_table import LOCK, PAGE, ROOT

    profiles = defaultdict(dict)
    with LOCK.open(encoding="utf-8", newline="") as stream:
        for item in csv.DictReader(stream):
            if item["Status"] == "published":
                line = profiles[item["Line"]]
                assert item["Profile"] not in line
                line[item["Profile"]] = all(
                    item[k] == "OK" for k in ("Standalone", "JSON package", "XML package")
                )
    assert profiles and all(set(row) == set(PROFILES) for row in profiles.values())
    passed = sum(row["required"] and row["full"] for row in profiles.values())
    count = f"{passed} of {len(profiles)}"
    assert f"**{count} published lines**" in PAGE.read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"**{count}** passed all six" in readme


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_source_hold_is_distinct_from_an_invalid_form(fmt):
    validation = {"valid": False, "errors": [{"code": "required"}]}
    case = {"validation": validation, "exports": {}}
    assert outcome(case, fmt) == cell(case) == "Form"
    validation["errors"].append({"code": "source_incomplete"})
    assert outcome(case, fmt) == cell(case) == "Source"


def test_checked_json_trial_uses_versioned_routes_and_preserves_output_names():
    data, entry = synthetic()
    fetcher = Source()
    app = create_application()
    app.dependency_overrides[get_fetcher] = lambda: fetcher
    requests = []
    client = TestClient(app)
    client.event_hooks["request"].append(
        lambda request: requests.append(request.url.params.get("format"))
        if request.url.path == "/api/export/pinned" else None
    )
    try:
        row = line_report(
            client, fetcher, data, entry, ["required"], cli=False, checked_json=True
        )
    finally:
        client.close()
    assert set(requests) == {"json-3.1", "aasx-json-3.1", "aasx-xml"}
    exports = row["profiles"][0]["exports"]
    assert set(exports) == {"json", "aasx", "aasx-xml"}
    assert all(r["http"] == 200 and not r["sdk31"] for r in exports.values())
