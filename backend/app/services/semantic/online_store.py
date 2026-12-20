# SPDX-License-Identifier: MPL-2.0
"""Transactional per-org/provider private paid-lookup state (sqlite)."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .online_config import Config, OnlineError

_DB = "online.sqlite3"
_SIDECARS = ("-journal", "-wal", "-shm")
_MAX_ENTRIES = 512
_MAX_BYTES = 256 * 1024
_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS budget(scope TEXT PRIMARY KEY, day INTEGER"
    " NOT NULL, dcount INTEGER NOT NULL, minute INTEGER NOT NULL,"
    " mcount INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, fp TEXT NOT NULL,"
    " expires INTEGER NOT NULL, stored INTEGER NOT NULL, digest TEXT NOT NULL,"
    " body BLOB NOT NULL)",
    "CREATE TABLE IF NOT EXISTS switch_log(seq INTEGER PRIMARY KEY AUTOINCREMENT,"
    " at INTEGER NOT NULL CHECK(typeof(at)='integer' AND at>=0),"
    " uid INTEGER NOT NULL CHECK(typeof(uid)='integer' AND uid>=0),"
    " enabled INTEGER NOT NULL CHECK(typeof(enabled)='integer' AND enabled IN (0,1)),"
    " action TEXT NOT NULL CHECK(action IN ('enable','disable','purge')),"
    " CHECK(action='purge' OR enabled=(action='enable')))",
    "CREATE TRIGGER IF NOT EXISTS switch_log_no_update BEFORE UPDATE ON switch_log"
    " BEGIN SELECT RAISE(ABORT, 'append-only'); END",
    "CREATE TRIGGER IF NOT EXISTS switch_log_no_delete BEFORE DELETE ON switch_log"
    " BEGIN SELECT RAISE(ABORT, 'append-only'); END",
)


def _private(st: os.stat_result, isdir: bool) -> None:
    kind = stat.S_ISDIR if isdir else stat.S_ISREG
    if (
        not kind(st.st_mode)
        or stat.S_IMODE(st.st_mode) & 0o077
        or st.st_uid != os.getuid()
        or (not isdir and st.st_nlink != 1)
    ):
        raise OnlineError("unavailable")


def _check(directory: Path) -> Path:
    directory = Path(directory)
    if not directory.is_absolute():
        raise OnlineError("unavailable")
    try:
        _private(os.lstat(directory), True)
        for suffix in _SIDECARS:
            try:
                _private(os.lstat(directory / (_DB + suffix)), False)
            except FileNotFoundError:
                pass
        db = directory / _DB
        try:
            _private(os.lstat(db), False)
        except FileNotFoundError:
            # Never open/close the live db: closing drops POSIX record locks.
            tmp = directory / ("." + _DB + "." + os.urandom(8).hex())
            fd = os.open(
                tmp,
                os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
            )
            try:
                try:
                    _private(os.fstat(fd), False)
                finally:
                    os.close(fd)
                try:
                    os.link(tmp, db, follow_symlinks=False)
                except FileExistsError:
                    pass
            finally:
                os.unlink(tmp)
            _private(os.lstat(db), False)
    except OSError:
        raise OnlineError("unavailable") from None
    return db


@contextmanager
def _lock(directory: Path) -> Iterator[None]:
    try:
        import fcntl  # POSIX only; never imported at module level
    except ImportError:
        raise OnlineError("unavailable") from None
    directory = Path(directory)
    if not directory.is_absolute():
        raise OnlineError("unavailable")
    try:
        _private(os.lstat(directory), True)
        fd = os.open(
            directory / ".online.lock",
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
            0o600,
        )
    except OSError:
        raise OnlineError("unavailable") from None
    try:
        try:
            _private(os.fstat(fd), False)
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError:
            raise OnlineError("unavailable") from None
        yield
    finally:
        os.close(fd)


@contextmanager
def _tx(directory: Path) -> Iterator[sqlite3.Connection]:
    with _lock(directory):
        with _tx_unlocked(directory) as conn:
            yield conn


@contextmanager
def _tx_unlocked(directory: Path) -> Iterator[sqlite3.Connection]:
    db = _check(directory)
    try:
        conn = sqlite3.connect(str(db), isolation_level=None, timeout=10.0)
    except sqlite3.Error:
        raise OnlineError("unavailable") from None
    try:
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("PRAGMA secure_delete=ON")
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.Error:
            raise OnlineError("unavailable") from None
        try:
            for ddl in _SCHEMA:
                conn.execute(ddl)
            yield conn
            conn.execute("COMMIT")
        except BaseException as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            if isinstance(exc, sqlite3.Error):
                raise OnlineError("unavailable") from None
            raise
        # Re-verify sidecars after the transaction completed.
        _check(directory)
    finally:
        conn.close()


def _scope(cfg: Config) -> str:
    return hashlib.sha256(f"{cfg.org}\0{cfg.provider}".encode("utf-8")).hexdigest()


def _key(cfg: Config, identifier: str) -> str:
    return hashlib.sha256(
        f"{cfg.org}\0{cfg.provider}\0{identifier}".encode("utf-8")
    ).hexdigest()


def _counts(conn: sqlite3.Connection, cfg: Config, now: int) -> tuple[int, int]:
    row = conn.execute(
        "SELECT day, dcount, minute, mcount FROM budget WHERE scope=?",
        (_scope(cfg),),
    ).fetchone()
    day, minute = now // 86400, now // 60
    if row is None:
        return 0, 0
    if row[0] > day or row[2] > minute:
        raise OnlineError("unavailable")
    d = row[1] if row[0] == day else 0
    m = row[3] if row[2] == minute else 0
    return d, m


def _valid_rights(cfg: Config, now: int) -> bool:
    return (
        isinstance(now, int)
        and not isinstance(now, bool)
        and now < int(cfg.rights_until)
    )


def _int(v: object, lo: int = 0) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= lo


def _row(r: tuple | None) -> dict:
    if (
        r is None
        or len(r) != 5
        or not _int(r[0], 1)
        or not _int(r[1])
        or not _int(r[2])
        or not _int(r[3])
        or r[3] not in (0, 1)
        or r[4] not in ("enable", "disable", "purge")
    ):
        raise OnlineError("unavailable")
    return {
        "seq": r[0],
        "at": r[1],
        "uid": r[2],
        "enabled": r[3] == 1,
        "action": r[4],
    }


def _state(conn: sqlite3.Connection) -> tuple[bool, int, int | None]:
    r = conn.execute(
        "SELECT seq, at, uid, enabled, action FROM switch_log ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    if r is None:
        return True, 0, None
    e = _row(r)
    return e["enabled"], e["seq"], e["at"]


def _fence(conn: sqlite3.Connection, generation: int | None) -> bool:
    if generation is not None and not _int(generation):
        return False
    enabled, gen, _ = _state(conn)
    return enabled and (generation is None or generation == gen)


def reserve(
    cfg: Config, identifier: str, now: int, *, generation: int | None = None
) -> bytes | None:
    """Return cached raw bytes, or spend one unit before an upstream call."""
    if not isinstance(identifier, str) or not _valid_rights(cfg, now):
        raise OnlineError("unavailable")
    with _tx(cfg.directory) as conn:
        if not _fence(conn, generation):
            raise OnlineError("disabled")
        conn.execute(
            "DELETE FROM cache WHERE expires<=? OR fp<>? OR stored>?",
            (now, cfg.fingerprint, now),
        )
        if cfg.cache_seconds > 0:
            row = conn.execute(
                "SELECT digest, body FROM cache WHERE key=? AND fp=? AND expires>?",
                (_key(cfg, identifier), cfg.fingerprint, now),
            ).fetchone()
            if row is not None:
                body = bytes(row[1])
                if hashlib.sha256(body).hexdigest() == row[0]:
                    return body
                conn.execute("DELETE FROM cache WHERE key=?", (_key(cfg, identifier),))
        d, m = _counts(conn, cfg, now)
        if d >= cfg.daily_limit or m >= cfg.minute_limit:
            raise OnlineError("budget")
        conn.execute(
            "INSERT OR REPLACE INTO budget(scope, day, dcount, minute, mcount)"
            " VALUES(?,?,?,?,?)",
            (_scope(cfg), now // 86400, d + 1, now // 60, m + 1),
        )
    return None


def finish(
    cfg: Config,
    identifier: str,
    raw: bytes,
    now: int,
    *,
    generation: int | None = None,
) -> None:
    """Store a validated, authorised record; caller must validate first."""
    if (
        not isinstance(raw, (bytes, bytearray))
        or not isinstance(identifier, str)
        or cfg.cache_seconds <= 0
        or not _valid_rights(cfg, now)
        or len(raw) > _MAX_BYTES
    ):
        return
    body = bytes(raw)
    expires = min(now + int(cfg.cache_seconds), int(cfg.rights_until))
    with _tx(cfg.directory) as conn:
        if not _fence(conn, generation):
            return
        conn.execute(
            "DELETE FROM cache WHERE expires<=? OR fp<>? OR stored>?",
            (now, cfg.fingerprint, now),
        )
        conn.execute(
            "INSERT OR REPLACE INTO cache(key, fp, expires, stored, digest,"
            " body) VALUES(?,?,?,?,?,?)",
            (
                _key(cfg, identifier),
                cfg.fingerprint,
                expires,
                now,
                hashlib.sha256(body).hexdigest(),
                body,
            ),
        )
        conn.execute(
            "DELETE FROM cache WHERE key NOT IN (SELECT key FROM cache"
            " ORDER BY stored DESC, key LIMIT ?)",
            (_MAX_ENTRIES,),
        )


def status(cfg: Config, now: int) -> dict:
    """Operator-admin status; exposes counts only, never identifiers."""
    if isinstance(now, bool) or not isinstance(now, int):
        raise OnlineError("unavailable")
    with _tx(cfg.directory) as conn:
        if not _fence(conn, None):
            raise OnlineError("disabled")
        cached = 0
        if cfg.cache_seconds > 0 and _valid_rights(cfg, now):
            cached = conn.execute(
                "SELECT COUNT(*) FROM cache WHERE fp=? AND expires>?",
                (cfg.fingerprint, now),
            ).fetchone()[0]
        d, m = _counts(conn, cfg, now)
    return {
        "cachedCount": int(cached),
        "remainingDaily": max(0, int(cfg.daily_limit) - d),
        "remainingMinute": max(0, int(cfg.minute_limit) - m),
    }


def purge(directory: Path) -> None:
    """Clear cache and advance generation atomically; flag preserved."""
    with _tx(Path(directory)) as conn:
        enabled, _, last = _state(conn)
        now = int(time.time())
        conn.execute(
            "INSERT INTO switch_log (at, uid, enabled, action)"
            " VALUES (?, ?, ?, 'purge')",
            (now if last is None else max(last, now), os.getuid(), 1 if enabled else 0),
        )
        conn.execute("DELETE FROM cache")


def generation(directory: Path) -> int:
    if not isinstance(directory, Path):
        raise OnlineError("unavailable")
    with _tx(directory) as conn:
        enabled, seq, _ = _state(conn)
        if not enabled:
            raise OnlineError("disabled")
        return seq


def switch(directory: Path, enabled: bool, now: int) -> int:
    if (
        not isinstance(directory, Path)
        or not isinstance(enabled, bool)
        or not _int(now)
    ):
        raise OnlineError("unavailable")
    with _tx(directory) as conn:
        _, _, last = _state(conn)
        if enabled:
            if last is not None and now < last:
                raise OnlineError("unavailable")
            at = now
        else:
            # Disabling must always succeed, even if the clock stepped back.
            at = now if last is None else max(last, now)
        cur = conn.execute(
            "INSERT INTO switch_log (at, uid, enabled, action) VALUES (?, ?, ?, ?)",
            (at, os.getuid(), 1 if enabled else 0, "enable" if enabled else "disable"),
        )
        if not enabled:
            conn.execute("DELETE FROM cache")
        seq = cur.lastrowid
        if not _int(seq, 1):
            raise OnlineError("unavailable")
        return seq


def audit(directory: Path) -> list[dict]:
    if not isinstance(directory, Path):
        raise OnlineError("unavailable")
    with _tx(directory) as conn:
        rows = conn.execute(
            "SELECT seq, at, uid, enabled, action FROM switch_log"
            " ORDER BY seq DESC LIMIT 100"
        ).fetchall()
    return [_row(r) for r in rows]
