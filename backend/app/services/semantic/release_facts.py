# SPDX-License-Identifier: MPL-2.0
"""Concept facts from pinned private releases; exact identifiers only."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.services.semantic.private_service import _clean_details, _connect
from app.services.semantic.release_meta import ReleaseMeta
from app.services.semantic.validate import _TYPE_RULES, ConceptFacts

# The words ECLASS JSON and the IEC exchange format use for the data types that
# IEC 61360 names. A word that is not here is not guessed: the type stays open.
_TYPE_WORDS: dict[str, str] = {
    **{name: name for name in _TYPE_RULES},
    "Boolean": "BOOLEAN",
    "Date": "DATE",
    "Time": "TIME",
    "Timestamp": "TIMESTAMP",
    "String": "STRING",
    "String (translatable)": "STRING_TRANSLATABLE",
    "URL": "IRI",
    **{
        f"{word} ({kind})": f"{word}_{kind}".upper()
        for word in ("Integer", "Real")
        for kind in ("count", "currency", "measure")
    },
    "BOOLEAN_TYPE": "BOOLEAN",
    "STRING_TYPE": "STRING",
    "TRANSLATABLE_STRING_TYPE": "STRING_TRANSLATABLE",
    "INT_MEASURE_TYPE": "INTEGER_MEASURE",
    "INT_CURRENCY_TYPE": "INTEGER_CURRENCY",
    "REAL_MEASURE_TYPE": "REAL_MEASURE",
    "REAL_CURRENCY_TYPE": "REAL_CURRENCY",
}


def _reference(identifier: str) -> dict:
    return {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": identifier}],
    }


class Pinned:
    """One release of one organisation, checked by the store before it gets here."""

    def __init__(self, meta: ReleaseMeta, db: Path) -> None:
        self.meta = meta
        self.pin: dict[str, Any] = {
            "provider": meta.provider,
            "releaseId": meta.release_id,
            "version": meta.version,
            "sourceSha256": meta.source_sha256,
            "indexSha256": meta.index_sha256,
            "expiresAt": meta.expires_at.isoformat(),
        }
        self._conn: sqlite3.Connection = _connect(db)
        self._details = bool(
            self._conn.execute(
                "SELECT 1 FROM sqlite_master"
                " WHERE type = 'table' AND name = 'semantic_details'"
            ).fetchone()
        )

    def close(self) -> None:
        self._conn.close()

    def facts(self, identifier: str) -> ConceptFacts | None:
        row = self._conn.execute(
            "SELECT datatype_hint FROM semantic_entries WHERE canonical_id = ?",
            (identifier,),
        ).fetchone()
        if row is None:
            return None
        release = self.meta.release_id
        details: dict[str, Any] = {}
        if self._details:
            stored = self._conn.execute(
                "SELECT details_json FROM semantic_details WHERE canonical_id = ?",
                (identifier,),
            ).fetchone()
            if stored is not None:
                cleaned = _clean_details(stored[0])
                if cleaned is None:
                    # Not readable is not the same as not deprecated.
                    return ConceptFacts(ambiguous=True, release=release)
                details = cleaned
        unit, allowed = details.get("unitId"), details.get("allowedValues")
        return ConceptFacts(
            data_type=_TYPE_WORDS.get(row[0] or ""),
            unit_id=_reference(unit) if unit else None,
            allowed=tuple(
                (a["value"], _reference(a["id"]) if a.get("id") else None)
                for a in allowed
            )
            if allowed
            else None,
            deprecated=details.get("deprecated") is True,
            replaced="replacementId" in details,
            refuted_by_id=True,
            release=release,
        )


def resolver(releases: list[Pinned]) -> Callable[[str], ConceptFacts | None]:
    def resolve(identifier: str) -> ConceptFacts | None:
        found = [f for r in releases if (f := r.facts(identifier)) is not None]
        if len(found) > 1:
            return ConceptFacts(ambiguous=True, release=found[0].release)
        return found[0] if found else None

    return resolve
