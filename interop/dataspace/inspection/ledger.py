# SPDX-License-Identifier: MPL-2.0
"""Isolated receipt ledger: durable outbox/inbox over stdlib SQLite. No network."""

import fcntl
import hashlib
import os
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path

from .claims import require, digest, parse
from .signature import genuine, verify

MAX_RAW = 64 * 1024
MOST = 100  # receipts that arrived and are not accepted yet
_SCHEMA = """CREATE TABLE IF NOT EXISTS r(
 rid TEXT PRIMARY KEY, op TEXT NOT NULL UNIQUE, tid TEXT NOT NULL UNIQUE,
 dg TEXT NOT NULL, raw BLOB NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('pending','acked')))"""


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _private_dir(p: Path) -> Path:
    p = Path(os.path.abspath(p))
    try:
        os.mkdir(p, 0o700)
    except FileExistsError:
        pass
    st = os.lstat(p)
    require(stat.S_ISDIR(st.st_mode), "dir-not-directory")
    require(st.st_uid == os.geteuid(), "dir-owner")
    require(stat.S_IMODE(st.st_mode) == 0o700, "dir-mode")
    return p


def _safe_file(p) -> None:
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        return  # SQLite removes its side files whenever a last user closes
    if st.st_nlink == 0:
        return  # and this one is being removed right now: no name leads to it any more
    require(
        stat.S_ISREG(st.st_mode)
        and st.st_uid == os.geteuid()
        and st.st_nlink == 1
        and stat.S_IMODE(st.st_mode) & 0o077 == 0,
        "db-unsafe",
    )


class Ledger:
    def __init__(self, directory: Path):
        self.dir = _private_dir(Path(directory))
        self.db = self.dir / "ledger.sqlite3"
        # One process at a time: SQLite does not wait while another one sets up the file.
        held = os.open(self.dir, os.O_RDONLY)
        try:
            fcntl.flock(held, fcntl.LOCK_EX)
            if not os.path.lexists(self.db):
                flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW
                os.close(os.open(self.db, flags, 0o600))
            with self._tx() as c:
                c.execute(_SCHEMA)
        finally:
            os.close(held)

    def _check(self) -> None:
        require(_private_dir(self.dir) == self.dir, "dir-moved")
        require(os.path.lexists(self.db), "db-missing")
        for s in ("", "-wal", "-shm", "-journal"):
            _safe_file(str(self.db) + s)

    @contextmanager
    def _tx(self):
        self._check()
        c = sqlite3.connect(self.db, isolation_level=None, timeout=10)
        try:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=FULL")
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise
        finally:
            c.close()

    def put(
        self,
        raw: bytes,
        expected: dict,
        pem: bytes,
        *,
        trusted: str,
        forbidden: set,
        now: int,
        renew: bool = False,
    ) -> str:
        """Record a verified receipt once per inspection.

        `renew` lets a sender replace its own expired receipt that nobody
        acknowledged. The caller must first have checked that the other side does
        not hold the old one.
        """
        require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_RAW, "raw-size")
        dg = _sha(raw)
        body = verify(
            raw, expected, pem, trusted=trusted, forbidden=set(forbidden), now=now
        )
        return self._keep(raw, dg, body, now, renew)

    def take(self, raw: bytes, pem: bytes, *, trusted: str, forbidden, now: int) -> str:
        """Keep a receipt that arrived, before anybody compared it with own records.

        It was fresh when it came first. The same bytes again change nothing. Whoever
        holds the key can sign as many as they like, so only `MOST` may wait here.
        """
        require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_RAW, "raw-size")
        dg = _sha(raw)
        with self._tx() as c:
            row = c.execute(
                "SELECT rid FROM r WHERE dg=? AND raw=?", (dg, raw)
            ).fetchone()
        if row:
            return row[0]
        trust = dict(trusted=trusted, forbidden=set(forbidden))
        return self._keep(
            raw, dg, genuine(raw, pem, **trust, now=now), now, False, MOST
        )

    def _keep(self, raw, dg, body, now, renew, most=None) -> str:
        with self._tx() as c:
            row = c.execute(
                "SELECT rid FROM r WHERE dg=? AND raw=?", (dg, raw)
            ).fetchone()
            if row:  # verified exact duplicate: idempotent
                require(row[0] == body["receiptId"], "conflict")
                return row[0]
            rid, op = body["receiptId"], body["operationId"]
            tr = body["binding"]["transfer"]
            tid = (
                tr.get("transferId")
                if isinstance(tr.get("transferId"), str)
                else digest(tr)
            )
            hits = c.execute(
                "SELECT rid, op, tid, raw, state FROM r WHERE rid=? OR op=? OR tid=?",
                (rid, op, tid),
            ).fetchall()
            if renew and len(hits) == 1 and hits[0][:3] == (rid, op, tid):
                old = parse(bytes(hits[0][3]))["body"]["expiresAt"]
                require(hits[0][4] == "pending" and old <= now, "conflict")
                c.execute("UPDATE r SET dg=?, raw=? WHERE rid=?", (dg, raw, rid))
                return rid
            require(not hits, "conflict")
            if most is not None:
                n = c.execute("SELECT COUNT(*) FROM r WHERE state='pending'")
                require(n.fetchone()[0] < most, "full")
            c.execute(
                "INSERT INTO r VALUES(?,?,?,?,?,'pending')", (rid, op, tid, dg, raw)
            )
            return rid

    def get(self, rid: str):
        with self._tx() as c:
            row = c.execute("SELECT dg, raw FROM r WHERE rid=?", (rid,)).fetchone()
        if row is None:
            return None
        raw = bytes(row[1])
        require(_sha(raw) == row[0], "corrupt")
        return raw

    def find(self, op: str):
        """The receipt already recorded for one inspection, if any."""
        with self._tx() as c:
            row = c.execute("SELECT rid FROM r WHERE op=?", (op,)).fetchone()
        return None if row is None else self.get(row[0])

    def waiting(self) -> list[bytes]:
        """Receipts that nobody has accepted yet."""
        with self._tx() as c:
            rows = c.execute(
                "SELECT rid FROM r WHERE state='pending' ORDER BY rid"
            ).fetchall()
        return [self.get(r[0]) for r in rows]

    def about(self, revision: str) -> list[bytes]:
        """Every receipt for one revision."""
        # ponytail: reads all of them. Add a column when there are thousands.
        with self._tx() as c:
            rows = c.execute("SELECT rid FROM r ORDER BY rid").fetchall()
        found = [self.get(r[0]) for r in rows]
        return [
            raw
            for raw in found
            if parse(raw)["body"]["binding"]["pins"]["revision"] == revision
        ]

    def accept(self, rid: str, raw: bytes) -> None:
        """Mark a receipt as final: own records agree, or the other side has it."""
        self._ack(rid, raw)

    def marked(self, rid: str) -> bool:
        with self._tx() as c:
            row = c.execute("SELECT state FROM r WHERE rid=?", (rid,)).fetchone()
        return bool(row) and row[0] == "acked"

    def _ack(self, rid: str, observed: bytes) -> None:
        with self._tx() as c:
            row = c.execute("SELECT dg, raw FROM r WHERE rid=?", (rid,)).fetchone()
            require(row is not None, "unknown")
            require(
                bytes(row[1]) == observed and _sha(observed) == row[0], "ack-mismatch"
            )
            c.execute("UPDATE r SET state='acked' WHERE rid=?", (rid,))

    def count(self) -> int:
        with self._tx() as c:
            return c.execute("SELECT COUNT(*) FROM r").fetchone()[0]


