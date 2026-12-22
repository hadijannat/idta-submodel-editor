# SPDX-License-Identifier: MPL-2.0
"""DS1f.2 durable operation records (org scoped, append-only evidence)."""

from __future__ import annotations

import re
import sqlite3
import time
from .store import (
    Conflict,
    Store,
    canonical,
    check_digest,
    database_fault,
    parse,
    scope,
    sha,
)
from .inspection import instant
from .material import Blobs

_UUID4 = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)

_REMOTE = {"negotiate": "buyerNegotiationId", "transfer": "transferId"}

STEP = (
    "store",
    "discover",
    "offer",
    "negotiate",
    "transfer",
    "receive",
    "inspect",
    "withdraw",
)

# Steps that open or use access to a product, or prepare it. Withdrawal stops these.
ACCESS = ("store", "discover", "offer", "negotiate", "transfer", "receive")

# Steps that write where every revision of a product has the same identifiers: the
# repository and the registry. Only the newest approved revision may take them.
SHARED = ("store", "discover")

# Steps that outlive a connector: delivered bytes can still be inspected, and the
# registry entry and the delivery marker are not connector state.
LASTING = ("inspect", "withdraw")

# Steps that begin again when the request before them was repeated, by how the former
# attempt may have ended. A received file is never asked for again.
FOLLOWING = {
    "transfer": ("confirmed", "rejected", "superseded"),
    "receive": ("rejected", "superseded"),
}
_RESTORED, _REPEATED = {"because": "restored"}, {"because": "repeated"}
OBSERVED = {"because": "observed"}


# Why a step was put back: a fixed code, never the text of an error.
REASON = re.compile(r"[a-z][a-z-]{0,39}")

SKEW = 30  # below any useful lease, so an early clock cannot end one


def clock(now) -> int:
    # A time far ahead (milliseconds, say) could never be corrected in an
    # append-only log: every later caller would look like a clock regression.
    if type(now) is not int or not 0 <= now <= int(time.time()) + SKEW:
        raise Conflict("invalid clock")
    return now


def _reason(reason) -> bool:
    return isinstance(reason, str) and REASON.fullmatch(reason) is not None


def _kind(kind) -> str:
    if kind not in STEP:
        raise Conflict("invalid kind")
    return kind


def opid(org: str, revision: str, kind: str, epoch: str, attempt: int = 0) -> str:
    # The epoch is part of the identity: a connector that lost its state starts a
    # new chain for the same reviewed revision, beside the old evidence.
    key: dict[str, str | int] = {
        "org": scope(org),
        "revision": check_digest(revision),
        "kind": _kind(kind),
        "epoch": check_digest(epoch),
    }
    if attempt:
        key["attempt"] = attempt
    return sha(canonical(key).encode("utf-8"))


def current_epoch(c, org) -> str | None:
    row = c.execute(
        "SELECT epoch FROM epochs WHERE org=? ORDER BY seq DESC LIMIT 1", (scope(org),)
    ).fetchone()
    return None if row is None else row[0]


def _add_epoch(c, org, epoch, now, reason) -> None:
    c.execute(
        "INSERT INTO epochs (org, epoch, at, reason) VALUES (?,?,?,?)",
        (org, epoch, now, canonical(reason)),
    )


def open_epoch(store: Store, org: str, epoch: str, reason: dict, now: int) -> list[str]:
    """Record a new connector lifetime and close all work left in earlier ones.

    The caller must have observed the change on the connectors themselves and must
    have verified that no offer of ours is still live there: work closed here is
    never reconciled again. Inspection and withdrawal stay open.
    """
    try:
        org, epoch, now = scope(org), check_digest(epoch), clock(now)
        if not isinstance(reason, dict) or not reason:
            raise Conflict("invalid reason")
        with store.tx() as c:
            if current_epoch(c, org) != epoch:
                if c.execute(
                    "SELECT 1 FROM epochs WHERE org=? AND epoch=?", (org, epoch)
                ).fetchone():
                    raise Conflict("epoch already retired")
                _add_epoch(c, org, epoch, now, reason)
            lost = [
                r[0]
                for r in c.execute(
                    "SELECT id FROM operations JOIN outbox USING (org, id)"
                    " WHERE org=? AND epoch<>? AND kind NOT IN (?,?)"
                    " ORDER BY created, id",
                    (org, epoch, *LASTING),
                ).fetchall()
            ]
            for oid in lost:
                if not _close(
                    c, org, oid, now, "remote_lost", "retired", {"epoch": epoch}
                ):
                    raise Conflict("operation still leased")
            return lost
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("epoch change rejected") from exc


def _close(c, org, oid, now, state, event, details) -> bool:
    """End an open operation without a claim. False while a worker may be active."""
    d = current(c, org, oid)
    if now < d["updated"]:
        raise Conflict("clock regressed")
    if d["until_at"] is not None and d["until_at"] > now:
        return False
    c.execute(
        "UPDATE operations SET state=?, owner=NULL, until_at=NULL, updated=?"
        " WHERE org=? AND id=?",
        (state, now, org, oid),
    )
    c.execute("DELETE FROM outbox WHERE org=? AND id=?", (org, oid))
    record(c, org, oid, now, event, details)
    return True


def record(c, org, oid, now, event, details) -> None:
    if not isinstance(event, str) or not event or not isinstance(details, dict):
        raise Conflict("invalid event")
    c.execute(
        "INSERT INTO events (org, id, at, event, details) VALUES (?,?,?,?,?)",
        (scope(org), check_digest(oid), clock(now), event, canonical(details)),
    )


