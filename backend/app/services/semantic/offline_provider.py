# SPDX-License-Identifier: MPL-2.0
"""Offline semantic provider backed by a JSON or CSV dictionary."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from app.schemas.semantic import SemanticEntry, SemanticKind
from app.services.semantic.dictionary_file import load_entries


class OfflineSemanticProvider:
    """Search and resolve entries from a local JSON index."""

    def __init__(
        self,
        provider_id: str,
        label: str,
        data_path: Path,
        enabled: bool = True,
    ) -> None:
        self.id = provider_id
        self.label = label
        self._data_path = data_path
        self._enabled = enabled
        self._status_reason: str | None = None
        self._entries: list[dict] = []
        self._load_data()

    def status(self) -> tuple[str, str | None]:
        if not self._enabled:
            return ("disabled", self._status_reason or "disabled by configuration")
        if not self._entries:
            return ("error", self._status_reason or "index is empty")
        return ("ready", None)

    async def search(
        self,
        q: str,
        kind: SemanticKind | None,
        lang: str,
        limit: int,
        offset: int,
    ) -> tuple[list[SemanticEntry], int]:
        if not self._enabled:
            return ([], 0)
        terms = [_fold(t) for t in q.split() if t.strip()]
        if not terms:
            return ([], 0)
        matches = []
        for entry in self._entries:
            if kind and entry.get("kind") != kind:
                continue
            fields = [(1.0, v) for v in (entry.get("preferredName") or {}).values()]
            fields += [
                (1.0, entry.get("canonicalId")),
                (1.0, entry.get("canonicalIri")),
            ]
            fields += [(0.8, s) for s in entry.get("synonyms") or []]
            fields += [(0.6, v) for v in (entry.get("definition") or {}).values()]
            folded = [
                (w, f, _WORD.findall(f))
                for w, f in ((w, _fold(v)) for w, v in fields if isinstance(v, str))
            ]
            score = 1.0
            for t in terms:
                best = max(
                    (
                        w
                        for w, f, words in folded
                        if f.startswith(t) or any(x.startswith(t) for x in words)
                    ),
                    default=0.0,
                )
                score = min(score, best)
                if not score:
                    break
            if score:
                matches.append((score, entry))
        matches.sort(key=lambda m: (-m[0], str(m[1].get("canonicalId") or "")))
        sliced = matches[offset : offset + limit]
        return ([self._to_entry(e, lang, s) for s, e in sliced], len(matches))

    async def resolve(self, identifier: str, lang: str) -> SemanticEntry | None:
        if not self._enabled:
            return None

        lookup = identifier.strip()
        if not lookup:
            return None

        for entry in self._entries:
            if entry.get("canonicalId") == lookup:
                return self._to_entry(entry, lang)
            if entry.get("canonicalIri") == lookup:
                return self._to_entry(entry, lang)

        return None

    def _load_data(self) -> None:
        if not self._enabled:
            self._status_reason = "disabled by configuration"
            return

        if not self._data_path.is_file():
            self._entries = []
            self._status_reason = "index file not found"
            return

        try:
            self._entries = list(load_entries(self._data_path) or [])
        except Exception as exc:
            self._entries = []
            self._status_reason = f"invalid index file ({type(exc).__name__})"

    def _to_entry(
        self, entry: dict, lang: str, score: float | None = None
    ) -> SemanticEntry:
        preferred_name = _pick_lang(entry.get("preferredName"), lang)
        definition = _pick_lang(entry.get("definition"), lang)
        return SemanticEntry(
            provider=self.id,
            kind=entry.get("kind"),
            canonicalId=entry.get("canonicalId"),
            canonicalIri=entry.get("canonicalIri"),
            preferredName=preferred_name,
            definition=definition,
            datatypeHint=entry.get("datatypeHint"),
            unitHint=entry.get("unitHint"),
            labels=entry.get("preferredName"),
            definitions=entry.get("definition"),
            synonyms=entry.get("synonyms"),
            score=score,
        )


def _pick_lang(value: dict | None, lang: str) -> str | None:
    if not value:
        return None
    if lang in value:
        return value[lang]
    if "en" in value:
        return value["en"]
    return next(iter(value.values()), None)


_WORD = re.compile(r"\w+", re.UNICODE)


def _fold(text: str) -> str:
    d = unicodedata.normalize("NFKD", text.strip())
    return "".join(c for c in d if not unicodedata.combining(c)).casefold()
