# SPDX-License-Identifier: MPL-2.0
"""Durable exchange store: SQLite now, schema kept portable to PostgreSQL."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

VERSION = 1
BUSY_MS = 5000
_DIGEST = re.compile(r"[0-9a-f]{64}")
_SCOPE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MAX_DEPTH = 64
_MARKER = b"initialized\n"
_REQUIRED = {
    "revisions",
    "operations",
    "outbox",
    "events",
    "revisions_no_update",
    "revisions_no_delete",
    "events_no_update",
    "events_no_delete",
}


class Conflict(ValueError):
    pass


def _check(value: Any, depth: int = 0) -> None:
    if depth > MAX_DEPTH:
        raise Conflict("invalid value")
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise Conflict("invalid value") from None
        return
    if isinstance(value, list):
        for item in value:
            _check(item, depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise Conflict("invalid value")
            _check(key, depth + 1)
            _check(item, depth + 1)
        return
    raise Conflict("invalid value")


def canonical(value: Any) -> str:
    _check(value)
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Conflict("invalid value")
    return result


def _reject(_: str) -> Any:
    raise Conflict("invalid value")


def parse(text: str) -> Any:
    if not isinstance(text, str):
        raise Conflict("invalid value")
    try:
        value = json.loads(
            text, object_pairs_hook=_pairs, parse_float=_reject, parse_constant=_reject
        )
    except (ValueError, RecursionError) as exc:
        raise Conflict("invalid value") from exc
    if canonical(value) != text:
        raise Conflict("invalid value")
    return value


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_digest(value: str) -> str:
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        raise Conflict("invalid digest")
    return value


def scope(value: str) -> str:
    if not isinstance(value, str) or not _SCOPE.fullmatch(value):
        raise Conflict("invalid scope")
    return value


SCHEMA = (
    """CREATE TABLE revisions (
        org TEXT NOT NULL, revision TEXT NOT NULL, product TEXT NOT NULL,
        request TEXT NOT NULL, parent TEXT, pins TEXT NOT NULL,
        created INTEGER NOT NULL,
        PRIMARY KEY (org, revision),
        FOREIGN KEY (org, parent) REFERENCES revisions (org, revision))""",
    """CREATE TABLE operations (
        org TEXT NOT NULL, id TEXT NOT NULL, revision TEXT NOT NULL,
        kind TEXT NOT NULL, intent TEXT NOT NULL, epoch TEXT NOT NULL,
        state TEXT NOT NULL, fence INTEGER NOT NULL DEFAULT 0, owner TEXT,
        until_at INTEGER, remote TEXT, result TEXT,
        created INTEGER NOT NULL, updated INTEGER NOT NULL,
        PRIMARY KEY (org, id), UNIQUE (org, revision, kind),
        FOREIGN KEY (org, revision) REFERENCES revisions (org, revision))""",
    """CREATE TABLE outbox (
        org TEXT NOT NULL, id TEXT NOT NULL, due INTEGER NOT NULL,
        PRIMARY KEY (org, id),
        FOREIGN KEY (org, id) REFERENCES operations (org, id))""",
    """CREATE TABLE events (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL,
        id TEXT NOT NULL, at INTEGER NOT NULL, event TEXT NOT NULL,
        details TEXT NOT NULL,
        FOREIGN KEY (org, id) REFERENCES operations (org, id))""",
    "CREATE INDEX outbox_due ON outbox (due)",
    "CREATE INDEX events_op ON events (org, id, seq)",
    # Trigger bodies are dialect-specific; PostgreSQL uses equivalent functions.
    """CREATE TRIGGER revisions_no_update BEFORE UPDATE ON revisions
        BEGIN SELECT RAISE(ABORT, 'append-only'); END""",
    """CREATE TRIGGER revisions_no_delete BEFORE DELETE ON revisions
        BEGIN SELECT RAISE(ABORT, 'append-only'); END""",
    """CREATE TRIGGER events_no_update BEFORE UPDATE ON events
        BEGIN SELECT RAISE(ABORT, 'append-only'); END""",
    """CREATE TRIGGER events_no_delete BEFORE DELETE ON events
        BEGIN SELECT RAISE(ABORT, 'append-only'); END""",
)


def _private_file(path: Path, create: bool) -> None:
    # Never open/close an existing file: closing any fd drops this process's
    # POSIX (SQLite WAL/SHM) locks held by other connections/threads.
    if create:
        try:
            fd = os.open(
                path,
                os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
            )
        except FileExistsError:
            pass
        else:
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            dfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
    info = os.lstat(path)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
        or info.st_nlink != 1
    ):
        raise PermissionError("unsafe database file")


class Store:
    def __init__(self, directory: Path) -> None:
        directory = Path(directory)
        if not directory.is_absolute() or os.path.realpath(directory) != str(directory):
            raise ValueError("directory must be absolute and canonical")
        info = os.lstat(directory)
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
        ):
            raise PermissionError("directory must be owner-only")
        self.path = directory / "exchange.db"
        self._uri = f"file:{quote(str(self.path))}?mode=rw"
        self._lock = directory / "exchange.lock"
        self._start(self._lock)

    def _open_lock(self) -> int:
        # Fresh open file description per caller: flock() locks belong to the
        # description, so threads and nested tx() each hold independent locks
        # (no in-place SH->EX conversions). Closing it never touches SQLite's
        # POSIX locks, which live on the database files, not this file.
        fd = os.open(self._lock, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            linfo = os.fstat(fd)
            if (
                not stat.S_ISREG(linfo.st_mode)
                or linfo.st_uid != os.geteuid()
                or linfo.st_mode & 0o077
                or linfo.st_nlink != 1
            ):
                raise PermissionError("unsafe lock file")
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _start(self, lock: Path) -> None:
        _private_file(lock, create=True)
        fd = self._open_lock()
        try:
            # Exclusive: no tx() (which holds LOCK_SH through conn.close) is
            # active, so no SQLite connection is mid-way creating sidecars.
            fcntl.flock(fd, fcntl.LOCK_EX)
            data = os.pread(fd, len(_MARKER) + 1, 0)
            if data not in (b"", _MARKER):
                raise sqlite3.DatabaseError("corrupt init marker")
            marked = data == _MARKER
            try:
                fresh = os.lstat(self.path).st_size == 0
            except FileNotFoundError:
                fresh = True
            if fresh and marked:
                raise sqlite3.DatabaseError("database missing or truncated")
            _private_file(self.path, create=not marked)
            for suffix in ("-wal", "-shm", "-journal"):
                try:
                    _private_file(Path(f"{self.path}{suffix}"), create=False)
                except FileNotFoundError:
                    pass  # benign: another process checkpointed and closed
            conn = self._connect()
            try:
                if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("database failed integrity check")
                if (
                    conn.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower()
                    != "wal"
                ):
                    raise sqlite3.DatabaseError("WAL unavailable")
                self._migrate(conn, not marked)
            finally:
                conn.close()
            if not marked:
                marker = _MARKER
                if os.pwrite(fd, marker, 0) != len(marker):
                    raise OSError("short write")
                os.fsync(fd)
        finally:
            os.close(fd)

    def _migrate(self, conn: sqlite3.Connection, initial: bool) -> None:
        conn.execute("BEGIN IMMEDIATE")
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                if not initial:
                    raise sqlite3.DatabaseError("database lost after initialization")
                if conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                    raise sqlite3.DatabaseError("unversioned database is not empty")
                for statement in SCHEMA:
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version={VERSION}")
            elif version == VERSION:
                names = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type IN ('table','trigger')"
                    )
                }
                if not _REQUIRED <= names:
                    raise sqlite3.DatabaseError("schema incomplete")
            else:
                raise sqlite3.DatabaseError(f"unsupported schema version {version}")
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self._uri, uri=True, isolation_level=None, timeout=BUSY_MS / 1000
        )
        try:
            conn.row_factory = sqlite3.Row
            conn.execute(f"PRAGMA busy_timeout = {int(BUSY_MS)}")
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA trusted_schema = OFF")
            conn.execute("PRAGMA synchronous = FULL")
        except BaseException:
            conn.close()
            raise
        return conn

    @contextmanager
    def tx(self, write: bool = True):
        # Shared lock for the whole tx including conn.close(): excludes a
        # concurrent Store() init (LOCK_EX) from inspecting sidecars while
        # SQLite manages them. Nested tx() take another independent LOCK_SH,
        # which never conflicts, so nesting cannot deadlock.
        fd = self._open_lock()
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
            if os.pread(fd, len(_MARKER) + 1, 0) != _MARKER:
                raise sqlite3.DatabaseError("store not initialized")
            conn = self._connect()
            try:
                conn.execute(f"PRAGMA query_only = {'OFF' if write else 'ON'}")
                conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                try:
                    yield conn
                except BaseException:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
                else:
                    conn.execute("COMMIT")
            finally:
                conn.close()
        finally:
            os.close(fd)  # releases LOCK_SH after the connection is closed