def _check_intent(kind, intent) -> None:
    if not isinstance(intent, dict):
        raise Conflict("invalid intent")
    if kind == "negotiate" and (
        set(intent) != {"operation", "offer"} or intent["operation"] != "negotiate"
    ):
        raise Conflict("invalid negotiate intent")
    if kind == "transfer" and (
        set(intent) != {"operation", "agreement"} or intent["operation"] != "transfer"
    ):
        raise Conflict("invalid transfer intent")
    canonical(intent)


def enqueue(c, org, rev, kind, intent, epoch, now) -> str:
    org, rev, kind, epoch, now = (
        scope(org),
        check_digest(rev),
        _kind(kind),
        check_digest(epoch),
        clock(now),
    )
    _check_intent(kind, intent)
    text = canonical(intent)
    active = current_epoch(c, org)
    # Inspection of delivered bytes outlives the connector that delivered them.
    if active not in (None, epoch) and kind != "inspect":
        raise Conflict("epoch is not current")
    if kind == "withdraw":
        # One withdrawal per revision, whichever connector lifetime it began in.
        epoch = withdrawing(c, org, rev) or epoch
    elif kind != "inspect" and withdrawing(c, org, rev):
        raise Conflict("revision withdrawn")
    attempt, why = 0, None
    if last := newest(c, org, rev, kind, epoch):
        if canonical(last["intent"]) == text:
            if last["state"] not in _QUEUED and last["state"] != "confirmed":
                raise Conflict("operation ended")
            return last["id"]
        # A revision that was replaced and is wanted back takes its places again.
        if kind in SHARED and last["state"] in _TERMINAL:
            why = _RESTORED
        elif last["state"] in FOLLOWING.get(kind, ()):
            why = _REPEATED
        else:
            raise Conflict("operation differs")
        attempt = last["attempt"] + 1
    oid = opid(org, rev, kind, epoch, attempt)
    if (
        c.execute(
            "SELECT 1 FROM revisions WHERE org=? AND revision=?", (org, rev)
        ).fetchone()
        is None
    ):
        raise Conflict("unknown revision")
    if active is None:
        _add_epoch(c, org, epoch, now, {"opened": "first operation"})
    if kind == "withdraw":
        _withdrawable(c, org, rev, intent, now)
    elif kind != "store":
        _prior(c, org, rev, kind, intent, epoch, now)
    _insert(c, org, rev, kind, text, epoch, attempt, why, now)
    if kind == "withdraw":
        supersede(c, org, rev, now)
    return oid


def _insert(c, org, rev, kind, text, epoch, attempt, why, now) -> str:
    oid = opid(org, rev, kind, epoch, attempt)
    c.execute(
        "INSERT INTO operations (org, id, revision, kind, intent, epoch, state,"
        " created, updated, attempt) VALUES (?,?,?,?,?,?,'requested',?,?,?)",
        (org, oid, rev, kind, text, epoch, now, now, attempt),
    )
    c.execute("INSERT INTO outbox (org, id, due) VALUES (?,?,?)", (org, oid, now))
    details = {"kind": kind, "intentSha256": sha(text.encode("utf-8")), "epoch": epoch}
    if attempt:
        details |= {"retryOf": opid(org, rev, kind, epoch, attempt - 1), "why": why}
    record(c, org, oid, now, "requested", details)
    return oid


def newest(c, org, rev, kind, epoch) -> dict | None:
    """The last attempt at this step in one connector lifetime."""
    row = c.execute(
        "SELECT id FROM operations WHERE org=? AND revision=? AND kind=? AND epoch=?"
        " ORDER BY attempt DESC LIMIT 1",
        (scope(org), check_digest(rev), _kind(kind), check_digest(epoch)),
    ).fetchone()
    return None if row is None else current(c, org, row[0])


def family(c, org, rev) -> list[str]:
    """Every revision of the same product: linked by what each one replaced."""
    return [
        r[0]
        for r in c.execute(
            "WITH RECURSIVE f(rev) AS (SELECT ? UNION"
            " SELECT CASE WHEN v.parent=f.rev THEN v.revision ELSE v.parent END"
            " FROM f JOIN revisions v ON v.org=? AND v.parent IS NOT NULL"
            " AND (v.parent=f.rev OR v.revision=f.rev)) SELECT rev FROM f ORDER BY rev",
            (check_digest(rev), scope(org)),
        ).fetchall()
    ]


def latest(c, org, revs) -> dict | None:
    """The last decision about these revisions: whose content the shared places get."""
    row = c.execute(
        "SELECT o.id FROM operations o JOIN events e ON e.org=o.org AND e.id=o.id"
        " WHERE o.org=? AND o.kind='store' AND e.event='requested'"
        f" AND o.revision IN ({_marks(revs)}) ORDER BY e.seq DESC LIMIT 1",
        (scope(org), *revs),
    ).fetchone()
    return None if row is None else current(c, org, row[0])


def _marks(values) -> str:
    return ",".join("?" * len(values))


