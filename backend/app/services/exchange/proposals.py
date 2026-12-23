# SPDX-License-Identifier: MPL-2.0
"""Proposals to publish a product, and the decision of a second person.

An author proposes a revision: the exact bytes of the buyer's request and of the
product. Someone else approves it. The approval is stored here before it is carried
out, so a crash in between loses nothing: `carry_out` can be repeated.
"""

from __future__ import annotations

from typing import Any

from . import inspection, operations
from .material import Blobs
from .operations import clock
from .store import (
    Conflict,
    Store,
    Unavailable,
    canonical,
    check_digest,
    parse,
    scope,
    sha,
)

_TEXT = 2000
_TERMS = {"provider", "recipient", "policy"}
# How many may wait for a decision at once, so that the list stays readable.
WAITING = 100
# Refusals that no repetition can change. Any other one, such as a step that is still
# running, a restart or a full disk, leaves the approval as it is.
_FINAL = {
    "approval is out of date",
    "approval was used before",
    "approval is for another product",
    "product is known, name the revision it replaces",
    "revision withdrawn",
    "revision differs",
    # The stored files are gone, which a new proposal repairs, or damaged, which only
    # the operator can repair.
    "material_missing",
    "material_mismatch",
    "access has ended",
    "the end of access is fixed",
}

_SCHEMA = (
    """CREATE TABLE proposal_events (
        org TEXT NOT NULL, seq INTEGER NOT NULL, proposal TEXT NOT NULL,
        event TEXT NOT NULL, by TEXT NOT NULL, at INTEGER NOT NULL,
        details TEXT NOT NULL,
        PRIMARY KEY (org, seq))""",
    """CREATE TRIGGER proposal_events_no_update BEFORE UPDATE ON proposal_events
        BEGIN SELECT RAISE(ABORT, 'append-only'); END""",
    """CREATE TRIGGER proposal_events_no_delete BEFORE DELETE ON proposal_events
        BEGIN SELECT RAISE(ABORT, 'append-only'); END""",
)


class ProposalStore(Store):
    NAME = "proposals"
    SCHEMA = _SCHEMA
    VERSION = 1


def _person(by: Any) -> str:
    if not isinstance(by, str) or not by.strip() or by != by.strip() or len(by) > 256:
        raise Conflict("invalid person")
    return by


def _reason(text: Any) -> str:
    if not isinstance(text, str) or not text.strip() or len(text) > _TEXT:
        raise Conflict("invalid reason")
    return text


def _agreed(terms: Any, at: int) -> dict:
    """Terms of a known form whose end, if they have one, is still ahead."""
    named = set(terms) - {"until"} if isinstance(terms, dict) else None
    if named != _TERMS or not all(isinstance(t, str) and t for t in terms.values()):
        raise Conflict("invalid terms")
    if ("until" in terms) != (terms["policy"] == inspection.UNTIL):
        raise Conflict("invalid terms")
    if "until" in terms:
        try:
            end = inspection.instant(terms["until"])
        except inspection.Refused:
            raise Conflict("invalid terms") from None
        if end <= at:
            raise Conflict("access has ended")
    return terms


def _replay(c, org: str) -> dict[str, dict]:
    """Every proposal with its state, oldest first."""
    known: dict[str, dict] = {}
    rows = c.execute(
        "SELECT * FROM proposal_events WHERE org=? ORDER BY seq", (scope(org),)
    )
    for row in rows:
        pid, event, details = row["proposal"], row["event"], parse(row["details"])
        entry = {"event": event, "by": row["by"], "at": row["at"], "details": details}
        if event == "proposed":
            known[pid] = {
                "id": pid,
                "state": "proposed",
                "by": row["by"],
                "at": row["at"],
                **details,
                "events": [entry],
            }
            continue
        known[pid]["events"].append(entry)
        if event == "approved":
            known[pid]["approval"] = details["approval"]
        # A decision that was carried out stays so, whatever a repetition gave.
        if event != "refused" or known[pid]["state"] == "approved":
            known[pid]["state"] = event
    return known


def _record(c, org: str, pid: str, event: str, by: str, at: int, details: dict) -> None:
    c.execute(
        "INSERT INTO proposal_events VALUES (?,"
        "(SELECT count(*)+1 FROM proposal_events WHERE org=?),?,?,?,?,?)",
        (org, org, pid, event, by, at, canonical(details)),
    )


def head(store: Store, org: str, shell: str) -> dict | None:
    """The newest decision to publish the product with this shell."""
    with store.tx(False) as c:
        row = c.execute(
            "SELECT revision FROM operations WHERE org=? AND kind='store'"
            " AND json_extract(intent, '$.approval.shell')=? LIMIT 1",
            (scope(org), shell),
        ).fetchone()
        if row is None:
            return None
        return operations.latest(c, org, operations.family(c, org, row[0]))


def _replaced(store: Store, org: str, shell: str, revision: str) -> str | None:
    """The revision that publishing this one replaces."""
    top = head(store, org, shell)
    if top is None:
        return None
    if top["revision"] == revision:  # publishing the newest one again
        return top["intent"]["approval"]["replaces"]
    return top["revision"]


