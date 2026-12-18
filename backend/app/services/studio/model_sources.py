# SPDX-License-Identifier: MPL-2.0
"""Quick starts, released guides and the rules that match a submodel to one."""

from __future__ import annotations

import gzip
import zlib
from functools import lru_cache
from pathlib import Path

from . import published, releases
from .model_codecs import parse_model
from .model_data import semantic
from .package import unpack
from .safety import StudioError, digest

RESOURCES = Path(__file__).with_name("resources")

TEMPLATES = {
    "02006": ("Digital Nameplate", "4.0", "02006-4.0.aasx"),
    "02003": ("Technical Data", "2.0.4", "02003-2.0.4.json.gz"),
    "02004": ("Handover Documentation", "2.0.3", "02004-2.0.3.json.gz"),
    "02034": (
        "Creation and Classification of Materials",
        "1.0.1",
        "02034-1.0.1.json.gz",
    ),
    "02066": (
        "Process Variables for Manufacturing KPIs",
        "1.0.1",
        "02066-1.0.1.json.gz",
    ),
}


@lru_cache(maxsize=len(TEMPLATES))
def quick_start(number: str) -> dict:
    title, version, source = TEMPLATES[number]
    try:
        data = (RESOURCES / source).read_bytes()
        if source.endswith(".gz"):
            raw = gzip.decompress(data)
            obj, _ = parse_model(raw, "json")
        else:
            raw = data
            model, fmt, _, _ = unpack(data)
            obj, _ = parse_model(model, fmt)
        semantic_id = semantic(obj["submodels"][0])
    except (OSError, EOFError, zlib.error, StudioError, KeyError, IndexError) as exc:
        raise releases.ReleaseMismatch(
            "An installed quick start cannot be read."
        ) from exc
    return {
        "number": number,
        "title": title,
        "version": version,
        "environment": obj,
        "semanticId": semantic_id,
        "sha256": digest(raw),
    }


def catalogue(version: releases.Version | None = None) -> dict[str, dict]:
    # A v1 client needs only its original three files, even during a v2 rollout.
    expected = releases.pins(version) if version is not None else TEMPLATES
    return {key: quick_start(key) for key in TEMPLATES if key in expected}


@lru_cache(maxsize=1)
def _guide_index() -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    # Direct review, inspection and delivery need the same integrity checks as
    # discovery, even when the caller never requested the browser catalogue.
    current = releases.select(releases.CURRENT, catalogue(), published.summaries())
    for key, entry in current.items():
        index.setdefault(entry["semanticId"], []).append(key)
    return index


def has_guide(semantic_id: str) -> bool:
    """Whether a released guide or quick start uses this semantic ID."""
    return semantic_id in _guide_index()


def _matches_reference(
    sm: dict, reference: dict, template_id: str | None, *, shared_release: bool = False
) -> bool:
    if sm.get("semanticId") != reference:
        return False
    declared = sm.get("administration", {}).get("templateId")
    # Match the browser's codeOf when choosing among released guides. A
    # declared ID must select an exact candidate. A sole guide may omit its
    # ID, and a staged guide without an ID still vetoes an ambiguous match.
    return (
        declared is None
        or template_id == declared
        or (template_id is None and not shared_release)
    )


def template_of(sm: dict) -> str | None:
    semantic_id = semantic(sm)
    matches = _guide_index().get(semantic_id, [])
    if not matches:
        return None
    staged = published.staged_identities(semantic_id)
    if len(matches) == 1 and not staged:
        return matches[0]
    # IDTA reuses semantic keys across the general and battery templates.
    # Handover 2.0.3 and 2.0.4 even share a templateId. Preserve case, key
    # type and key order, and refuse an ambiguous or contradictory claim.
    # A staged candidate can rule out a match but can never be selected.
    if any(not ref or _matches_reference(sm, ref, tid) for ref, tid in staged):
        return None

    found = []
    for code in matches:
        if code in TEMPLATES:
            template = quick_start(code)["environment"]["submodels"][0]
            reference = template["semanticId"]
            template_id = template.get("administration", {}).get("templateId")
        else:
            guide = published.summaries()[code]
            reference, template_id = guide["reference"], guide["templateId"]
        if _matches_reference(
            sm, reference, template_id, shared_release=len(matches) > 1
        ):
            found.append(code)
    return found[0] if len(found) == 1 else None


def source_for(code: str) -> dict:
    return quick_start(code) if code in TEMPLATES else published.summaries()[code]


def definitions_for(code: str) -> list:
    if code in TEMPLATES:
        return quick_start(code)["environment"]["conceptDescriptions"]
    return published.guide(code)["conceptDescriptions"]


def matches_source(sm: dict, code: str) -> bool:
    """Confirm the full reference after selecting a candidate by semantic key."""
    source = source_for(code)
    if "environment" in source:
        template = source["environment"]["submodels"][0]
        return _matches_reference(
            sm,
            template["semanticId"],
            template.get("administration", {}).get("templateId"),
        )
    return _matches_reference(sm, source["reference"], source["templateId"])