def retry(store: Store, org: str, oid: str, why: dict, now: int) -> str:
    """Ask again for a negotiation or transfer.

    Either the connector has ended it, or it was confirmed but its file was never
    received, and the partner no longer honours it: after a loss of its contracts, or
    with new keys. Only a person decides this: the other side may have refused on
    purpose. The former request stays in the history, and the new one is a separate
    operation. Steps that rest on the former one give way.

    A side that only observes the partner's requests uses this as well, to record
    that the partner has begun another one. That is a fact even after the access ended.
    """
    try:
        org, oid, now = scope(org), check_digest(oid), clock(now)
        if not isinstance(why, dict) or not why:
            raise Conflict("invalid reason")
        canonical(why)
        with store.tx() as c:
            d = current(c, org, oid)
            rev, kind, epoch = d["revision"], d["kind"], d["epoch"]
            if d["state"] not in ("rejected", "confirmed") or kind not in _REMOTE:
                raise Conflict("not an ended request")
            if current_epoch(c, org) != epoch:
                raise Conflict("epoch is not current")
            if withdrawing(c, org, rev):
                raise Conflict("revision withdrawn")
            if now < d["updated"]:
                raise Conflict("clock regressed")
            attempt = d["attempt"] + 1
            new = opid(org, rev, kind, epoch, attempt)
            if c.execute(
                "SELECT 1 FROM operations WHERE org=? AND id=?", (org, new)
            ).fetchone():
                return new
            until = access_end(c, org, rev)
            if why != OBSERVED and until is not None and instant(until) <= now:
                raise Conflict("access has ended")
            _prior(c, org, rev, kind, d["intent"], epoch, now)
            _give_way(c, org, rev, kind, epoch, now)
            text = canonical(d["intent"])
            return _insert(c, org, rev, kind, text, epoch, attempt, why, now)
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("retry rejected") from exc


def _give_way(c, org, rev, kind, epoch, now) -> None:
    """Close what follows a request that is about to be repeated."""
    for later in STEP[STEP.index(kind) + 1 : STEP.index("inspect")]:
        d = newest(c, org, rev, later, epoch)
        if d is None:
            continue
        if later == "receive" and d["state"] == "confirmed":
            raise Conflict("already received")
        if d["state"] in ("prepared", "bound", "conflict"):
            raise Conflict("a later step is unreconciled")
        if d["state"] == "requested" and not _close(
            c, org, d["id"], now, "superseded", "superseded", {}
        ):
            raise Conflict("exchange step still leased")


def follow(store: Store, org: str, rev: str, kind: str, epoch: str, now: int) -> str:
    """Queue the step after a confirmed one, for a side that waits for its partner.

    `Claim.finish(..., follow=False)` leaves it out: the partner may never take it.
    """
    try:
        org, rev, now = scope(org), check_digest(rev), clock(now)
        if _kind(kind) not in ("negotiate", "transfer", "receive"):
            raise Conflict("invalid kind")
        with store.tx() as c:
            p = newest(c, org, rev, STEP[STEP.index(kind) - 1], epoch)
            if p is None:
                raise Conflict("unknown operation")
            return enqueue(c, org, rev, kind, intent_after(p), epoch, now)
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("step rejected") from exc


def withdrawing(c, org, rev) -> str | None:
    """The epoch in which this revision's withdrawal was requested, if any.

    Bound to the revision, not the epoch: a withdrawn revision stays withdrawn.
    """
    row = c.execute(
        "SELECT epoch FROM operations WHERE org=? AND revision=? AND kind='withdraw'",
        (scope(org), check_digest(rev)),
    ).fetchone()
    return None if row is None else row[0]


def _withdrawable(c, org, rev, intent, now) -> None:
    # Only a registration that may exist is needed, from any connector lifetime.
    if not intent:
        raise Conflict("invalid withdraw intent")
    last = c.execute(
        "SELECT max(updated) FROM operations"
        " WHERE org=? AND revision=? AND kind='discover'",
        (org, rev),
    ).fetchone()[0]
    if last is None:
        raise Conflict("unknown operation")
    if now < last:
        raise Conflict("clock regressed")


def open_access(c, org, rev) -> list[dict]:
    rows = c.execute(
        "SELECT id FROM operations JOIN outbox USING (org, id)"
        " WHERE org=? AND revision=?",
        (scope(org), check_digest(rev)),
    ).fetchall()
    return [d for d in (current(c, org, r[0]) for r in rows) if d["kind"] in ACCESS]


def supersede(c, org, rev, now) -> bool:
    """Close access steps with no recorded remote request. True if one is leased.

    Prepared and bound steps stay open: a remote object may exist, so they need
    reconciliation. `superseded` does not prove an offer was never published, since
    a worker may have died while publishing: withdrawal must delete and verify the
    offer by its deterministic ids whatever the state recorded here.
    """
    return any(
        [
            not _close(c, org, d["id"], now, "superseded", "superseded", {})
            for d in open_access(c, org, rev)
            if d["state"] == "requested"
        ]
    )


_COLS = (
    "id",
    "revision",
    "kind",
    "intent",
    "epoch",
    "state",
    "fence",
    "owner",
    "until_at",
    "remote",
    "result",
    "created",
    "updated",
    "attempt",
)


def current(c, org, oid) -> dict:
    row = c.execute(
        f"SELECT {', '.join(_COLS)} FROM operations WHERE org=? AND id=?",
        (scope(org), check_digest(oid)),
    ).fetchone()
    if row is None:
        raise Conflict("unknown operation")
    d = dict(zip(_COLS, row))
    d["intent"] = parse(d["intent"])
    d["result"] = None if d["result"] is None else parse(d["result"])
    _integrity(c, org, oid, d)
    _evidence(c, org, oid, d)
    return d