def deliver(
    outbox: Ledger,
    inbox: Ledger,
    rid: str,
    expected: dict,
    pem: bytes,
    *,
    trusted: str,
    forbidden: set,
    now: int,
    drop_ack: bool = False,
) -> str:
    require(os.path.realpath(outbox.dir) != os.path.realpath(inbox.dir), "same-side")
    outbox._check()
    inbox._check()
    for a, b in ((outbox.dir, inbox.dir), (outbox.db, inbox.db)):
        sa, sb = os.stat(a), os.stat(b)
        require((sa.st_dev, sa.st_ino) != (sb.st_dev, sb.st_ino), "same-side")
    raw = outbox.get(rid)
    require(raw is not None, "unknown")
    # always verify signature, linkage, freshness, signer; expired -> no ack
    body = verify(
        raw, expected, pem, trusted=trusted, forbidden=set(forbidden), now=now
    )
    require(body["receiptId"] == rid, "receipt-id")
    seen = inbox.get(rid)
    if seen is not None:  # after timeout / replay: adopt only identical digest
        require(_sha(seen) == _sha(raw) and seen == raw, "diverged")
        if not outbox.marked(rid):
            outbox._ack(rid, seen)
        return rid
    # proven absence: identical resend (verify enforces freshness)
    got = inbox.put(raw, expected, pem, trusted=trusted, forbidden=forbidden, now=now)
    require(got == rid, "receipt-id")
    if drop_ack:
        raise TimeoutError("ack lost after commit")
    obs = inbox.get(got)
    require(obs == raw, "ack-mismatch")
    outbox._ack(rid, obs)
    return rid