def propose(
    proposals: ProposalStore,
    store: Store,
    blobs: Blobs,
    org: str,
    order: bytes,
    product: bytes,
    pins: dict,
    shell: str,
    terms: dict,
    *,
    by: str,
    at: int,
) -> dict:
    """Ask for this revision to be published. `pins` come from our own inspection."""
    org, by, at = scope(org), _person(by), clock(at)
    if not isinstance(shell, str) or not shell.strip():
        raise Conflict("invalid shell")
    terms = _agreed(terms, at)
    pins = operations._check_pins(pins, order, product)
    revision = pins["revision"]
    with store.tx(False) as held:
        operations.keep_end(held, org, revision, terms.get("until"))
    details = {
        "revision": revision,
        "shell": shell,
        "replaces": _replaced(store, org, shell, revision),
        "terms": terms,
        "pins": pins,
    }
    blobs.put(org, order), blobs.put(org, product)
    with proposals.tx() as c:
        waiting = [k for k in _replay(c, org).values() if k["state"] == "proposed"]
        if any(k["revision"] == revision for k in waiting):
            raise Conflict("already proposed")
        if len(waiting) >= WAITING:
            raise Conflict("too many proposals")
        count = "SELECT count(*) FROM proposal_events WHERE org=?"
        nth = c.execute(count, (org,)).fetchone()[0]
        pid = sha(canonical([org, by, at, details, nth]).encode("utf-8"))
        _record(c, org, pid, "proposed", by, at, details)
        return _replay(c, org)[pid]


def listing(proposals: ProposalStore, org: str) -> list[dict]:
    with proposals.tx(False) as c:
        return list(_replay(c, org).values())


def get(proposals: ProposalStore, org: str, pid: str) -> dict:
    with proposals.tx(False) as c:
        found = _replay(c, org).get(check_digest(pid))
    if found is None:
        raise Conflict("not found")
    return found


def decide(
    proposals: ProposalStore,
    store: Store,
    org: str,
    pid: str,
    decision: str,
    reason: str,
    terms: dict,
    *,
    by: str,
    at: int,
) -> dict:
    """Approve or reject. An approval is only stored here; `carry_out` does the rest."""
    org, by, at, reason = scope(org), _person(by), clock(at), _reason(reason)
    if decision not in ("approved", "rejected"):
        raise Conflict("invalid decision")
    asked = get(proposals, org, pid)
    now = _replaced(store, org, asked["shell"], asked["revision"])
    with proposals.tx() as c:
        asked = _replay(c, org)[pid]
        if asked["state"] != "proposed":
            raise Conflict("already decided")
        details: dict[str, Any] = {"reason": reason}
        if decision == "approved":
            if by == asked["by"]:
                raise Conflict("own proposal")
            # What the approver saw must still be true. `submit` checks it once more.
            if now != asked["replaces"]:
                raise Conflict("out of date")
            if terms != asked["terms"]:
                raise Conflict("terms changed")
            _agreed(terms, at)
            details["approval"] = {
                "by": by,
                "at": at,
                "revision": asked["revision"],
                "replaces": asked["replaces"],
                "shell": asked["shell"],
                "terms": asked["terms"],
                "proposal": pid,
                "proposedBy": asked["by"],
            }
        _record(c, org, pid, decision, by, at, details)
        return _replay(c, org)[pid]


def _done(store: Store, org: str, epoch: str, approval: dict) -> str | None:
    """The operation this very approval has already become in this connector lifetime."""
    text = canonical({"approval": approval})
    with store.tx(False) as c:
        row = c.execute(
            "SELECT id FROM operations WHERE org=? AND revision=? AND kind='store'"
            " AND epoch=? AND intent=? ORDER BY attempt DESC LIMIT 1",
            (org, approval["revision"], epoch, text),
        ).fetchone()
    return None if row is None else row[0]


def carry_out(
    proposals: ProposalStore,
    store: Store,
    blobs: Blobs,
    org: str,
    pid: str,
    *,
    by: str,
    at: int,
) -> dict:
    """Hand the stored approval to the exchange. Safe to repeat, also after a restart."""
    org, by, at = scope(org), _person(by), clock(at)
    asked = get(proposals, org, pid)
    if asked["state"] not in ("approved", "carried out"):
        raise Conflict("not approved")
    with store.tx(False) as c:
        epoch = operations.current_epoch(c, org)
    if epoch is None:
        # Which connectors run is known to the operator only.
        raise Conflict("no connector registered")
    approval, pins = asked["approval"], asked["pins"]
    details: dict[str, Any]
    try:
        oid = _done(store, org, epoch, approval)
        if oid is None:
            _agreed(approval["terms"], at)
            oid = operations.submit(
                store,
                blobs,
                org,
                blobs.get(org, pins["orderSha256"]),
                blobs.get(org, pins["productSha256"]),
                pins,
                approval,
                epoch,
                at,
            )
        event, details = "carried out", {"operation": oid, "epoch": epoch}
    except Unavailable:
        raise
    except Conflict as exc:
        if str(exc) not in _FINAL:
            raise
        event, details = "refused", {"reason": str(exc)}
    with proposals.tx() as c:
        last = _replay(c, org)[pid]["events"][-1]
        if (last["event"], last["details"]) != (event, details):
            _record(c, org, pid, event, by, at, details)
        found = _replay(c, org)[pid]
    if event == "refused":
        raise Conflict(details["reason"])
    return found


def withdraw(
    store: Store, org: str, revision: str, *, by: str, at: int, reason: str
) -> str:
    """Stop offering this revision for good. Delivered copies stay with the buyer."""
    org, why = (
        scope(org),
        {"by": _person(by), "at": clock(at), "reason": _reason(reason)},
    )
    with store.tx() as c:
        if operations.withdrawing(c, org, check_digest(revision)):
            raise Conflict("already withdrawn")
        epoch = operations.current_epoch(c, org)
        if epoch is None:
            raise Conflict("unknown operation")
        return operations.enqueue(c, org, revision, "withdraw", why, epoch, at)