_SNAPSHOT_KEYS = {
    "orderSha256",
    "productSha256",
    "revision",
    "size",
    "format",
    "target",
    "templates",
    "attachments",
    "exceptions",
    "reportSha256",
    "mapping",
}


def _check_pins(pins, order: bytes, product: bytes) -> dict:
    # Structural/digest check only; this never parses or validates the product content itself.
    if not isinstance(pins, dict) or set(pins) != _SNAPSHOT_KEYS:
        raise Conflict("invalid pins")
    for k in ("orderSha256", "productSha256", "revision", "reportSha256"):
        check_digest(pins[k])
    ps = sha(product)
    if (
        pins["revision"] != sha(order + product)
        or pins["productSha256"] != ps
        or pins["orderSha256"] != sha(order)
        or type(pins["size"]) is not int
        or pins["size"] != len(product)
    ):
        raise Conflict("pins mismatch")
    if pins["format"] not in ("aasx-json", "aasx-xml") or pins["target"] not in (
        "3.1",
        "3.0",
    ):
        raise Conflict("invalid format")
    if not isinstance(pins["templates"], list) or not pins["templates"]:
        raise Conflict("invalid templates")
    m = pins["mapping"]
    if (
        not isinstance(m, dict)
        or set(m) != {"profile", "sha256"}
        or m["profile"] != "identity/1"
    ):
        raise Conflict("invalid mapping")
    expect = {"profile": "identity/1", "source": ps, "derived": ps}
    # assumes claims.digest(x) == sha(canonical(x).encode("utf-8"))
    if check_digest(m["sha256"]) != sha(canonical(expect).encode("utf-8")):
        raise Conflict("mapping mismatch")
    canonical(pins)
    return pins


_QUEUED = ("requested", "prepared", "bound")
_TERMINAL = ("confirmed", "conflict", "rejected", "remote_lost", "superseded")


def _integrity(c, org, oid, d) -> None:
    org, oid = scope(org), check_digest(oid)
    key = (d["revision"], d["kind"], d["epoch"], d["attempt"])
    if d.get("id") != oid or opid(org, *key) != oid:
        raise Conflict("operation identity mismatch")
    check_digest(d["epoch"])
    queued = (
        c.execute("SELECT 1 FROM outbox WHERE org=? AND id=?", (org, oid)).fetchone()
        is not None
    )
    state = d["state"]
    if state in _QUEUED:
        if not queued:
            raise Conflict("missing outbox")
    elif state in _TERMINAL:
        if queued:
            raise Conflict("stale outbox")
        if state == "confirmed" and (
            not isinstance(d["result"], dict) or not d["result"]
        ):
            raise Conflict("missing result")
    else:
        raise Conflict("invalid state")


def _repeats(kind, state, intent, d, why) -> bool:
    """Whether this may be the attempt after one that ended like that."""
    if intent == canonical(d["intent"]):
        return kind in _REMOTE and state in ("rejected", "confirmed")
    if kind in SHARED:
        return state in _TERMINAL and why == _RESTORED
    return state in FOLLOWING.get(kind, ()) and why == _REPEATED


def _received_before(c, org, oid, d) -> bool:
    """Whether the file was already there when this attempt was requested."""
    return (
        c.execute(
            "SELECT 1 FROM operations o JOIN events e ON e.org=o.org AND e.id=o.id"
            " WHERE o.org=? AND o.revision=? AND o.epoch=? AND o.kind='receive'"
            " AND e.event='confirmed'"
            " AND e.seq < (SELECT min(seq) FROM events WHERE org=? AND id=?)",
            (org, d["revision"], d["epoch"], org, oid),
        ).fetchone()
        is not None
    )


