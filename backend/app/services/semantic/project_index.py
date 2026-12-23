# SPDX-License-Identifier: MPL-2.0
"""Request-scoped semantic index over a project's embedded ConceptDescriptions."""

from __future__ import annotations

import copy
import hashlib
import json

from app.schemas.semantic import SemanticEntry, SemanticKind
from app.services.semantic.apply import preview_application
from app.services.semantic.offline_provider import OfflineSemanticProvider
from app.services.semantic.project_data import extract

_EXTRA = (
    "unitId",
    "allowedValues",
    "isCaseOf",
    "sourceKind",
    "dictionary",
    "conceptDigest",
    "warnings",
)


class ProjectIndex(OfflineSemanticProvider):
    """Pure, per-request index; no file access and no global state."""

    def __init__(self, environment: dict) -> None:
        self.id = "project"
        self.label = "Project concept descriptions"
        self._data_path = None
        self._enabled = True
        self._status_reason = None
        self._entries = extract(environment)

    def _to_entry(
        self, entry: dict, lang: str, score: float | None = None
    ) -> SemanticEntry:
        base = super()._to_entry(entry, lang, score)
        return base.model_copy(update={k: copy.deepcopy(entry.get(k)) for k in _EXTRA})

    async def resolve(self, identifier: str, lang: str) -> SemanticEntry | None:
        # Exact match only; no stripping or normalization.
        if not isinstance(identifier, str) or not identifier:
            return None
        for entry in self._entries:
            if entry.get("canonicalId") == identifier:
                return self._to_entry(entry, lang)
        return None

    def summary(self) -> dict:
        by_dict: dict[str, int] = {}
        for e in self._entries:
            by_dict[e["dictionary"]] = by_dict.get(e["dictionary"], 0) + 1
        pairs = sorted((e["canonicalId"], e["conceptDigest"]) for e in self._entries)
        blob = json.dumps(pairs, separators=(",", ":"), ensure_ascii=False)
        return {
            "concepts": len(self._entries),
            "byDictionary": dict(sorted(by_dict.items())),
            "digest": hashlib.sha256(blob.encode("utf-8")).hexdigest(),
        }

    async def lookup(
        self,
        *,
        query: str | None = None,
        identifier: str | None = None,
        lang: str = "en",
        limit: int = 30,
        offset: int = 0,
        kind: SemanticKind | None = None,
        element_type: str | None = None,
        value_type: str | None = None,
    ) -> dict:
        out: dict = {"summary": self.summary()}
        if query is not None:
            results, total = await self.search(
                query, kind, lang, max(0, limit), max(0, offset)
            )
            out["results"] = [r.model_dump() for r in results]
            out["total"] = total
        if identifier is not None:
            # Exact canonicalId match only; no guessed equivalence.
            entry = await self.resolve(identifier, lang)
            out["entry"] = entry.model_dump() if entry else None
            if entry is None:
                out["preview"] = None
            else:
                sid, et, vt, warnings, notes = preview_application(
                    entry, element_type, value_type, prefer_iri=False
                )
                if entry.datatypeHint is None:
                    vt = value_type  # no automatic inference without a dataType
                merged: list[str] = []
                for w in [*(warnings or []), *(entry.warnings or [])]:
                    if w not in merged:
                        merged.append(w)
                out["preview"] = {
                    "semanticId": sid,
                    "elementType": et,
                    "valueType": vt,
                    "warnings": merged,
                    "notes": list(notes or []),
                    "provenance": {
                        "provider": "project",
                        "sourceKind": "embedded",
                        "conceptId": entry.canonicalId,
                        "conceptDigest": entry.conceptDigest,
                        "verified": False,
                    },
                }
        return out
