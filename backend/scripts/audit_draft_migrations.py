# SPDX-License-Identifier: MPL-2.0
"""Exercise every adjacent release in a local, hash-checked IDTA mirror.

Run from the root with PYTHONPATH=backend python backend/scripts/audit_draft_migrations.py
/path/to/submodel-templates --report /tmp/migrations.json. Uses synthetic data only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
from collections import Counter
from copy import deepcopy
from pathlib import Path
from urllib.parse import quote

from app.dependencies import get_fetcher, get_migration_service
from app.main import app
from app.services.parser import ParserService
from app.services.studio.model_sources import RESOURCES
from app.services.template_ops.migration_service import MigrationService
from app.utils.exact_numbers import exact_number
from app.utils.xsd_mapping import get_integer_bounds
from fastapi.testclient import TestClient
from scripts.audit_template_coverage import (
    build_required_element,
    generate_required_form_data,
)
from scripts.build_studio_catalogue import sample_values


def checked(mirror: Path, release: dict) -> bytes:
    primary = next(f for f in release["files"] if f["name"] == release["primary"])
    path = mirror / release["path"] / primary["name"]
    data = path.read_bytes()
    if len(data) != primary["bytes"] or hashlib.sha256(data).hexdigest() != primary["sha256"]:
        raise ValueError(f"Incorrect source bytes for {path}")
    return data


def populated(element: dict) -> dict:
    if element.get("modelType") == "SubmodelElementList":
        item = element.get("itemTemplate")
        return {"items": [populated(item)] if item else []}
    if "elements" in element:
        return {"elements": {e["idShort"]: populated(e) for e in element["elements"]}}
    return build_required_element(element, force=True) or {}


def repeated(form: dict) -> None:
    """Give nested lists independent, identifiable rows at the first two levels."""
    serial = 0

    def visit(node: dict, depth: int) -> None:
        nonlocal serial
        if node.get("value") == "Example":
            serial += 1
            node["value"] = f"AUDIT-{serial:04d}"
        for child in (node.get("elements") or {}).values():
            visit(child, depth)
        rows = node.get("items") or []
        if depth < 2 and len(rows) == 1:
            rows.append(deepcopy(rows[0]))
        for row in rows:
            visit(row, depth + 1)

    visit(form, 0)
    key = "EUDeclarationOfConformity"
    if key in form["elements"]:
        form["elements"][key]["items"] = [{"value": "EU-TEST-A"}, {"value": "EU-TEST-B"}]


def flatten(node: dict, parsed: bool = False, path: str = "") -> dict[str, dict]:
    """Independently index the raw request, the candidate and the package read-back."""
    result = {path: node} if path else {}
    children = node.get("elements") or {}
    pairs = ((e["idShort"], e) for e in children) if parsed else children.items()
    for name, child in pairs:
        result.update(flatten(child, parsed, f"{path}.{name}" if path else name))
    for index, row in enumerate(node.get("items") or []):
        result.update(flatten(row, parsed, f"{path}[{index}]"))
    return result


def compare(original: dict, actual: dict) -> list[str]:
    differences = []
    for path, node in original.items():
        out = actual.get(path)
        if out is None or ("items" in node and len(node["items"]) != len(out.get("items") or [])):
            differences.append(path)
            continue
        for key in ("value", "min", "max", "contentType", "first", "second", "globalAssetId"):
            if key not in node:
                continue
            value, seen = node[key], out.get(key)
            if value == seen or (value in (None, "") and seen in (None, "")):
                continue
            kind = out.get("valueType")
            if kind == "xs:boolean" and isinstance(seen, bool):
                if str(value) in (("true", "1") if seen else ("false", "0")):
                    continue
            if get_integer_bounds(kind) or kind in ("xs:decimal", "xs:float", "xs:double"):
                if exact_number(value) is not None and exact_number(value) == exact_number(seen):
                    continue
            differences.append(f"{path}.{key}")
    return differences


class Pinned:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    async def fetch_template_aasx(self, path: str) -> bytes:
        return self.files[path]


def exercise(client, store, entry, older, newer, profile, form):
    name, status = entry["name"], entry["status"]
    raw = store.files[f"{status}/{name}/{older['version']}"]
    req = dict(
        source_template=name,
        target_template=name,
        source_status=status,
        target_status=status,
        source_version=older["version"],
        target_version=newer["version"],
        source_sha256=hashlib.sha256(raw).hexdigest(),
        form_data=form,
    )
    row = dict(
        number=entry["number"],
        name=name,
        older=older["version"],
        newer=newer["version"],
        profile=profile,
        source_sha256=req["source_sha256"],
    )
    response = client.post("/api/template-ops/migrate-form", json=req)
    row["http"] = response.status_code
    if response.status_code == 422 and response.json()["code"] == "VALIDATION_FAILED":
        return {**row, "decision": "unreadable"}
    response.raise_for_status()
    result = response.json()
    original = flatten(form)
    candidate = result["migrated_form_data"] or result["preview_form_data"] or {}
    proposed = flatten(candidate)
    moves = {m["original_path"]: m["migrated_path"] for m in result["value_migrations"]}
    if original.keys() != moves.keys():
        raise AssertionError(f"An input path went unreported in {row}")
    for path, dest in moves.items():
        if dest is None:
            continue
        if path != dest or dest not in proposed:
            raise AssertionError(f"Unexpected move of {path} in {row}")
        for key, value in original[path].items():
            if key in ("items", "elements"):
                if key not in proposed[dest] or len(value) < len(proposed[dest][key]):
                    raise AssertionError(f"Unexpected shape of {path} in {row}")
            elif proposed[dest].get(key) != value:
                raise AssertionError(f"Changed {path}.{key} in {row}")
    allowed = result["can_apply"]
    if allowed != bool(result["migrated_form_data"]):
        raise AssertionError(f"Unsafe legacy response in {row}")
    row.update(
        target_sha256=result["target_sha256"],
        paths=len(moves),
        unmapped=list(path for path, destination in moves.items() if not destination),
        decision="apply" if allowed else "review",
        warnings=result["warnings"],
    )
    if candidate:
        export = client.post(
            "/api/export/" + quote(name, safe=""),
            json=candidate,
            params={"version": newer["version"], "status": status, "format": "aasx"},
        )
        row["target_export"] = export.status_code
        if export.status_code >= 500:
            raise AssertionError(f"Unexpected export failure in {row}")
        if export.status_code == 200:
            schema = ParserService().parse_aasx_to_ui_schema(export.content)
            row["readback_differences"] = compare(original, flatten(schema, parsed=True))
        if allowed and (
            not result["target_verified"]
            or row["warnings"]
            or row["unmapped"]
            or export.status_code != 200
            or row.get("readback_differences")
        ):
            raise AssertionError(f"Offered an unsafe draft in {row}")
    if entry["number"] == "02035-1" and profile == "repeated" and not allowed:
        raise AssertionError(f"Both declarations must survive in {row}")
    return row


def run(mirror: Path) -> dict:
    catalogue = json.loads((RESOURCES / "idta-catalogue.json").read_text())
    rows = []
    store = Pinned()
    parser = ParserService()
    service = MigrationService(store, parser)
    client = TestClient(app, raise_server_exceptions=False)
    old = app.dependency_overrides.copy()
    app.dependency_overrides[get_fetcher] = lambda: store
    app.dependency_overrides[get_migration_service] = lambda: service
    try:
        for entry in catalogue["entries"]:
            releases = list(reversed(entry["releases"]))
            for left, right in zip(releases, releases[1:]):
                store.files = {
                    f"{entry['status']}/{entry['name']}/{r['version']}": checked(mirror, r)
                    for r in (left, right)
                }
                try:
                    source = parser.parse_aasx_to_ui_schema(next(iter(store.files.values())))
                except ValueError:
                    source = {"elements": []}
                profiles = {
                    "required": generate_required_form_data(source),
                    "populated": populated(source),
                }
                if entry["number"] in {f"02035-{i}" for i in range(1, 8)} | {"02099-1"}:
                    form = deepcopy(profiles["required"])
                    sample_values(source, form)
                    repeated(form)
                    profiles["repeated"] = form
                for profile, form in profiles.items():
                    rows.append(exercise(client, store, entry, left, right, profile, form))
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(old)
    counts = {
        p: dict(Counter(r["decision"] for r in rows if r["profile"] == p))
        for p in ("required", "populated", "repeated")
    }
    return {"commit": catalogue["commit"], "profiles": counts, "rows": rows}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mirror", type=Path)
    cli.add_argument("--report", type=Path, required=True)
    args = cli.parse_args()
    logging.disable(logging.CRITICAL)
    report = run(args.mirror)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report["profiles"], indent=2))