def _evidence(c, org, oid, d) -> None:
    kind, st, last = d["kind"], None, None
    owner = remote = None
    fence = until = due = 0  # until is 0 when nobody holds the operation
    ihash = sha(canonical(d["intent"]).encode("utf-8"))
    rhash = None if d["result"] is None else sha(canonical(d["result"]).encode("utf-8"))
    cur = c.execute(
        "SELECT at, event, details FROM events WHERE org=? AND id=? ORDER BY seq",
        (org, oid),
    )
    for at, ev, det in cur:
        x = parse(det)
        if (
            type(at) is not int
            or at < 0
            or (last is not None and at < last)
            or not isinstance(x, dict)
            or st in _TERMINAL
        ):
            raise Conflict("evidence mismatch")
        last = at
        if st is None:
            wanted = {"kind": kind, "epoch": d["epoch"], "intentSha256": ihash}
            if d["attempt"]:
                key = (org, d["revision"], kind, d["epoch"], d["attempt"] - 1)
                wanted |= {"retryOf": opid(*key), "why": x.get("why")}
                before = c.execute(
                    "SELECT state, intent FROM operations WHERE org=? AND id=?",
                    (org, wanted["retryOf"]),
                ).fetchone()
                if (
                    before is None
                    or not _repeats(kind, before[0], before[1], d, x.get("why"))
                    or (
                        kind in _REMOTE
                        and before[0] == "confirmed"
                        and _received_before(c, org, oid, d)
                    )
                ):
                    raise Conflict("retry without an ended request")
            ok = (
                ev == "requested"
                and at == d["created"]
                and x == wanted
                and (
                    not d["attempt"] or (isinstance(x["why"], dict) and bool(x["why"]))
                )
            )
            st, due = "requested", at
        elif ev == "superseded":
            ok = (
                x == {}
                and kind in ACCESS
                and st == "requested"
                and (owner is None or until <= at)
            )
            st, owner, until = "superseded", None, 0
        elif ev == "retired":
            ok = (
                set(x) == {"epoch"}
                and x["epoch"] != d["epoch"]
                and kind not in LASTING
                and (owner is None or until <= at)
                and c.execute(
                    "SELECT 1 FROM epochs WHERE org=? AND epoch=?", (org, x["epoch"])
                ).fetchone()
                is not None
            )
            st, owner, until = "remote_lost", None, 0
        elif ev == "claimed":
            ok = (
                set(x) == {"owner", "fence", "until"}
                and type(x["fence"]) is int
                and x["fence"] == fence + 1
                and (owner is None or until <= at)
                and at >= due
                and type(x["until"]) is int
                and 0 < x["until"] - at <= 1800
                and isinstance(x["owner"], str)
                and bool(x["owner"])
            )
            fence, owner, until = x.get("fence", 0), x.get("owner"), x.get("until", 0)
        else:
            ok = (
                owner is not None
                and until > at
                and type(x.get("fence")) is int
                and x.get("fence") == fence
            )
            k = set(x) - {"fence"}
            if ev == "renewed":
                u = x.get("until", 0)
                ok = (
                    ok
                    and k == {"until"}
                    and type(u) is int
                    and 0 < u - at <= 1800
                    and u >= until
                )
                until = u
            elif ev == "released":
                due = x.get("due", 0)
                ok = (
                    ok
                    and k in ({"due"}, {"due", "reason"})
                    and type(due) is int
                    and 0 <= due - at <= 86400
                    and _reason(x.get("reason", "none"))
                )
                owner, until = None, 0
            elif ev == "blocked":
                ok = ok and k == {"reason"} and x["reason"] in ("conflict", "rejected")
                st, owner, until = x.get("reason"), None, 0
            elif ev == "started":
                ok = ok and k == set() and kind == "store"
            elif ev == "prepared":
                ok = (
                    ok
                    and kind in _REMOTE
                    and st == "requested"
                    and k == {"intent"}
                    and x["intent"] == ihash
                )
                st = "prepared"
            elif ev == "bound":
                r = x.get("remote")
                ok = (
                    ok
                    and kind in _REMOTE
                    and st == "prepared"
                    and k == {"remote"}
                    and isinstance(r, str)
                    and _UUID4.fullmatch(r) is not None
                )
                st, remote = "bound", r
            elif ev == "confirmed":
                ok = (
                    ok
                    and k == {"resultSha256"}
                    and rhash is not None
                    and x["resultSha256"] == rhash
                    and st == ("bound" if kind in _REMOTE else "requested")
                )
                st, owner, until = "confirmed", None, 0
            else:
                ok = False
        if not ok:
            raise Conflict("evidence mismatch")
    orow = c.execute(
        "SELECT due FROM outbox WHERE org=? AND id=?", (scope(org), check_digest(oid))
    ).fetchone()
    if st in _QUEUED and (orow is None or orow[0] != due):
        raise Conflict("evidence mismatch")
    if (
        st is None
        or last != d["updated"]
        or st != d["state"]
        or fence != d["fence"]
        or owner != d["owner"]
        or (until or None) != d["until_at"]
        or remote != d["remote"]
        or (st == "confirmed") != (rhash is not None)
    ):
        raise Conflict("evidence mismatch")
    if (
        st == "confirmed"
        and kind in _REMOTE
        and d["result"].get(_REMOTE[kind]) != remote
    ):
        raise Conflict("evidence mismatch")


def _prior(c, org, rev, kind, intent, epoch, now) -> None:
    org, kind, epoch, now = scope(org), _kind(kind), check_digest(epoch), clock(now)
    p = newest(c, org, rev, STEP[STEP.index(kind) - 1], epoch)
    if p is None:
        raise Conflict("unknown operation")
    if p["state"] != "confirmed":
        raise Conflict("prior stage not confirmed")
    if type(p["updated"]) is not int or now < p["updated"]:
        raise Conflict("clock regressed")
    if canonical(intent) != canonical(intent_after(p)):
        raise Conflict("intent not bound to prior result")
    if kind == "receive":
        made = newest(c, org, rev, "negotiate", epoch)
        if (
            made is None
            or made["state"] != "confirmed"
            or p["intent"] != intent_after(made)
        ):
            raise Conflict("transfer of a former agreement")


def intent_after(p: dict) -> dict:
    """What the step after this confirmed one is asked to do."""
    result = p["result"]
    if p["kind"] == "offer":
        return {"operation": "negotiate", "offer": result}
    if p["kind"] == "negotiate":
        return {"operation": "transfer", "agreement": result}
    return {
        "prior": p["id"],
        "resultSha256": sha(canonical(result).encode("utf-8")),
    }


def _approval(approval, rev, now) -> str | None:
    """The revision this approval replaces, once its form is right."""
    if not isinstance(approval, dict) or not {
        "by",
        "at",
        "revision",
        "replaces",
        "shell",
    } <= set(approval):
        raise Conflict("invalid approval")
    canonical(approval)
    old, names = approval["replaces"], (approval["by"], approval["shell"])
    # PostgreSQL cannot read a text with a zero byte back out of a record.
    if not all(isinstance(n, str) and n.strip() and "\0" not in n for n in names):
        raise Conflict("invalid approval")
    if clock(approval["at"]) > now + SKEW:
        raise Conflict("invalid approval")
    if approval["revision"] != rev:
        raise Conflict("approval is for another revision")
    if old is not None and check_digest(old) == rev:
        raise Conflict("invalid approval")
    return old


