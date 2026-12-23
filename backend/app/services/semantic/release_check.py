# SPDX-License-Identifier: MPL-2.0
"""Check a project against pinned releases, and against mappings approved for them."""

from __future__ import annotations

import contextlib
import functools
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from app.services.exchange.store import Conflict
from app.services.semantic.project_data import extract
from app.services.semantic.release_facts import Pinned, resolver
from app.services.semantic.releases import ReleaseStore, safe_id
from app.services.semantic.validate import ConceptFacts, _top, validate

PROVIDERS = ("eclass", "iec_cdd")


@contextlib.contextmanager
def pinned(
    store: ReleaseStore, org: str, wanted: dict[str, str] | None = None
) -> Iterator[tuple[list[Pinned], list[str]]]:
    """The active or chosen releases, and the providers whose release is unusable."""
    releases: list[Pinned] = []
    unusable: list[str] = []
    try:
        for provider in PROVIDERS:
            chosen = (wanted or {}).get(provider)
            if chosen is not None:
                # What was asked for by name must be there: no quiet replacement.
                releases.append(Pinned(*store.load(org, provider, safe_id(chosen))))
                continue
            try:
                active = store.active(org, provider)
                if active is not None:
                    releases.append(Pinned(*active))
            except Exception:
                unusable.append(provider)
        yield releases, unusable
    finally:
        for release in releases:
            release.close()


def _pin(release: Pinned) -> dict[str, str]:
    return {k: release.pin[k] for k in ("provider", "releaseId")}


def confirm(releases: list[Pinned], body: dict[str, Any]) -> None:
    """Both ends of a mapping must exist, exactly, in the releases it names."""
    for end, pin in (("from", body["fromRelease"]), ("to", body["toRelease"])):
        if pin is None:
            continue
        release = next((r for r in releases if _pin(r) == pin), None)
        if release is None:
            raise Conflict("release not active")
        if release.facts(body[end]) is None:
            raise Conflict("concept not in release")


def check(
    environment: dict,
    releases: list[Pinned],
    mappings: list[dict[str, Any]],
    unusable: list[str] | None = None,
) -> dict[str, Any]:
    """The validation report, with what each mapping did or why it did nothing."""
    direct = functools.cache(resolver(releases))
    pins = [_pin(r) for r in releases]
    open_or_approved: dict[str, list[dict[str, Any]]] = {}
    for m in mappings:
        if m["state"] in ("proposed", "approved"):
            open_or_approved.setdefault(m["from"], []).append(m)
    fitted: set[str] = set()
    unused: dict[str, str] = {}
    # Links the project itself states. They are a reason to propose a mapping,
    # never a mapping: isCaseOf does not say that two concepts are equal.
    links: dict[str, list[str]] = {}

    def resolve(identifier: str) -> ConceptFacts | None:
        facts = direct(identifier)
        if facts is not None:
            for m in open_or_approved.get(identifier, ()):
                unused[m["mappingId"]] = "answered directly"
            return facts
        fitting = []
        for m in open_or_approved.get(identifier, ()):
            named = [p for p in (m["fromRelease"], m["toRelease"]) if p is not None]
            if m["state"] != "approved":
                unused[m["mappingId"]] = "unreviewed"
            elif m["relation"] != "exact":
                unused[m["mappingId"]] = "not exact"
            elif any(p not in pins for p in named):
                unused[m["mappingId"]] = "other release"
            else:
                fitting.append(m)
        if len({m["to"] for m in fitting}) > 1:
            unused.update({m["mappingId"]: "contradicting" for m in fitting})
            return None
        for m in fitting:
            target = direct(m["to"])
            if target is None:
                unused[m["mappingId"]] = "concept missing"
                continue
            fitted.add(m["mappingId"])
            return replace(target, mapping=m["mappingId"])
        return None

    report = validate(
        environment,
        resolve,
        tuple(r.pin for r in releases),
        exists=lambda identifier: direct(identifier) is not None,
    )
    used = set(report.pop("mapped"))
    unused.update(dict.fromkeys(fitted - used, "not cited"))
    asked = {
        entry["semanticId"]["keys"][0]["value"]
        for entry in report["unknowns"]
        if entry["code"] == "UNK-NOT-IN-RELEASE"
    }
    concepts = _top(environment.get("conceptDescriptions"), "conceptDescriptions")
    for cd in concepts:
        if not isinstance(cd, dict) or cd.get("id") not in asked:
            continue
        for case in extract({"conceptDescriptions": [cd]})[0]["isCaseOf"]:
            if len(case["keys"]) == 1 and direct(case["keys"][0]["value"]) is not None:
                links.setdefault(cd["id"], []).append(case["keys"][0]["value"])
    for release in releases:
        release.meta.require_current()
    return {
        **report,
        "unavailable": sorted(unusable or []),
        "mappings": {
            "used": sorted(used),
            "unused": [
                {"mappingId": k, "reason": v} for k, v in sorted(unused.items())
            ],
            "stated": [
                {"from": k, "to": sorted(set(v))} for k, v in sorted(links.items())
            ],
        },
    }
