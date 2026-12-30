# SPDX-License-Identifier: MPL-2.0
"""Exercise real instance IDs, typed list origins, selected parts and major release holds.

Run in backend with PYTHONPATH=. python -m scripts.audit_instance_migrations
/path/to/submodel-templates --report /tmp/instances.json. Uses synthetic values.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import logging
from collections import Counter
from itertools import pairwise
from pathlib import Path
from urllib.parse import quote

from fastapi.testclient import TestClient

from app.dependencies import get_fetcher, get_migration_service
from app.main import app
from app.services.parser import ParserService
from app.services.studio.model_sources import RESOURCES
from app.services.template_ops.migration_check import _files
from app.services.template_ops.migration_service import MigrationService
from scripts.audit_draft_migrations import Pinned, checked, compare, flatten, populated
from scripts.audit_template_coverage import generate_required_form_data

PATCH = {
    "02003": ("2.0", "2.0.1", "2.0.2", "2.0.3", "2.0.4"),
    "02006": ("3.0", "3.0.1", "3.0.2", "3.0.3"),
    "02023": ("1.0", "1.0.1", "1.0.2", "1.0.3"),
}
PROFILES = ("required", "expanded")
MAJOR = {
    "02006": ("3.0.3", "4.0"),
    "02003": ("1.2.1", "2.0.4"),
    "02023": ("0.9", "1.0.3"),
}
IDENTITY = {
    "aasId": "urn:example:shell:p402",
    "globalAssetId": "urn:example:asset:p402",
    "submodelId": "urn:example:submodel:p402",
    "assetKind": "Instance",
}
FORMATS = ("aasx", "aasx-xml")
# The required form also fills the retained Markings row. Both profiles now
# cross the change in orderRelevant, so neither row can move automatically.
# Any change in either direction requires an explicit look at the release files.
REVIEW = {
    ("02003", "2.0.1", "2.0.2", "required"): "supplementalSemanticIds",
    ("02003", "2.0.1", "2.0.2", "expanded"): "supplementalSemanticIds",
    ("02006", "3.0", "3.0.1", "expanded"): "supplementalSemanticIds",
    ("02006", "3.0.2", "3.0.3", "required"): "orderRelevant",
    ("02006", "3.0.2", "3.0.3", "expanded"): "orderRelevant",
}


def cases(entries: list[dict]):
    by_version = {}
    for entry in entries:
        number = entry["number"]
        if number not in MAJOR:
            continue
        versions = []
        for release in reversed(entry["releases"]):
            key = number, release["version"]
            if key in by_version:
                raise ValueError(f"Ambiguous source {key}")
            by_version[key] = (entry, release)
            versions.append(by_version[key])
        if entry["status"] == "published":
            for older, newer in pairwise(versions):
                yield "patch", older, newer
    for number, (old, new) in MAJOR.items():
        yield "major", by_version[number, old], by_version[number, new]


def fixture(schema: dict, profile: str) -> tuple[dict, list[dict]]:
    form = (
        generate_required_form_data(schema)
        if profile == "required"
        else populated(schema)
    )
    administration = schema.get("administration") or {}
    form["metadata"] = {
        **IDENTITY,
        "idShort": schema["idShort"],
        "administration": {
            "version": administration.get("version") or "",
            "revision": administration.get("revision") or "",
            "templateId": administration.get("templateId") or schema["submodelId"],
        },
    }
    parts = []

    def select(node, element):
        if element.get("modelType") == "File" and node.get("value"):
            path = f"/aasx/files/part-{len(parts) + 1}.txt"
            data = ("P-402 synthetic file " + path + "\n").encode()
            node.update(value=path, contentType="text/plain")
            parts.append(
                {
                    "path": path,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "contentType": "text/plain",
                    "dataBase64": base64.b64encode(data).decode(),
                }
            )
        children = {item["idShort"]: item for item in element.get("elements") or []}
        for name, child in (node.get("elements") or {}).items():
            select(child, children[name])
        originals = element.get("items") or []
        for index, row in enumerate(node.get("items") or []):
            row["sourceItem"] = index if index < len(originals) else "new"
            select(
                row,
                originals[index] if index < len(originals) else element["itemTemplate"],
            )

    select(form, schema)
    return form, parts


def verify(client, entry, release, fmt, form, parts):
    response = client.post(
        "/api/export/" + quote(entry["name"], safe=""),
        params={
            "version": release["version"],
            "format": fmt,
            "status": entry["status"],
        },
        json={**form, "attachments": parts},
    )
    if response.status_code == 422:
        return {"http": 422, "code": response.json()["code"]}
    response.raise_for_status()
    output = ParserService().parse_aasx_to_ui_schema(response.content)
    actual = output["aas"]
    if (
        actual["id"] != IDENTITY["aasId"]
        or actual["assetInformation"]["globalAssetId"] != IDENTITY["globalAssetId"]
        or actual["assetInformation"]["assetKind"] != "INSTANCE"
        or output["submodelId"] != IDENTITY["submodelId"]
        or output["submodelId"] not in actual["submodelRefs"]
    ):
        raise AssertionError("The AAS, asset, submodel or shell reference changed.")
    files = _files(response.content)
    for part in parts:
        expected = (bytes.fromhex(part["sha256"]), part["contentType"])
        if files.get(part["path"]) != expected:
            raise AssertionError("Selected attachment changed.")
    differences = compare(flatten(form), flatten(output, parsed=True))
    return {
        "http": 200,
        "identity": True,
        "selectedFiles": len(parts),
        "differences": differences,
    }


def exercise(client, kind, before, after, profile):
    entry, source, raw = before
    target_entry, target, target_bytes = after
    parser = ParserService()
    form, parts = fixture(parser.parse_aasx_to_ui_schema(raw), profile)
    fingerprint = hashlib.sha256(raw).hexdigest()
    request = {
        "source_template": entry["name"],
        "source_status": entry["status"],
        "source_version": source["version"],
        "source_sha256": fingerprint,
        "target_template": target_entry["name"],
        "target_status": target_entry["status"],
        "target_version": target["version"],
        "form_data": form,
        "attachments": parts,
    }
    response = client.post("/api/template-ops/migrate-form", json=request)
    response.raise_for_status()
    body = response.json()
    pairs = body["value_migrations"]
    submitted = flatten(form)
    if (
        body["source_sha256"] != fingerprint
        or body["target_sha256"] != hashlib.sha256(target_bytes).hexdigest()
        or {item["original_path"] for item in pairs} != submitted.keys()
        or len(pairs) != len(submitted)
        or any(part["dataBase64"] in response.text for part in parts)
    ):
        raise AssertionError(
            "The migration did not account for the original draft and releases."
        )
    row = {
        "number": entry["number"],
        "name": entry["name"],
        "transition": kind,
        "older": source["version"],
        "newer": target["version"],
        "sourceStatus": entry["status"],
        "targetStatus": target_entry["status"],
        "sourceSha256": fingerprint,
        "targetSha256": body["target_sha256"],
        "profile": profile,
        "paths": len(pairs),
        "unmapped": [v["original_path"] for v in pairs if v["migrated_path"] is None],
        "selectedFiles": len(parts),
        "decision": "apply" if body["can_apply"] else "review",
        "warnings": body["warnings"],
    }
    if not body["can_apply"]:
        if (
            body["migrated_form_data"] is not None
            or not body["warnings"]
            or body["verified_attachments"]
        ):
            raise AssertionError("A held migration exposed an applicable draft.")
        review = body["review"]
        groups = review["groups"]
        covered = {path for group in groups for path in group["paths"]}
        indexed = sorted(i for group in groups for i in group["warning_indexes"])
        if (
            not set(row["unmapped"]).issubset(covered)
            or not covered.issubset(submitted)
            or indexed != list(range(len(row["warnings"])))
            or review["selected_file_sha256s"] != [part["sha256"] for part in parts]
            or len(bytes.fromhex(review["sha256"])) != 32
        ):
            raise AssertionError("Incomplete review coverage for a held draft.")
        row["review"] = review
        return row
    if kind == "major":
        raise AssertionError("A change of meaning requires independent review.")
    actual = body["migrated_form_data"]
    if (
        not body["target_verified"]
        or body.get("review") is not None
        or body["migration_coverage"] != 1
        or row["warnings"]
        or row["unmapped"]
        or "attachments" in actual
        or body["verified_attachments"]
        != [{k: v for k, v in part.items() if k != "dataBase64"} for part in parts]
    ):
        raise AssertionError("Incomplete migration proof.")
    migrated = flatten(actual)
    if submitted.keys() != migrated.keys():
        raise AssertionError("Unexpected target paths.")
    for path, data in submitted.items():
        for key in data.keys() - {"elements", "items"}:
            if key not in migrated[path] or migrated[path][key] != data[key]:
                raise AssertionError(f"Changed a supplied value at {path}.{key}")
    row["exports"] = {
        fmt: verify(client, target_entry, target, fmt, actual, parts) for fmt in FORMATS
    }
    if row["exports"]["aasx"]["http"] != 200 or any(
        item.get("differences") for item in row["exports"].values()
    ):
        raise AssertionError(f"An offered target did not reopen exactly: {row}")
    return row


def run(mirror: Path):
    catalogue = json.loads((RESOURCES / "idta-catalogue.json").read_bytes())
    store = Pinned()
    migration = MigrationService(store, ParserService())
    overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_fetcher] = lambda: store
    app.dependency_overrides[get_migration_service] = lambda: migration
    rows = []
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            for kind, older, newer in cases(catalogue["entries"]):
                releases = []
                for entry, release in (older, newer):
                    data = checked(mirror, release)
                    store.files[
                        f"{entry['status']}/{entry['name']}/{release['version']}"
                    ] = data
                    releases.append((entry, release, data))
                for profile in PROFILES:
                    rows.append(exercise(client, kind, *releases, profile))
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(overrides)
    counts = {
        kind: dict(Counter(r["decision"] for r in rows if r["transition"] == kind))
        for kind in ("patch", "major")
    }
    return {"commit": catalogue["commit"], "summary": counts, "rows": rows}


def check_baseline(report: dict):
    """Refuse an apparent improvement caused by dropping a profile or format."""
    rows = report["rows"]
    keys = [(r["number"], r["older"], r["newer"], r["profile"]) for r in rows]
    expected = {
        (number, old, new, profile): "patch"
        for number, versions in PATCH.items()
        for old, new in pairwise(versions)
        for profile in PROFILES
    }
    expected.update(
        {
            (number, old, new, profile): "major"
            for number, (old, new) in MAJOR.items()
            for profile in PROFILES
        }
    )
    if set(keys) != expected.keys() or len(keys) != len(expected):
        raise ValueError(
            "Review the pinned release matrix before changing the baseline."
        )
    for key, row in zip(keys, rows, strict=True):
        if row["transition"] != expected[key]:
            raise ValueError(f"Incorrect transition at {key}")
        if row["transition"] == "major":
            if row["decision"] != "review" or not row["warnings"]:
                raise ValueError(f"Unexpected major migration result for {key}")
        elif key[:3] == ("02003", "2.0", "2.0.1"):
            # Reading either patch drops distinct text under a repeated language
            # code. Both form profiles must stop before an export is offered.
            if (
                row["decision"] != "review"
                or row.get("exports")
                or row["warnings"]
                != [
                    "A selected package has unresolved reader warnings.",
                    "Target validation failed at source.",
                ]
            ):
                raise ValueError(f"Expected a source integrity hold at {key}")
        elif key in REVIEW:
            if (
                row["decision"] != "review"
                or row.get("exports")
                or not any(REVIEW[key] in w for w in row["warnings"])
            ):
                raise ValueError(
                    f"Expected a documented semantic or list change at {key}"
                )
            if REVIEW[key] == "orderRelevant" and (
                "Markings" not in row.get("unmapped", [])
                or "Markings could not be migrated (changed orderRelevant)."
                not in row["warnings"]
            ):
                raise ValueError(f"Expected a review of the Markings list at {key}")
        elif row["decision"] != "apply" or any(
            row["exports"].get(fmt)
            != {
                "http": 200,
                "identity": True,
                "selectedFiles": row["selectedFiles"],
                "differences": [],
            }
            for fmt in FORMATS
        ):
            raise ValueError(f"Both encodings must reopen for {key}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mirror", type=Path)
    cli.add_argument("--report", type=Path, required=True)
    args = cli.parse_args()
    logging.disable(logging.CRITICAL)
    report = run(args.mirror)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report["summary"], indent=2))
    check_baseline(report)
