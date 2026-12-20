"""Shared model, guide, file and buyer checks for outgoing and received products."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from . import published
from .attachments import file_checks
from .buyer import buyer_checks, definition_issue
from .buyer_schema import Buyer, BuyerV2
from .material import material_id_differences
from .models import (
    ENGINES,
    GuideMatch,
    catalogue,
    check_guide,
    compact,
    issue,
    legacy_iec_count,
    match_guides,
    parse_model,
    source_for,
)
from .package import Part, check_parts, unpack
from .requirement_checks import evaluate
from .safety import StudioError, digest

try:
    from . import reader
except ModuleNotFoundError as exc:
    # Preserve the buyer's policy on a machine without the independent SDK.
    # An unrelated broken import must still fail loudly.
    if (exc.name or "").split(".")[0] != "basyx":
        raise
    reader = None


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


def package_issues(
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


@dataclass(frozen=True)
class Product:
    environment: dict
    parts: list[Part]
    issues: list[dict]
    format: str
    target: str


def read_product(data: bytes, fmt: str, target: str) -> Product:
    """Parse exactly one model. XML always selects its own namespace."""
    if fmt == "aasx":
        body, encoding, parts, notes = unpack(data)
        fmt += "-" + encoding
    else:
        body, encoding, parts, notes = data, fmt, [], []
    obj, target = parse_model(body, encoding, target)
    if not obj.get("submodels") and not obj.get("assetAdministrationShells"):
        raise StudioError("This file has no shell or submodel to work on.")
    try:
        # OPC names have already passed safe_path. Check raw bytes directly
        # without making base64 copies of the attachments.
        check_parts(parts)
        for part in parts:
            part.validate()
    except StudioError as exc:
        raise StudioError(
            f"Unable to preserve the original attachment safely. {exc}"
        ) from exc
    return Product(
        obj, parts, [issue("files", message) for message in notes], fmt, target
    )


def base_report(fmt: str, target: str, parts: list[Part], buyer: Buyer | None) -> dict:
    report = {
        "format": fmt,
        "target": target,
        "engine": ENGINES[target],
        "buyer": buyer.model_dump() if buyer else None,
        "parts": [part.as_json(include_data=False) for part in parts],
        "reader": {"status": "not-tested"},
        "issues": [],
    }
    if isinstance(buyer, BuyerV2):
        report["buyerSha256"] = digest(compact(report["buyer"]))
    return report


def evaluate_product(
    report: dict,
    obj: dict,
    parts: list[Part],
    buyer: Buyer | None,
    peers: set[str],
    check_plan: Callable[[str | None], None] | None = None,
) -> list[dict]:
    """Evaluate the guides and buyer terms after structural model verification."""
    report["ids"] = identities(obj)
    report["definitions"] = len(obj.get("conceptDescriptions", []))
    report["legacyIec61360"] = legacy_iec_count(obj, report["target"])
    report["materialIdDifferences"] = material_id_differences(obj)
    matches = match_guides(obj)
    if check_plan:
        for match in matches:
            check_plan(match.code)
    report["templates"], report["templateSources"] = _template_sources(matches)
    problems = package_issues(obj, peers, parts, matches, buyer=buyer)
    if isinstance(buyer, BuyerV2):
        report["requirements"] = evaluate(buyer, matches, problems)
    return problems


Reader = Callable[[bytes, dict, list[Part]], dict | None]


def independent_read(data: bytes, obj: dict, parts: list[Part]) -> dict | None:
    """Resolve the installed independent reader at call time."""
    return reader.independent(data, obj, parts) if reader is not None else None


def read_back(
    report: dict,
    data: bytes,
    obj: dict,
    parts: list[Part],
    buyer: Buyer | None,
    *,
    probe: Reader | None = independent_read,
) -> bool:
    """Hand the actual AASX to BaSyx only after the package has passed inspection."""
    fmt = report["format"]
    package = fmt.startswith("aasx-")
    required = bool(buyer and "reader" in buyer.require)
    result = probe(data, obj, parts) if package and probe is not None else None
    if package and result is None:
        report["reader"] = {
            "status": "unreadable",
            "engine": "Independent AASX reader",
            "reason": "ReaderUnavailable",
        }
        report["issues"].append(
            issue(
                "buyer" if required else "reader",
                "The independent AASX reader is unavailable.",
                "reader",
                warning=not required,
            )
        )
        return not required
    if result is not None:
        report["reader"] = result
    if report["reader"]["status"] != "passed" and (package or required):
        report["issues"].append(
            issue(
                "buyer" if required else "reader",
                reader.reader_message(report["reader"], obj, report["target"], fmt)
                if reader is not None
                else "An independent AASX read-back could not be confirmed.",
                report["reader"].get("firstDifference") or "",
                warning=not required,
            )
        )
        return not required
    return True