def _shells(c, org) -> list[tuple[str, str | None]]:
    """Each revision with the shells its approvals name, None in an older approval.

    An approval that ended before anything was written does not count. The worker may
    have found that the package has another shell, or never have looked.
    """
    return c.execute(
        "SELECT o.revision, json_extract(o.intent, '$.approval.shell') AS shell"
        " FROM operations o WHERE o.org=? AND o.kind='store'"
        " AND (o.state IN ('requested','confirmed') "
        " OR json_extract(o.intent, '$.approval.shell') IS NULL OR EXISTS"
        " (SELECT 1 FROM events e WHERE e.org=o.org AND e.id=o.id"
        " AND e.event='started'))",
        (org,),
    ).fetchall()


def _known(c, org, shell, mine=()) -> bool:
    """Whether another product has this shell."""
    return any(s == shell and rev not in mine for rev, s in _shells(c, org))


def _unnamed(c, org) -> bool:
    """Whether a product exists whose shell no approval names, so nobody knows it."""
    rows = _shells(c, org)
    named = {rev for rev, shell in rows if shell is not None}
    return any(
        rev not in named and not named & set(family(c, org, rev)) for rev, _ in rows
    )


def end_of(approval: dict) -> str | None:
    """When access ends by the terms of an approval. Older ones name no terms."""
    return (approval.get("terms") or {}).get("until")


def _ends(c, org, rev) -> set[str | None]:
    rows = c.execute(
        "SELECT intent FROM operations WHERE org=? AND revision=? AND kind='store'",
        (scope(org), check_digest(rev)),
    ).fetchall()
    return {end_of(parse(r[0])["approval"]) for r in rows}


def access_end(c, org, rev) -> str | None:
    """When access to a revision ends, if ever. All its approvals agree on that."""
    return next(iter(_ends(c, org, rev)), None)


def keep_end(c, org, rev, until: str | None) -> None:
    """The connectors keep one offer for each revision, and agreements refer to it."""
    if _ends(c, org, rev) - {until}:
        raise Conflict("the end of access is fixed")


def _decide(c, org, rev, old, approval, new, epoch, now) -> None:
    """Accept a decision only if it was made with the present state in view."""
    shell = approval["shell"]
    if new and old is None:
        # Two products cannot share one shell: both would wait for the same place.
        if _known(c, org, shell):
            raise Conflict("product is known, name the revision it replaces")
        if _unnamed(c, org):
            raise Conflict("approve older products again first")
        return
    keep_end(c, org, rev, end_of(approval))
    revs = family(c, org, old if new else rev)
    top = latest(c, org, revs)
    if top is None:
        raise Conflict("unknown revision")
    text = canonical({"approval": approval})
    if canonical(top["intent"]) == text:
        # The same decision again. Another product may have the shell by now.
        if _known(c, org, shell, revs):
            raise Conflict("product is known, name the revision it replaces")
        return
    was = top["intent"]["approval"]  # older ones may lack `replaces` and `shell`
    if {s for r, s in _shells(c, org) if r in revs} - {shell, None}:
        raise Conflict("approval is for another product")
    if _known(c, org, shell, revs):
        raise Conflict("product is known, name the revision it replaces")
    # Either the present revision is replaced, or it is published once more.
    again = top["revision"] == rev and was.get("replaces") == old
    if again and top["state"] in _QUEUED and top["epoch"] == epoch:
        raise Conflict("operation differs")
    if top["revision"] != old and not again:
        raise Conflict("approval is out of date")
    ops = c.execute(
        "SELECT o.id, o.kind, o.intent, x.id FROM operations o LEFT JOIN outbox x"
        " ON x.org=o.org AND x.id=o.id WHERE o.org=? AND o.kind IN (?,?)"
        f" AND o.revision IN ({_marks(revs)})",
        (org, *SHARED, *revs),
    ).fetchall()
    if any(o[1] == "store" and o[2] == text for o in ops):
        raise Conflict("approval was used before")
    for oid, _, _, queued in ops:
        if queued and not _close(c, org, oid, now, "superseded", "superseded", {}):
            raise Conflict("operation still leased")


def submit(
    store: Store,
    blobs: Blobs,
    org: str,
    order: bytes,
    product: bytes,
    pins: dict,
    approval: dict,
    epoch: str,
    now: int,
) -> str:
    """Carry out one reviewer's decision to publish this revision.

    The approval names the `shell`, the revision, the one it `replaces` (None for a new
    product) and the time. It is refused when another decision came in between, and it counts
    once: only the latest one can be carried out again, after a connector restart.
    Naming a newer revision as replaced brings an earlier one back.
    """
    try:
        org, epoch, now = scope(org), check_digest(epoch), clock(now)
        if not isinstance(order, bytes) or not isinstance(product, bytes):
            raise Conflict("invalid material")
        pins = _check_pins(pins, order, product)
        old = _approval(approval, pins["revision"], now)
        if (
            blobs.put(org, order) != pins["orderSha256"]
            or blobs.put(org, product) != pins["productSha256"]
        ):
            raise Conflict("blob digest mismatch")
        return _accept(store, org, pins, old, approval, epoch, now)
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("submit rejected") from exc


