# SPDX-License-Identifier: MPL-2.0
"""Private, offline, read-only lookup scoped to one validated release."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.semantic import SemanticEntry, SemanticKind
from app.services.semantic.apply import preview_application
from app.services.semantic.releases import (
    ReleaseStore,
    safe_id,
    safe_org,
    safe_provider,
)
from app.services.semantic.sqlite_provider import SQLiteSemanticProvider


class PrivateLookupError(Exception):
    """Generic failure; message never echoes input, paths or parser details."""


class ReleaseUnavailable(PrivateLookupError):
    """The release cannot answer. That says nothing about the identifier."""


class PrivateLookup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    op: Literal["search", "resolve", "preview", "suggest"]
    provider: Literal["eclass", "iec_cdd"]
    releaseId: str | None = Field(None, max_length=128)
    query: str | None = Field(None, min_length=1, max_length=256)
    identifier: str | None = Field(None, min_length=1, max_length=2048)
    kind: SemanticKind | None = None
    lang: str = Field("en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0, le=10_000)
    elementType: str | None = Field(None, max_length=64)
    valueType: str | None = Field(None, max_length=64)

    @model_validator(mode="after")
    def _check(self) -> "PrivateLookup":
        if self.op == "search" and not self.query:
            raise ValueError("query required")
        if self.op != "search" and not self.identifier:
            raise ValueError("identifier required")
        if self.identifier is not None and self.identifier != self.identifier.strip():
            raise ValueError("identifier must be exact")
        if "\0" in (self.query or "") + (self.identifier or ""):
            raise ValueError("no text")  # SQLite would refuse it as a fault
        if self.releaseId is not None:
            safe_id(self.releaseId)
        return self


class _ImmutableProvider(SQLiteSemanticProvider):
    def _connect(self) -> contextlib.closing[sqlite3.Connection]:
        uri = f"{self._db_path.resolve().as_uri()}?mode=ro&immutable=1"
        return contextlib.closing(sqlite3.connect(uri, uri=True))


def _connect(db) -> sqlite3.Connection:
    return sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro&immutable=1", uri=True)


def _clean_details(raw: Any) -> dict[str, Any] | None:
    try:
        d = json.loads(raw) if isinstance(raw, str) else None
    except (ValueError, RecursionError):
        return None
    if not isinstance(d, dict) or set(d) - {
        "unitId",
        "allowedValues",
        "deprecated",
        "replacementId",
        "propertyIds",
    }:
        return None
    for key in ("unitId", "replacementId"):
        if key in d and not (isinstance(d[key], str) and len(d[key]) <= 2048):
            return None
    if "deprecated" in d and not isinstance(d["deprecated"], bool):
        return None
    if "propertyIds" in d:
        p = d["propertyIds"]
        if (
            not isinstance(p, list)
            or len(set(map(str, p))) != len(p)
            or not all(isinstance(x, str) and len(x) <= 2048 for x in p)
        ):
            return None
    if "allowedValues" in d:
        av = d["allowedValues"]
        if not isinstance(av, list):
            return None
        for a in av:
            if (
                not isinstance(a, dict)
                or set(a) - {"value", "id", "label"}
                or not isinstance(a.get("value"), str)
                or ("label" in a and not isinstance(a["label"], str))
                or ("id" in a and not isinstance(a["id"], str))
            ):
                return None
    return d


def _class_properties(
    db, class_id: str, lang: str, provider: str, limit: int, offset: int
):
    from app.services.semantic.sqlite_provider import _row_to_entry

    conn = _connect(db)
    try:
        conn.row_factory = sqlite3.Row
        cls = conn.execute(
            "SELECT d.details_json FROM semantic_details d "
            "JOIN semantic_entries e ON e.canonical_id = d.canonical_id "
            "WHERE d.canonical_id = ? AND e.kind = 'class'",
            (class_id,),
        ).fetchall()
        if len(cls) != 1:
            raise PrivateLookupError("not found")
        cd = _clean_details(cls[0]["details_json"])
        if cd is None or cd.get("deprecated") is True or "propertyIds" not in cd:
            raise PrivateLookupError("not found")
        rows = conn.execute(
            "SELECT j.key AS pos, j.value AS pid, e.canonical_id, e.canonical_iri, "
            "e.kind, e.preferred_name_json, e.definition_json, e.datatype_hint, "
            "e.unit_hint, e.synonyms_json, pd.details_json AS pdj "
            "FROM semantic_details d, json_each(d.details_json, '$.propertyIds') j "
            "LEFT JOIN semantic_entries e ON e.canonical_id = j.value "
            "LEFT JOIN semantic_details pd ON pd.canonical_id = j.value "
            "WHERE d.canonical_id = ? ORDER BY j.key",
            (class_id,),
        ).fetchall()
    finally:
        conn.close()

    if len(rows) != len(cd["propertyIds"]):
        raise PrivateLookupError("not found")  # duplicate rows / mismatch
    seen: set[str] = set()
    live: list[sqlite3.Row] = []
    for r in rows:
        pid = r["pid"]
        if (
            not isinstance(pid, str)
            or pid in seen
            or r["canonical_id"] != pid
            or r["kind"] != "property"
        ):
            raise PrivateLookupError("not found")
        seen.add(pid)
        if r["pdj"] is not None:
            pd = _clean_details(r["pdj"])
            if pd is None:
                raise PrivateLookupError("not found")
            if pd.get("deprecated") is True:
                continue
        live.append(r)
    page = live[offset : offset + limit]
    return [_row_to_entry(provider, r, lang) for r in page], len(live)


def _details(db, ids: list[str]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    conn = _connect(db)
    try:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='semantic_details'"
        ).fetchone():
            return {}
        marks = ",".join("?" * len(ids))
        rows = conn.execute(
            f"SELECT canonical_id, details_json FROM semantic_details "
            f"WHERE canonical_id IN ({marks})",
            ids,
        ).fetchall()
    finally:
        conn.close()
    return {cid: d for cid, raw in rows if (d := _clean_details(raw)) is not None}


def _suggest_classes(
    db, prop_id: str, limit: int, offset: int
) -> tuple[list[str], int]:
    conn = _connect(db)
    try:
        rows = conn.execute(
            "SELECT d.canonical_id, d.details_json FROM semantic_details d "
            "JOIN semantic_entries e ON e.canonical_id = d.canonical_id "
            "WHERE e.kind = 'class' AND json_valid(d.details_json) AND EXISTS "
            "(SELECT 1 FROM json_each(d.details_json, '$.propertyIds') j WHERE j.value = ?) "
            "ORDER BY d.canonical_id",
            (prop_id,),
        ).fetchall()
    finally:
        conn.close()
    hits: list[str] = []
    for cid, raw in rows:
        cd = _clean_details(raw)  # malformed -> excluded from list only
        if (
            cd is None
            or cd.get("deprecated") is True
            or prop_id not in cd.get("propertyIds", ())
        ):
            continue
        hits.append(cid)
    return hits[offset : offset + limit], len(hits)


def preview(
    entry: SemanticEntry, element_type: str | None, value_type: str | None
) -> dict[str, Any]:
    """What to know before a field cites this concept."""
    names = ("semanticId", "elementType", "valueType", "warnings", "notes")
    return dict(zip(names, preview_application(entry, element_type, value_type, False)))


def lookup(
    store: ReleaseStore, org: str, query: PrivateLookup, *, history: bool = False
) -> dict[str, Any]:
    """Synchronous; call from a threadpool (no running event loop)."""
    try:
        org, prov = safe_org(org), safe_provider(query.provider)
        try:
            act = store.active(org, prov)
        except Exception:
            raise ReleaseUnavailable("release unavailable") from None
        active_id = act[0].release_id if act else None
        if query.releaseId is None or query.releaseId == active_id:
            if act is None:
                raise ReleaseUnavailable("release unavailable")
            meta, db = act
            status = "active"
        else:
            if not history:
                raise PrivateLookupError("release not permitted")
            try:
                meta, db = store.load(org, prov, safe_id(query.releaseId))
            except FileNotFoundError:
                raise PrivateLookupError("not found") from None
            status = "readonly"
        sp = _ImmutableProvider(prov, prov, db)
        if sp.status()[0] != "ready":
            raise ReleaseUnavailable("release unavailable")

        out: dict[str, Any] = {
            "releaseId": meta.release_id,
            "version": meta.version,
            "provider": prov,
            "sourceSha256": meta.source_sha256,
            "indexSha256": meta.index_sha256,
            "expiresAt": meta.expires_at.isoformat(),
            "status": status,
            "internalUseOnly": True,
            "embeddable": False,
            "results": [],
            "total": 0,
            "preview": None,
            "semantic_details": {},
            "classSuggestions": [],
        }
        conn = _connect(db)
        try:
            kv = dict(
                conn.execute(
                    "SELECT key, value FROM semantic_meta "
                    "WHERE key IN ('adapter', 'loss_json')"
                ).fetchall()
            )
        finally:
            conn.close()
        if kv.get("adapter") in ("eclass_get", "cdd_tstm"):
            loss = json.loads(kv.get("loss_json") or "null")
            if not isinstance(loss, dict) or not all(
                isinstance(k, str) and type(v) is int and v >= 0
                for k, v in loss.items()
            ):
                raise ReleaseUnavailable("release unavailable")
            out["sourceFormat"] = kv["adapter"]
            out["projectionLoss"] = loss
        if query.op == "search":
            entries, total = asyncio.run(
                sp.search(
                    query.query, query.kind, query.lang, query.limit, query.offset
                )
            )
        elif query.op == "suggest":
            e = asyncio.run(sp.resolve(query.identifier, query.lang))
            if e is None or e.canonicalId != query.identifier:
                raise PrivateLookupError("not found")
            k = getattr(e.kind, "value", e.kind)
            if k == "property":
                pd = _details(db, [e.canonicalId]).get(e.canonicalId)
                if pd is not None and pd.get("deprecated") is True:
                    raise PrivateLookupError("not found")
                out["classSuggestions"], total = _suggest_classes(
                    db, query.identifier, query.limit, query.offset
                )
                entries = []
            elif k == "class":
                cd = _details(db, [e.canonicalId]).get(e.canonicalId)
                if cd is None or cd.get("deprecated") or "propertyIds" not in cd:
                    raise PrivateLookupError("not found")
                entries, total = _class_properties(
                    db, query.identifier, query.lang, prov, query.limit, query.offset
                )
                out["classification"] = {
                    "entry": e.model_dump(exclude_none=True),
                    "details": cd,
                }
            else:
                raise PrivateLookupError("not found")
        else:
            e = asyncio.run(sp.resolve(query.identifier, query.lang))
            if e is None or query.identifier not in (e.canonicalId, e.canonicalIri):
                raise PrivateLookupError("not found")
            entries, total = [e], 1
            if query.op == "preview":
                out["preview"] = preview(e, query.elementType, query.valueType)
        out["results"] = [x.model_dump(exclude_none=True) for x in entries]
        out["total"] = total
        out["semantic_details"] = _details(db, [x.canonicalId for x in entries])
        meta.require_current()
        return out
    except PrivateLookupError:
        raise
    except Exception:
        raise ReleaseUnavailable("lookup failed") from None
