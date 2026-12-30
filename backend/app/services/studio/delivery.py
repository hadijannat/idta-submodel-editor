"""Delivery evidence describes the exact bytes returned to the caller."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import releases
from .buyer import read_buyer
from .buyer_schema import Buyer, BuyerV2
from .material import material_id_differences
from .models import (
    ENGINES,
    FORMATS,
    compact,
    issue,
    legacy_iec_count,
    match_guides,
    parse_model,
    serialize,
    verify_model,
)
from .package import archive, decode_files, pack, unpack
from .product_checks import (
    base_report,
    evaluate_product,
    identities,
    package_issues,
    read_back,
    read_product,
)
from .safety import MAX_MODEL, MAX_TOTAL, StudioError, b64, digest
from .writer_profiles import EXPLICIT_INSTANCE, prepare_for_writer

_REPORT_LIMIT = 150


def _findings(
    issues: list[dict], reader: list[dict] | None = None, *, errors_first: bool = False
) -> dict:
    """Count findings left out of the report and always retain read-back advice."""
    reserved = reader or []
    room = _REPORT_LIMIT - len(reserved)
    # A late blocking problem must not disappear behind a page of warnings.
    if errors_first or len(issues) > room:
        issues = sorted(issues, key=lambda problem: problem["severity"] != "error")
    result: dict = {"issues": issues[:room] + reserved}
    if len(issues) > room:
        result["omittedIssues"] = len(issues) - room
    return result


def inspect(data: bytes, fmt: str, target: str | None = None) -> dict:
    product = read_product(data, fmt, target or "3.1")
    obj, parts = product.environment, product.parts
    basis = (
        "xml-namespace"
        if product.format.endswith("xml")
        else "delivery-report"
        if target
        else "default"
    )
    fmt, target = product.format, product.target
    issues = product.issues + verify_model(obj, target)
    # Resolve each guide before checking reserved source IDs.
    issues += package_issues(obj, set(), parts, match_guides(obj))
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
            **_findings(issues),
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
    report = base_report(fmt, target, parts, buyer)
    report.update(roundtrip=False, ready=False)
    try:
        problems = verify_model(obj, target)
    except StudioError as exc:
        report["issues"] = [issue("model", str(exc), getattr(exc, "path", ""))]
        return report, None
    problems += evaluate_product(
        report,
        obj,
        parts,
        buyer,
        peers,
        batch_state.check_plan if batch_state else None,
    )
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
    if any(p["severity"] == "error" for p in problems):
        report.update(_findings(problems, errors_first=True))
        return report, None
    profile = payload.get("writerProfile")
    derived, count = prepare_for_writer(obj, profile, fmt, target=target)
    if profile is not None:
        report["writerProfile"] = profile
        if profile == EXPLICIT_INSTANCE:
            report["explicitInstanceDefaults"] = count
        else:
            report["explicitOrderDefaults"] = count
    if count and verify_model(derived, target):
        raise StudioError(
            "The writer profile produced an invalid model. Download was blocked."
        )
    obj = derived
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
    passed = read_back(report, data, obj, parts, buyer)
    report.update(_findings(problems, report["issues"]))
    if not passed:
        return report, None
    report["ready"] = True
    if include_data:
        report["data"] = b64(data)
    return report, data


def batch(payload: dict, peers: set[str], check_connection: Callable[[], None]) -> dict:
    if "writerProfile" in payload:
        raise StudioError(
            "A batch cannot set one writer profile for every row. "
            "Set writerProfile on each row instead."
        )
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
