# SPDX-License-Identifier: MPL-2.0
"""Reviewed links between concepts of different dictionaries.

A mapping is a decision people made, never something derived from names. It is
one proposal and the decisions about it, kept as an append-only chain of events
per organisation. Whoever proposes cannot approve, and two others have to.
A mapping changes no product: it only says whose facts may be used in a check.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.services.exchange.store import Conflict, Store, canonical, parse, scope, sha
from app.services.semantic.release_meta import safe_id, safe_provider

RELATIONS = ("exact", "broader", "narrower")
APPROVERS = 2
_TEXT = 2000
_ID = 2048
# Undecided proposals per organisation. Each check reads all of them.
MAX_OPEN = 1000

_SCHEMA = (
    """CREATE TABLE mapping_events (
        org TEXT NOT NULL, seq INTEGER NOT NULL, mapping TEXT NOT NULL,
        event TEXT NOT NULL, by TEXT NOT NULL, at INTEGER NOT NULL,
        details TEXT NOT NULL, hash TEXT NOT NULL,
        PRIMARY KEY (org, seq), UNIQUE (org, hash))""",
    """CREATE TRIGGER mapping_events_no_update BEFORE UPDATE ON mapping_events
        BEGIN SELECT RAISE(ABORT, 'append-only'); END""",
    """CREATE TRIGGER mapping_events_no_delete BEFORE DELETE ON mapping_events
        BEGIN SELECT RAISE(ABORT, 'append-only'); END""",
)


class MappingStore(Store):
    NAME = "mappings"
    SCHEMA = _SCHEMA
    VERSION = 1


def _text(value: Any, limit: int, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Conflict(f"invalid {what}")
    return value


def _identifier(value: Any) -> str:
    if not _text(value, _ID, "identifier").isprintable():
        raise Conflict("invalid identifier")
    return value


def _pin(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) != {"provider", "releaseId"}:
        raise Conflict("invalid release")
    try:
        return {
            "provider": safe_provider(value["provider"]),
            "releaseId": safe_id(value["releaseId"]),
        }
    except (TypeError, ValueError):
        raise Conflict("invalid release") from None


def proposal(value: Any) -> dict[str, Any]:
    """Check a proposal. Identifiers are kept exactly as they were given."""
    keys = {"from", "to", "relation", "fromRelease", "toRelease", "justification"}
    if not isinstance(value, dict) or set(value) != keys:
        raise Conflict("invalid proposal")
    if value["relation"] not in RELATIONS:
        raise Conflict("invalid relation")
    source = _identifier(value["from"])
    target = _identifier(value["to"])
    if source == target:
        raise Conflict("same identifier")
    given = value["fromRelease"]
    return {
        "from": source,
        "to": target,
        "relation": value["relation"],
        "fromRelease": None if given is None else _pin(given),
        "toRelease": _pin(value["toRelease"]),
        "justification": _text(value["justification"], _TEXT, "justification"),
    }


def _hash(prev: str, event: dict[str, Any]) -> str:
    return sha(canonical([prev, event]).encode("utf-8"))


def _same(item: dict[str, Any]) -> str:
    keys = ("from", "to", "relation", "fromRelease", "toRelease")
    return canonical([item[k] for k in keys])


def _apply(
    known: dict[str, dict], live: set[str], event: dict[str, Any], digest: str
) -> None:
    """Carry out one event on the state so far, or refuse it.

    `live` has the content of every mapping that is proposed or approved.
    """
    kind, by, details = event["event"], event["by"], event["details"]
    if kind == "proposed":
        body = proposal(details)
        if event["mapping"] != "":
            raise Conflict("invalid proposal")
        if _same(body) in live:
            raise Conflict("already proposed")
        live.add(_same(body))
        known[digest] = {
            "mappingId": digest,
            **body,
            "state": "proposed",
            "proposedBy": by,
            "proposedAt": event["at"],
            "approvals": [],
        }
        return
    item = known.get(event["mapping"])
    if item is None:
        raise Conflict("not found")
    if set(details) != {"reason"}:
        raise Conflict("invalid decision")
    _text(details["reason"], _TEXT, "reason")
    if kind == "approved":
        if item["state"] != "proposed":
            raise Conflict("not open")
        if by == item["proposedBy"]:
            raise Conflict("own proposal")
        if any(a["by"] == by for a in item["approvals"]):
            raise Conflict("already approved")
        item["approvals"].append({"by": by, "at": event["at"], **details})
        if len(item["approvals"]) == APPROVERS:
            item["state"] = "approved"
    elif kind == "rejected" and item["state"] == "proposed":
        item["state"] = "rejected"
    elif kind == "revoked" and item["state"] == "approved":
        item["state"] = "revoked"
    elif kind in ("rejected", "revoked"):
        raise Conflict("not open")
    else:
        raise Conflict("invalid event")
    if kind != "approved":
        live.discard(_same(item))
        item["closed"] = {"by": by, "at": event["at"], **details}


def _replay(
    conn: sqlite3.Connection, org: str
) -> tuple[dict[str, dict], set[str], list, str]:
    """State of every mapping, from its events. A broken chain is an error."""
    # ponytail: every call reads the whole history of one organisation; keep a
    # checked snapshot when thousands of decisions make that slow.
    known: dict[str, dict] = {}
    live: set[str] = set()
    events: list[dict[str, Any]] = []
    prev = ""
    rows = conn.execute(
        "SELECT * FROM mapping_events WHERE org = ? ORDER BY seq", (org,)
    )
    for row in rows:
        try:
            event = {
                "org": row["org"],
                "seq": row["seq"],
                "mapping": row["mapping"],
                "event": row["event"],
                "by": row["by"],
                "at": row["at"],
                "details": parse(row["details"]),
            }
            if row["hash"] != _hash(prev, event):
                raise Conflict("broken chain")
            _apply(known, live, event, row["hash"])
        except Conflict as exc:
            raise sqlite3.DatabaseError("mapping history is damaged") from exc
        prev = row["hash"]
        events.append({**event, "mapping": event["mapping"] or prev, "hash": prev})
    return known, live, events, prev


def _record(
    store: MappingStore, org: str, mapping: str, kind: str, by: str, at: int, details
) -> dict[str, Any]:
    scope(org)
    if _text(by, 256, "person") != by.strip():
        raise Conflict("invalid person")  # "ann " must not count beside "ann"
    if type(at) is not int or at < 0:
        raise Conflict("invalid time")
    with store.tx() as conn:
        known, live, events, prev = _replay(conn, org)
        event = {
            "org": org,
            "seq": len(events) + 1,
            "mapping": mapping,
            "event": kind,
            "by": by,
            "at": at,
            "details": details,
        }
        digest = _hash(prev, event)
        _apply(known, live, event, digest)
        if kind == "proposed":
            waiting = sum(m["state"] == "proposed" for m in known.values())
            if waiting > MAX_OPEN:
                raise Conflict("too many open proposals")
        conn.execute(
            "INSERT INTO mapping_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                org,
                event["seq"],
                mapping,
                kind,
                by,
                at,
                canonical(details),
                digest,
            ),
        )
        return known[mapping or digest]


def propose(store: MappingStore, org: str, body: Any, *, by: str, at: int) -> dict:
    return _record(store, org, "", "proposed", by, at, proposal(body))


def decide(
    store: MappingStore,
    org: str,
    mapping: str,
    decision: str,
    reason: str,
    *,
    by: str,
    at: int,
) -> dict:
    if decision not in ("approved", "rejected", "revoked"):
        raise Conflict("invalid decision")
    if not isinstance(mapping, str) or not mapping:
        raise Conflict("not found")
    return _record(store, org, mapping, decision, by, at, {"reason": reason})


def listing(store: MappingStore, org: str) -> list[dict]:
    return state(store, org)[0]


def state(store: MappingStore, org: str) -> tuple[list[dict], str]:
    """All mappings, and the hash of the newest event to compare with a copy."""
    with store.tx(write=False) as conn:
        known, _, _, head = _replay(conn, scope(org))
    return list(known.values()), head


def history(store: MappingStore, org: str, mapping: str) -> list[dict]:
    with store.tx(write=False) as conn:
        events = _replay(conn, scope(org))[2]
    found = [e for e in events if e["mapping"] == mapping]
    if not found:
        raise Conflict("not found")
    return found
