# SPDX-License-Identifier: MPL-2.0
"""Transactional per-org/provider private paid-lookup state (sqlite)."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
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


def reserve(cfg: Config, identifier: str, now: int) -> bytes | None:
    """Return cached raw bytes, or spend one unit before an upstream call."""
    if not isinstance(identifier, str) or not _valid_rights(cfg, now):
        raise OnlineError("unavailable")
    with _tx(cfg.directory) as conn:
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


def finish(cfg: Config, identifier: str, raw: bytes, now: int) -> None:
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
    """Clear cached records on explicit revocation; budget counters persist."""
    with _tx(Path(directory)) as conn:
        conn.execute("DELETE FROM cache")