def _accept(store, org, pins, old, approval, epoch, now) -> str:
    rev, ptext = pins["revision"], canonical(pins)
    with store.tx() as c:
        row = c.execute(
            "SELECT pins FROM revisions WHERE org=? AND revision=?", (org, rev)
        ).fetchone()
        if row is not None and row[0] != ptext:
            raise Conflict("revision differs")
        _decide(c, org, rev, old, approval, row is None, epoch, now)
        if row is None:
            what = pins["productSha256"], pins["orderSha256"], old, ptext, now
            c.execute(
                "INSERT INTO revisions (org, revision, product, request, parent, pins, created)"
                " VALUES (?,?,?,?,?,?,?)",
                (org, rev, *what),
            )
        return enqueue(c, org, rev, "store", {"approval": approval}, epoch, now)


def obtain(
    store: Store,
    blobs: Blobs,
    org: str,
    order: bytes,
    rev: str,
    product: str,
    approval: dict,
    epoch: str,
    now: int,
) -> str:
    """Carry out one buyer's decision to obtain this revision for this order.

    The same rules as for `submit`, but the buyer has only the digest of the product
    until it has received it. Whoever receives it has to compare it with both digests.
    """
    try:
        org, epoch, now = scope(org), check_digest(epoch), clock(now)
        if not isinstance(order, bytes):
            raise Conflict("invalid material")
        pins = {
            "orderSha256": sha(order),
            "productSha256": check_digest(product),
            "revision": check_digest(rev),
        }
        old = _approval(approval, rev, now)
        if blobs.put(org, order) != pins["orderSha256"]:
            raise Conflict("blob digest mismatch")
        return _accept(store, org, pins, old, approval, epoch, now)
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("decision rejected") from exc


def due(
    store: Store, org: str, epoch: str | None, now: int, limit: int = 50
) -> list[dict]:
    """Open steps nobody holds, longest waiting first. A claim may still refuse.

    Steps of other connector lifetimes are left out, except the lasting ones. With no
    epoch only those are listed.
    """
    try:
        org, now = scope(org), clock(now)
        with store.tx(False) as c:
            rows = c.execute(
                "SELECT id, revision, kind, epoch FROM operations"
                " JOIN outbox USING (org, id) WHERE org=? AND due<=?"
                " AND (until_at IS NULL OR until_at<=?)"
                " AND (epoch=? OR kind IN (?,?))"
                " ORDER BY due, created, id LIMIT ?",
                (org, now, now, epoch, *LASTING, limit),
            ).fetchall()
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("read failed") from exc
    return [dict(zip(("id", "revision", "kind", "epoch"), r)) for r in rows]


def expecting(store: Store, org: str, epoch: str) -> list[dict]:
    """What a supplier's worker watches: revisions on offer whose file nobody confirmed.

    Each comes with the last negotiation and transfer recorded for it.
    """
    try:
        org, epoch = scope(org), check_digest(epoch)
        with store.tx(False) as c:
            rows = c.execute(
                "SELECT DISTINCT o.revision FROM operations o WHERE o.org=? AND o.epoch=?"
                " AND o.kind='offer' AND o.state='confirmed' AND NOT EXISTS"
                " (SELECT 1 FROM operations x WHERE x.org=o.org AND x.revision=o.revision"
                " AND (x.kind='withdraw' OR (x.kind='receive' AND x.epoch=o.epoch"
                " AND x.state='confirmed'))) ORDER BY o.revision",
                (org, epoch),
            ).fetchall()
            return [
                {
                    "revision": rev,
                    **{kind: newest(c, org, rev, kind, epoch) for kind in _REMOTE},
                }
                for (rev,) in rows
            ]
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("read failed") from exc


