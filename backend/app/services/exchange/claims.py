# SPDX-License-Identifier: MPL-2.0
"""Leased claims over durable exchange operations (DS1f.2)."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Any

from .operations import (
    ACCESS,
    LASTING,
    STEP,
    _REMOTE,
    _UUID4,
    _reason,
    clock,
    current,
    current_epoch,
    enqueue,
    family,
    intent_after,
    newest,
    open_access,
    record,
    supersede,
    withdrawing,
)
from .store import Conflict, Store, canonical, check_digest, database_fault, scope, sha

_OWNER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_LIVE = frozenset({"requested", "prepared", "bound"})
# Remote loss is never a worker's verdict: see operations.open_epoch.
_BLOCK = frozenset({"conflict", "rejected"})


def _ttl(ttl: Any) -> int:
    if not isinstance(ttl, int) or isinstance(ttl, bool):
        raise Conflict("invalid ttl")
    if not 1 <= ttl <= 1800:
        raise Conflict("invalid ttl")
    return ttl


def _guard(fn):
    def wrap(*a, **k):
        try:
            return fn(*a, **k)
        except Conflict:
            raise
        except sqlite3.OperationalError as exc:
            database_fault(exc)
        except Exception as exc:
            raise Conflict("operation failed") from exc

    wrap.__name__ = fn.__name__
    return wrap


def _stop_publishing(c, org: str, row: dict) -> None:
    if (
        row["kind"] in ACCESS
        and row["state"] == "requested"
        and withdrawing(c, org, row["revision"])
    ):
        raise Conflict("withdrawal requested")


def _one_registrar(c, org: str, row: dict, t: int) -> None:
    """The registry has one entry for all revisions of a product, by its own id.

    Withdrawing one revision while another registers could delete the new entry.
    """
    if row["kind"] not in ("discover", "withdraw"):
        return
    for rev in family(c, org, row["revision"]):
        # The steps of one revision already exclude each other.
        if (
            rev != row["revision"]
            and c.execute(
                "SELECT 1 FROM operations WHERE org=? AND revision=?"
                " AND kind IN ('discover','withdraw') AND until_at>?",
                (org, rev, t),
            ).fetchone()
        ):
            raise Conflict("product entry in use")


def _identity(value) -> str:
    if not isinstance(value, str) or not _UUID4.fullmatch(value):
        raise Conflict("invalid identity")
    return value


def _one(cur) -> None:
    if getattr(cur, "rowcount", 1) != 1:
        raise Conflict("stale claim")


@_guard
def claim(
    store: Store, org: str, oid: str, owner: str, epoch: str, now: Any, ttl: int = 180
) -> "Claim":
    org = scope(org)
    check_digest(oid)
    check_digest(epoch)
    if not isinstance(owner, str) or not _OWNER.fullmatch(owner):
        raise Conflict("invalid owner")
    t, span = clock(now), _ttl(ttl)
    with store.tx() as c:
        due = c.execute(
            "SELECT due FROM outbox WHERE org=? AND id=?", (org, oid)
        ).fetchone()
        if due is None or int(due[0]) > t:
            raise Conflict("not due")
        row = current(c, org, oid)
        if t < int(row["updated"]):
            raise Conflict("clock regression")
        if row["state"] not in _LIVE or row["kind"] not in STEP:
            raise Conflict("not claimable")
        if row["epoch"] != epoch or (
            row["kind"] not in LASTING and current_epoch(c, org) not in (None, epoch)
        ):
            raise Conflict("epoch mismatch")
        if row["until_at"] is not None and int(row["until_at"]) > t:
            raise Conflict("leased")
        _stop_publishing(c, org, row)
        _one_registrar(c, org, row, t)
        if row["kind"] == "withdraw" and supersede(c, org, row["revision"], t):
            raise Conflict("exchange step still leased")
        fence = int(row["fence"]) + 1
        _one(
            c.execute(
                "UPDATE operations SET fence=?, owner=?, until_at=?, updated=? "
                "WHERE org=? AND id=? AND fence=?",
                (fence, owner, t + span, t, org, oid, int(row["fence"])),
            )
        )
        record(
            c,
            org,
            oid,
            t,
            "claimed",
            {"owner": owner, "fence": fence, "until": t + span},
        )
    return Claim(store, org, oid, owner, fence, epoch)


@dataclass(frozen=True)
class Claim:
    store: Store
    org: str
    oid: str
    owner: str
    fence: int
    epoch: str

    def checked(self, c, now: Any) -> dict:
        t = clock(now)
        row = current(c, self.org, self.oid)
        if t < int(row["updated"]):
            raise Conflict("clock regression")
        if (
            row["owner"] != self.owner
            or int(row["fence"]) != self.fence
            or row["until_at"] is None
            or int(row["until_at"]) <= t
        ):
            raise Conflict("lease lost")
        if row["epoch"] != self.epoch:
            raise Conflict("epoch mismatch")
        if row["state"] not in _LIVE or row["kind"] not in STEP:
            raise Conflict("invalid state")
        return row

    def _set(self, c, t: int, sql: str, args: tuple) -> None:
        _one(
            c.execute(
                f"UPDATE operations SET {sql}, updated=? "
                "WHERE org=? AND id=? AND owner=? AND fence=?",
                (*args, t, self.org, self.oid, self.owner, self.fence),
            )
        )

    @_guard
    def read(self, now: Any) -> dict:
        with self.store.tx(False) as c:
            return self.checked(c, now)

    @_guard
    def renew(self, now: Any, ttl: int = 180) -> int:
        t, span = clock(now), _ttl(ttl)
        with self.store.tx() as c:
            row = self.checked(c, t)
            if row["kind"] in ACCESS and withdrawing(c, self.org, row["revision"]):
                raise Conflict("withdrawal requested")
            if t + span < row["until_at"]:
                raise Conflict("invalid renewal")
            self._set(c, t, "until_at=?", (t + span,))
            record(
                c,
                self.org,
                self.oid,
                t,
                "renewed",
                {"fence": self.fence, "until": t + span},
            )
        return t + span

    @_guard
    def release(self, now: Any, delay: int = 0, reason: str | None = None) -> None:
        if (
            not isinstance(delay, int)
            or isinstance(delay, bool)
            or not 0 <= delay <= 86400
        ):
            raise Conflict("invalid delay")
        if reason is not None and not _reason(reason):
            raise Conflict("invalid reason")
        t = clock(now)
        with self.store.tx() as c:
            self.checked(c, t)
            self._set(c, t, "owner=NULL, until_at=NULL", ())
            _one(
                c.execute(
                    "UPDATE outbox SET due=? WHERE org=? AND id=?",
                    (t + delay, self.org, self.oid),
                )
            )
            record(
                c,
                self.org,
                self.oid,
                t,
                "released",
                {"fence": self.fence, "due": t + delay}
                | ({} if reason is None else {"reason": reason}),
            )

    @_guard
    def block(self, now: Any, reason: str) -> None:
        if reason not in _BLOCK:
            raise Conflict("invalid reason")
        t = clock(now)
        with self.store.tx() as c:
            if self.checked(c, t)["kind"] == "withdraw":
                # Ending it would leave an offer live with no way to ask again.
                raise Conflict("withdrawal must be completed")
            self._set(c, t, "state=?, owner=NULL, until_at=NULL", (reason,))
            c.execute("DELETE FROM outbox WHERE org=? AND id=?", (self.org, self.oid))
            record(
                c,
                self.org,
                self.oid,
                t,
                "blocked",
                {"fence": self.fence, "reason": reason},
            )

    @_guard
    def start(self, now: Any) -> None:
        """Record that the repository is about to be changed.

        A worker that dies after this may leave records that match no package.
        """
        t = clock(now)
        with self.store.tx() as c:
            row = self.checked(c, t)
            if row["kind"] != "store":
                raise Conflict("cannot start")
            _stop_publishing(c, self.org, row)
            # ponytail: one writer per organisation, so no other product can take an
            # identifier between looking and deleting. Lock identifiers if it is slow.
            if c.execute(
                "SELECT 1 FROM operations o JOIN events e ON e.org=o.org AND e.id=o.id"
                " WHERE o.org=? AND o.id<>? AND o.kind='store' AND o.until_at>?"
                " AND e.event='started'"
                " AND json_extract(e.details, '$.fence')=o.fence LIMIT 1",
                (self.org, self.oid, t),
            ).fetchone():
                raise Conflict("another package is being written")
            self._set(c, t, "state=state", ())
            record(c, self.org, self.oid, t, "started", {"fence": self.fence})

    def _prepared(self, c, t: int, text: str) -> None:
        row = self.checked(c, t)
        if row["kind"] not in _REMOTE or row["state"] != "requested":
            raise Conflict("cannot prepare")
        if canonical(row["intent"]) != text:
            raise Conflict("intent mismatch")
        _stop_publishing(c, self.org, row)
        self._set(c, t, "state='prepared'", ())
        details = {"fence": self.fence, "intent": sha(text.encode("utf-8"))}
        record(c, self.org, self.oid, t, "prepared", details)

    def _bound(self, c, t: int, identity: str) -> None:
        row = self.checked(c, t)
        if row["kind"] not in _REMOTE or row["state"] != "prepared" or row["remote"]:
            raise Conflict("cannot bind")
        try:
            self._set(c, t, "state='bound', remote=?", (identity,))
        except sqlite3.IntegrityError as exc:
            raise Conflict("duplicate remote") from exc
        details = {"fence": self.fence, "remote": identity}
        record(c, self.org, self.oid, t, "bound", details)

    @_guard
    def prepare(self, intent: dict, now: Any) -> None:
        t, text = clock(now), canonical(intent)
        with self.store.tx() as c:
            self._prepared(c, t, text)

    @_guard
    def bind(self, identity: str, now: Any) -> None:
        t, identity = clock(now), _identity(identity)
        with self.store.tx() as c:
            self._bound(c, t, identity)

    @_guard
    def observe(self, identity: str, now: Any) -> None:
        """Take over a request that the partner made, as if it had been sent here.

        Nothing is sent, so nothing can be unknown: both records are made or neither.
        """
        t, identity = clock(now), _identity(identity)
        with self.store.tx() as c:
            self._prepared(c, t, canonical(self.checked(c, t)["intent"]))
            self._bound(c, t, identity)

    @_guard
    def finish(self, result: dict, now: Any, follow: bool = True) -> str | None:
        """Record the result and queue the next step.

        Without `follow` the next one waits until `operations.follow` asks for it.
        """
        if not isinstance(result, dict) or not result:
            raise Conflict("invalid result")
        t = clock(now)
        text = canonical(result)
        digest = sha(text.encode("utf-8"))
        with self.store.tx() as c:
            row = self.checked(c, t)
            kind = row["kind"]
            if kind in _REMOTE:
                ident = result.get(_REMOTE[kind])
                if (
                    row["state"] != "bound"
                    or not row["remote"]
                    or not isinstance(ident, str)
                    or ident != row["remote"]
                ):
                    raise Conflict("remote mismatch")
            elif row["state"] != "requested":
                raise Conflict("invalid state")
            if kind == "withdraw" and open_access(c, self.org, row["revision"]):
                raise Conflict("exchange step unreconciled")
            if kind in ("inspect", "withdraw"):
                succ, nxt = None, None
            else:
                succ = STEP[STEP.index(kind) + 1]
                nxt = intent_after({"id": self.oid, "kind": kind, "result": result})
            self._set(
                c, t, "state='confirmed', result=?, owner=NULL, until_at=NULL", (text,)
            )
            _one(
                c.execute(
                    "DELETE FROM outbox WHERE org=? AND id=?", (self.org, self.oid)
                )
            )
            record(
                c,
                self.org,
                self.oid,
                t,
                "confirmed",
                {"fence": self.fence, "resultSha256": digest},
            )
            if (
                not follow
                or succ is None
                or (succ in ACCESS and withdrawing(c, self.org, row["revision"]))
            ):
                return None
            if succ == "offer" and newest(
                c, self.org, row["revision"], succ, self.epoch
            ):
                return None  # restored: its offer was made before and still stands
            return enqueue(c, self.org, row["revision"], succ, nxt, self.epoch, t)
