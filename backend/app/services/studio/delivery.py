"""Delivery evidence describes the exact bytes returned to the caller."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import published, reader, releases
from .attachments import file_checks
from .buyer import buyer_checks, definition_issue, read_buyer
from .buyer_schema import Buyer, BuyerV2
from .material import material_id_differences
from .models import (
    ENGINES,
    FORMATS,
    GuideMatch,
    catalogue,
    check_guide,
    compact,
    issue,
    legacy_iec_count,
    match_guides,
    parse_model,
    serialize,
    source_for,
    verify_model,
)
from .package import Part, archive, decode_files, pack, unpack
from .requirement_checks import evaluate
from .safety import MAX_MODEL, MAX_TOTAL, StudioError, b64, digest


def identities(obj: dict) -> list[str]:
    return (
        [s["id"] for s in obj.get("assetAdministrationShells", [])]
        + [
            s["assetInformation"].get("globalAssetId", "")
            for s in obj.get("assetAdministrationShells", [])
        ]
        + [sm["id"] for sm in obj.get("submodels", [])]
    )


def _identity_checks(obj: dict, peers: set[str]) -> list[dict]:
    shells = obj.get("assetAdministrationShells", [])
    subs = obj.get("submodels", [])
    if len(shells) != 1 or not subs:
        return [
            issue(
                "identity",
                "Product delivery needs one shell and at least one submodel.",
                "shell",
            )
        ]
    result = []
    ids = identities(obj)
    counts = Counter(ids)
    reserved = {
        value
        for entry in catalogue().values()
        for value in identities(entry["environment"])
    }
    reserved.update(t["sourceId"] for t in published.summaries().values())
    for index, value in enumerate(ids):
        path = ["shell", "asset"][index] if index < 2 else f"submodels[{index - 2}].id"
        if not value.strip() or value != value.strip():
            result.append(
                issue(
                    "identity",
                    "Provide a non-empty ID without surrounding spaces.",
                    path,
                )
            )
        elif value in reserved or "/SubmodelTemplate/" in value:
            result.append(
                issue(
                    "identity",
                    "Replace the inherited template ID with a product ID.",
                    path,
                )
            )
        elif counts[value] > 1 or value in peers:
            result.append(
                issue(
                    "identity", "This ID is already in use. Assign a distinct ID.", path
                )
            )
    linked = [ref.get("keys", []) for ref in shells[0].get("submodels", [])]
    links = [
        keys[0]["value"]
        for keys in linked
        if len(keys) == 1 and keys[0]["type"] == "Submodel"
    ]
    if len(linked) != len(links) or Counter(links) != Counter(sm["id"] for sm in subs):
        result.append(
            issue(
                "identity",
                "Each submodel must have one matching shell reference.",
                "shell",
            )
        )
    if any(sm.get("kind") == "Template" for sm in subs):
        result.append(
            issue("identity", "Create a product instance before delivery.", "shell")
        )
    return result


def _package_issues(
    obj: dict,
    peers: set[str],
    parts: list[Part],
    matches: tuple[GuideMatch, ...],
    *,
    buyer: Buyer | None = None,
) -> list[dict]:
    issues = _identity_checks(obj, peers)
    supplied = None
    if buyer and "definitions" in buyer.require:
        supplied = {cd["id"]: cd for cd in obj.get("conceptDescriptions", [])}

    # Compare definitions while the guide is still in the bounded plan cache.
    # Preserve supplier order and report each release's definition issues last.
    checked: set[str] = set()
    definitions = []
    for match in matches:
        issues.extend(check_guide(match))
        if supplied is not None and match.code and match.code not in checked:
            checked.add(match.code)
            if problem := definition_issue(match.code, supplied):
                definitions.append(problem)

    embedded = buyer is not None and "embedded" in buyer.require
    issues.extend(file_checks(obj, parts, matches, embedded=embedded))
    if buyer:
        issues.extend(buyer_checks(buyer, parts, matches))
    return issues + definitions


def _template_sources(
    matches: tuple[GuideMatch, ...],
) -> tuple[list[str | None], list[dict]]:
    """Include unknowns in the ordered list, and cite only recognized guides."""
    numbers: list[str | None] = []
    sources = []
    for match in matches:
        if match.code is None:
            numbers.append(None)
            continue
        source = source_for(match.code)
        numbers.append(source["number"])
        summary = {
            k: source[k] for k in ("number", "title", "version", "semanticId", "sha256")
        }
        sources.append({**summary, "submodel": match.position})
    return numbers, sources


def inspect(data: bytes, fmt: str, target: str | None = None) -> dict:
    if fmt == "aasx":
        body, encoding, parts, notes = unpack(data)
        fmt += "-" + encoding
    else:
        body, encoding, parts, notes = data, fmt, [], []
    basis = (
        "xml-namespace"
        if encoding == "xml"
        else "delivery-report"
        if target
        else "default"
    )
    obj, target = parse_model(body, encoding, target or "3.1")
    if not obj.get("submodels") and not obj.get("assetAdministrationShells"):
        raise StudioError("This file has no shell or submodel to work on.")
    issues = [issue("files", message) for message in notes]
    issues += verify_model(obj, target)
    # Resolve each guide before checking reserved source IDs.
    issues += _package_issues(obj, set(), parts, match_guides(obj))
    try:
        decode_files([p.as_json() for p in parts])
    except StudioError as exc:
        raise StudioError(
            f"Unable to preserve the original attachment safely. {exc}"
        ) from exc
    return {
        "environment": obj,
        "files": [p.as_json() for p in parts],
        "source": {
            "sha256": digest(data),
            "size": len(data),
            "format": fmt,
            "target": target,
            "targetBasis": basis,
            "engine": ENGINES[target],
            "issues": issues[:150],
            "legacyIec61360": legacy_iec_count(obj, target),
            "materialIdDifferences": material_id_differences(obj),
        },
    }


@dataclass
class _Batch:
    """Request-local caches. Never share supplier data or product verdicts."""

    unavailable: dict[str, str] = field(default_factory=dict)
    requests: dict[bytes, BuyerV2] = field(default_factory=dict)

    def check_plan(self, code: str | None) -> None:
        if code and code in self.unavailable:
            raise releases.PlanUnavailable(code, self.unavailable[code])

    def buyer(self, profile: object) -> Buyer | None:
        if not isinstance(profile, dict) or profile.get("schemaVersion") != 2:
            return read_buyer(profile)
        guides = profile.get("guides")
        if self.unavailable and isinstance(guides, list):
            for entry in guides:
                if isinstance(entry, dict) and isinstance(entry.get("guide"), str):
                    self.check_plan(entry["guide"])
        # Compare complete wire values, including pins, severity and JSON types.
        key = compact(profile)
        if key in self.requests:
            return self.requests[key]
        validated = read_buyer(profile)
        if isinstance(validated, BuyerV2):
            if len(self.requests) == 8:
                self.requests.pop(next(iter(self.requests)))
            self.requests[key] = validated
        return validated


def review(
    payload: dict,
    peers: set[str],
    *,
    include_data: bool = True,
    batch_state: _Batch | None = None,
) -> tuple[dict, bytes | None]:
    obj = payload.get("environment")
    if not isinstance(obj, dict) or len(compact(obj)) > MAX_MODEL:
        raise StudioError("Provide one AAS environment under 6 MiB.")
    profile = payload.get("buyer")
    buyer = batch_state.buyer(profile) if batch_state else read_buyer(profile)
    fmt = buyer.format if buyer else payload.get("format", "aasx-json")
    target = buyer.target if buyer else payload.get("target", "3.1")
    if target not in ENGINES or fmt not in FORMATS:
        raise StudioError("Select an AAS version and a supported serialization.")
    shell_format = fmt.startswith("aasx-")
    encoding = fmt.rsplit("-", 1)[-1]
    parts = decode_files(payload.get("files", []))
    report: dict[str, Any] = {
        "format": fmt,
        "target": target,
        "engine": ENGINES[target],
        "buyer": buyer.model_dump() if buyer else None,
        "parts": [part.as_json(include_data=False) for part in parts],
        "reader": {"status": "not-tested"},
        "issues": [],
        "roundtrip": False,
        "ready": False,
    }
    if isinstance(buyer, BuyerV2):
        report["buyerSha256"] = digest(compact(report["buyer"]))
    try:
        problems = verify_model(obj, target)
    except StudioError as exc:
        report["issues"] = [issue("model", str(exc), getattr(exc, "path", ""))]
        return report, None
    report["ids"] = identities(obj)
    report["definitions"] = len(obj.get("conceptDescriptions", []))
    report["legacyIec61360"] = legacy_iec_count(obj, target)
    report["materialIdDifferences"] = material_id_differences(obj)
    matches = match_guides(obj)
    if batch_state:
        for match in matches:
            batch_state.check_plan(match.code)
    report["templates"], report["templateSources"] = _template_sources(matches)
    problems += _package_issues(obj, peers, parts, matches, buyer=buyer)
    if isinstance(buyer, BuyerV2):
        report["requirements"] = evaluate(buyer, matches, problems)
    if payload.get("unresolvedInput"):
        problems.append(
            issue(
                "input",
                "Review the unresolved spreadsheet import notes before delivery.",
                "source",
            )
        )
    if not shell_format and parts:
        problems.append(
            issue(
                "files",
                "Standalone JSON and XML cannot include package files. Use AASX or replace attachments with external links.",
                "format",
            )
        )
    report["issues"] = sorted(
        problems, key=lambda problem: problem["severity"] != "error"
    )[:150]
    if any(p["severity"] == "error" for p in problems):
        return report, None
    serialized = serialize(obj, encoding, target)
    data = pack(serialized, encoding, parts) if shell_format else serialized
    if len(data) > MAX_TOTAL:
        raise StudioError("The resulting file exceeds 20 MiB.")
    if shell_format:
        model_bytes, read_format, read_parts, notes = unpack(data)
    else:
        model_bytes, read_format, read_parts, notes = data, encoding, [], []
    reopened, version_read = parse_model(model_bytes, read_format, target)
    if (
        notes
        or version_read != target
        or reopened != obj
        or sorted(read_parts, key=lambda p: p.path)
        != sorted(parts, key=lambda p: p.path)
        or verify_model(reopened, target)
    ):
        raise StudioError(
            "The delivered model or files changed during read-back. Download was blocked."
        )
    report.update(roundtrip=True, sha256=digest(data), size=len(data))
    if shell_format:
        report["reader"] = reader.independent(data, obj, parts)
    if report["reader"]["status"] != "passed" and (
        shell_format or (buyer and "reader" in buyer.require)
    ):
        required = bool(buyer and "reader" in buyer.require)
        report["issues"].append(
            issue(
                "buyer" if required else "reader",
                reader.reader_message(report["reader"], obj, target, fmt),
                report["reader"].get("firstDifference") or "",
                warning=not required,
            )
        )
        if required:
            return report, None
    report["ready"] = True
    if include_data:
        report["data"] = b64(data)
    return report, data


def batch(payload: dict, peers: set[str], check_connection: Callable[[], None]) -> dict:
    rows = payload.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise StudioError("Select between one and 100 products.")
    known: Counter[str] = Counter()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("environment"), dict):
            raise StudioError("Each row needs a named product and its environment.")
        try:
            known.update(identities(row["environment"]))
        except (KeyError, TypeError, AttributeError) as exc:
            raise StudioError("A product is missing its identity information.") from exc
    collisions = peers | {key for key, count in known.items() if count > 1}
    state = _Batch()
    outcomes = []
    files = {}
    total = 0
    for i, row in enumerate(rows, start=1):
        check_connection()
        name = str(row.get("label") or f"Product {i}")[:120]
        entry: dict[str, Any] = {
            "index": i,
            "label": name,
            "sourceRow": row.get("sourceRow"),
        }
        try:
            report, data = review(
                row, collisions, include_data=False, batch_state=state
            )
            entry["report"] = report
            if data is not None:
                ext = report["format"].split("-")[0]
                slug = (
                    re.sub(r"[^a-zA-Z0-9._-]+", "-", name).strip(".-")[:70] or "product"
                )
                key = f"{i:03d}-{slug}.{ext}"
                if total + len(data) > MAX_TOTAL:
                    raise StudioError(
                        "The combined download exceeds 20 MiB. Export this product separately."
                    )
                total += len(data)
                files[key] = data
                entry["file"] = key
        except releases.PlanUnavailable as exc:
            state.unavailable[exc.code] = str(exc)
            entry["report"] = {"ready": False, "issues": [issue("template", str(exc))]}
        except releases.ReleaseMismatch:
            # An inconsistent registry invalidates all matches in this batch.
            raise
        except StudioError as exc:
            entry["report"] = {"ready": False, "issues": [issue("input", str(exc))]}
        outcomes.append(entry)
    check_connection()
    files["manifest.json"] = compact({"products": outcomes})
    package = archive(files)
    return {
        "products": outcomes,
        "count": len(files) - 1,
        "sha256": digest(package),
        "data": b64(package),
    }