def on_offer(store: Store, org: str, epoch: str) -> tuple[set[str], set[str]]:
    """Revisions that a supplier's connector must offer now, and those it may offer."""
    try:
        with store.tx(False) as c:
            rows = c.execute(
                "SELECT revision, kind, state, attempt FROM operations WHERE org=?"
                " AND ((kind='offer' AND epoch=?) OR kind='withdraw') ORDER BY attempt",
                (scope(org), check_digest(epoch)),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    offer = {rev: state for rev, kind, state, _ in rows if kind == "offer"}
    gone = {rev: state for rev, kind, state, _ in rows if kind == "withdraw"}
    may = {rev for rev in offer if gone.get(rev) != "confirmed"}
    must = {rev for rev in may - set(gone) if offer[rev] == "confirmed"}
    return must, may


def relied_on(store: Store, org: str, epoch: str) -> dict[str, set[str]]:
    """Remote ids of a buyer's requests that a step still to be done depends on."""
    found: dict[str, set[str]] = {kind: set() for kind in _REMOTE}
    try:
        with store.tx(False) as c:
            for kind, remote in c.execute(
                "SELECT o.kind, o.remote FROM operations o WHERE o.org=? AND o.epoch=?"
                " AND o.kind IN (?,?) AND o.state='confirmed' AND NOT EXISTS"
                " (SELECT 1 FROM operations x WHERE x.org=o.org AND x.revision=o.revision"
                " AND (x.kind='withdraw' OR (x.epoch=o.epoch AND (x.kind='receive' AND"
                " x.state='confirmed' OR x.kind=o.kind AND x.attempt>o.attempt))))",
                (scope(org), check_digest(epoch), *_REMOTE),
            ).fetchall():
                found[kind].add(remote)
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    return found


def remotes(c, org, rev, epoch) -> dict[str, set[str]]:
    """The remote ids of every request made in one connector lifetime, by kind."""
    found: dict[str, set[str]] = {kind: set() for kind in _REMOTE}
    for kind, remote in c.execute(
        "SELECT kind, remote FROM operations WHERE org=? AND revision=? AND epoch=?"
        " AND remote IS NOT NULL",
        (scope(org), check_digest(rev), check_digest(epoch)),
    ).fetchall():
        found[kind].add(remote)
    return found


def load(store: Store, now: int) -> tuple[dict[str, int], int]:
    """How many steps are in each state, and for how long the oldest one nobody holds
    has been due. Totals only: they name no organisation and no product."""
    with store.tx(False) as c:
        found = c.execute("SELECT state, count(*) FROM operations GROUP BY state")
        states = {row[0]: row[1] for row in found.fetchall()}
        first = c.execute(
            "SELECT min(due) FROM operations JOIN outbox USING (org, id)"
            " WHERE until_at IS NULL OR until_at<=?",
            (now,),
        ).fetchone()[0]
    return states, 0 if first is None else max(0, now - first)


def revision(store: Store, org: str, rev: str) -> dict:
    try:
        org, rev = scope(org), check_digest(rev)
        with store.tx(False) as c:
            row = c.execute(
                "SELECT pins FROM revisions WHERE org=? AND revision=?", (org, rev)
            ).fetchone()
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("read failed") from exc
    if row is None:
        raise Conflict("unknown revision")
    return parse(row[0])


def relatives(store: Store, org: str, rev: str) -> list[dict]:
    """The pins of every other revision of this product, newest first."""
    try:
        org, rev = scope(org), check_digest(rev)
        with store.tx(False) as c:
            revs = family(c, org, rev)
            rows = c.execute(
                "SELECT pins FROM revisions WHERE org=? AND revision<>?"
                f" AND revision IN ({_marks(revs)}) ORDER BY created DESC, revision",
                (org, rev, *revs),
            ).fetchall()
        return [parse(r[0]) for r in rows]
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("read failed") from exc


def _writes(c, org, revs) -> tuple[str | None, list[str]]:
    """The revision last confirmed in the repository, and those begun since then."""
    rows = c.execute(
        "SELECT o.id, o.revision, e.event, json_extract(e.details, '$.fence')"
        " FROM operations o JOIN events e ON e.org=o.org AND e.id=o.id"
        " WHERE o.org=? AND o.kind='store'"
        " AND e.event IN ('started','confirmed','blocked')"
        f" AND o.revision IN ({_marks(revs)}) ORDER BY e.seq",
        (org, *revs),
    ).fetchall()
    for oid in {r[0] for r in rows}:
        current(c, org, oid)  # replays the events it is about to trust
    last: str | None = None
    begun: list[str] = []
    wrote = {}
    for oid, rev, event, fence in rows:
        if event == "started":
            wrote[oid] = fence
            begun.append(rev)
        # Only the attempt that wrote can have put the former package back.
        elif event == "confirmed" or wrote.get(oid) == fence:
            begun = []
            last = rev if event == "confirmed" else last
    return last, begun


def standing(store: Store, org: str, rev: str) -> tuple[str | None, list[str]]:
    """What the repository should hold for this product.

    Returns the revision last confirmed there, and those whose write was begun since
    then and never concluded. Records of these may be left over.
    """
    try:
        org, rev = scope(org), check_digest(rev)
        with store.tx(False) as c:
            return _writes(c, org, family(c, org, rev))
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("read failed") from exc


def neighbours(store: Store, org: str, rev: str) -> list[dict]:
    """The pins of every revision the repository may hold for other products."""
    try:
        org, rev = scope(org), check_digest(rev)
        with store.tx(False) as c:
            rows = c.execute(
                "SELECT revision, pins FROM revisions WHERE org=?", (org,)
            ).fetchall()
            pins, held = dict(rows), set()
            left = set(pins) - set(family(c, org, rev))
            while left:
                revs = family(c, org, left.pop())
                left -= set(revs)
                last, begun = _writes(c, org, revs)
                held |= {*begun, *([last] if last else [])}
        return [parse(pins[r]) for r in sorted(held)]
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("read failed") from exc


def _steps(c, org: str, rev: str) -> list[dict]:
    """Every step of a revision as it is now, oldest first."""
    rows = c.execute(
        "SELECT id FROM operations JOIN events USING (org, id)"
        " WHERE org=? AND revision=? GROUP BY id ORDER BY min(seq)",
        (org, rev),
    ).fetchall()
    return [current(c, org, r[0]) for r in rows]


def history(store: Store, org: str, rev: str) -> dict:
    try:
        org, rev = scope(org), check_digest(rev)
        with store.tx(False) as c:
            ops = _steps(c, org, rev)
            events = []
            for o in ops:
                for seq, oid, at, ev, det in c.execute(
                    "SELECT seq, id, at, event, details FROM events WHERE org=? AND id=? ORDER BY seq",
                    (org, o["id"]),
                ).fetchall():
                    events.append(
                        {
                            "seq": seq,
                            "id": oid,
                            "at": at,
                            "event": ev,
                            "details": parse(det),
                        }
                    )
        events.sort(key=lambda e: e["seq"])
        return {"operations": ops, "events": events}
    except Conflict:
        raise
    except sqlite3.OperationalError as exc:
        database_fault(exc)
    except Exception as exc:
        raise Conflict("read failed") from exc
