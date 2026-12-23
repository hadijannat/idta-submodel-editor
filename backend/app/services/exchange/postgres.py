# SPDX-License-Identifier: MPL-2.0
"""The exchange store on PostgreSQL, for the same callers as `store.Store`.

They were written for one writer at a time and for reads of one moment, so both hold
here too. Errors arrive as the `sqlite3` classes the callers know: a lost connection
must stay "try again later" and never turn into a final refusal.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import ssl
import stat
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Any, ClassVar, Iterator

from . import store
from .proposals import _SCHEMA as PROPOSALS

try:
    from pg8000 import dbapi, exceptions
except ImportError:  # only needed with this store
    dbapi = exceptions = None

VERSION = 1
_NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
_ROLE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,62}")
TIMEOUT = 30
# Any number that nothing else in this database uses for an advisory lock.
_WRITER = 0x1D7A_5D4D
_LOCK = f"SELECT pg_advisory_xact_lock({_WRITER}, hashtext(?))"
_KEYS = {"host", "port", "database", "user", "password", "ca"}
# Rows are only ever added here. The service has no right to do anything else.
_APPEND = ("revisions", "events", "epochs", "proposal_events")
# Lost connections, shutdowns, full servers, lock and serialization failures. Also a
# refused sign-in, a missing database and a standby that only reads (it answers 0A000
# to a writing transaction, and nothing here uses an unsupported feature otherwise):
# an operator can change all of them, and then the next try succeeds.
_BUSY = re.compile(
    r"08...|57P0.|53...|55P03|40001|40P01|25P0[34]|57014|28...|3D000|25006|0A000"
)


def _translated() -> list[str]:
    """The SQLite schema, so that there is one definition of every table."""
    out = []
    for statement in (*store.SCHEMA, *PROPOSALS):
        if statement.startswith("CREATE TRIGGER"):
            continue
        s = statement.replace(
            "INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY"
        )
        s = re.sub(r"\bINTEGER\b", "BIGINT", s)
        # Orders and compares by bytes on every server, as SQLite does.
        out.append(re.sub(r"\bTEXT\b", 'TEXT COLLATE "C"', s))
    out.append(
        "CREATE FUNCTION append_only() RETURNS trigger LANGUAGE plpgsql AS"
        " $$ BEGIN RAISE EXCEPTION 'append-only'; END $$"
    )
    for table in _APPEND:
        out.append(
            f"CREATE TRIGGER {table}_append BEFORE UPDATE OR DELETE OR TRUNCATE"
            f" ON {table} FOR EACH STATEMENT EXECUTE FUNCTION append_only()"
        )
    out.append(
        "CREATE TABLE store_version (version BIGINT NOT NULL, state TEXT NOT NULL)"
    )
    return out


# Everything that decides what the tables accept, in a form that can be compared.
_STATE = """
SELECT string_agg(line, chr(10) ORDER BY line COLLATE "C") FROM (
  SELECT 'column ' || table_name::text || ' ' || column_name::text || ' ' || data_type::text || ' '
    || is_nullable::text || ' ' || coalesce(collation_name::text, '') AS line
    FROM information_schema.columns WHERE table_schema = current_schema()
  UNION ALL SELECT 'constraint ' || conrelid::regclass::text || ' '
    || pg_get_constraintdef(oid) || ' ' || convalidated::text
    FROM pg_constraint WHERE connamespace = current_schema()::regnamespace
  UNION ALL SELECT 'index ' || replace(indexdef, schemaname || '.', '')
    FROM pg_indexes WHERE schemaname = current_schema()
  UNION ALL SELECT 'trigger ' || tgname::text || ' ' || tgtype::text || ' ' || tgenabled::text || ' '
    || tgrelid::regclass::text || ' ' || tgfoid::regproc::text
    FROM pg_trigger JOIN pg_class ON pg_class.oid = tgrelid
    WHERE NOT tgisinternal AND relnamespace = current_schema()::regnamespace
  UNION ALL SELECT 'default ' || adrelid::regclass::text || ' ' || adnum::text || ' '
    || pg_get_expr(adbin, adrelid)
    FROM pg_attrdef JOIN pg_class ON pg_class.oid = adrelid
    WHERE relnamespace = current_schema()::regnamespace
  UNION ALL SELECT 'table ' || relname::text || ' ' || relkind::text || ' ' || relpersistence::text
    || ' ' || relrowsecurity::text || ' ' || relforcerowsecurity::text
    FROM pg_class WHERE relnamespace = current_schema()::regnamespace
  UNION ALL SELECT 'rule ' || ev_class::regclass::text || ' ' || rulename::text
    FROM pg_rewrite JOIN pg_class ON pg_class.oid = ev_class
    WHERE relnamespace = current_schema()::regnamespace
  UNION ALL SELECT 'function ' || proname::text || ' ' || prosrc
    FROM pg_proc WHERE pronamespace = current_schema()::regnamespace
) AS lines"""


def _allowed(table: str) -> str:
    """What the service may do with a table. It never changes or removes history."""
    if table in _APPEND:
        return "SELECT, INSERT"
    more = {"operations": ", INSERT, UPDATE", "outbox": ", INSERT, UPDATE, DELETE"}
    return "SELECT" + more.get(table, "")


# Whether this role, or one it can take on, could change the past or the tables.
_TOO_MUCH = " OR ".join(
    ["has_schema_privilege(r.oid, current_schema(), 'CREATE')"]
    + [
        f"has_any_column_privilege(r.oid, '{table}', 'UPDATE')"
        for table in (*_APPEND, "store_version")
    ]
    + [
        f"has_table_privilege(r.oid, '{table}', '{right}')"
        for table in (*_APPEND, "operations", "store_version")
        for right in ("DELETE", "TRUNCATE", "TRIGGER")
    ]
)
_TOO_MUCH = (
    "SELECT EXISTS (SELECT 1 FROM pg_roles r"
    f" WHERE pg_has_role(?::name, r.oid, 'MEMBER') AND ({_TOO_MUCH}))"
)


class Row(tuple):
    """A row that also answers to column names, as `sqlite3.Row` does."""

    names: tuple[str, ...]

    def __new__(cls, values, names):
        row = super().__new__(cls, values)
        row.names = names
        return row

    def __getitem__(self, key):
        return super().__getitem__(
            self.names.index(key) if isinstance(key, str) else key
        )

    def keys(self) -> list[str]:
        return list(self.names)


def _translate(sql: str) -> str:
    def path(m: re.Match) -> str:
        found = f"({m[1]}::json #>> '{{{m[2].replace('.', ',')}}}')"
        return f"{found}::bigint" if m[2] == "fence" else found

    sql = re.sub(r"json_extract\(([\w.]+), '\$\.([\w.]+)'\)", path, sql)
    # The start of a recursion must sort like the column that continues it.
    sql = sql.replace("(SELECT ? UNION", '(SELECT ?::text COLLATE "C" UNION')
    return sql.replace("%", "%%").replace("?", "%s")


def _fault(exc: Exception) -> Exception:
    details = exc.args[0] if exc.args and isinstance(exc.args[0], dict) else {}
    code = str(details.get("C", ""))
    if code.startswith("23"):
        return sqlite3.IntegrityError(details.get("n") or "constraint")
    if code == "P0001":  # raised by `append_only`, the only function here
        return sqlite3.IntegrityError("append-only")
    # The message may repeat stored values, so only its code is passed on.
    fault = sqlite3.OperationalError(f"database error {code or type(exc).__name__}")
    if not code or _BUSY.fullmatch(code):
        fault.sqlite_errorcode = sqlite3.SQLITE_BUSY
    return fault


class Connection:
    """The few methods the callers use."""

    def __init__(self, raw) -> None:
        self._raw = raw

    def execute(self, sql: str, values: Any = ()) -> "Result":
        cursor = self._raw.cursor()
        try:
            cursor.execute(_translate(sql), tuple(values))
            return Result(cursor)
        except (exceptions.Error, OSError) as exc:
            raise _fault(exc) from None


class Result:
    def __init__(self, cursor) -> None:
        self.rowcount = cursor.rowcount
        names = tuple(d[0] for d in cursor.description or ())
        self._rows = [Row(r, names) for r in cursor.fetchall()] if names else []

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self) -> list[Row]:
        rows, self._rows = self._rows, []
        return rows

    def __iter__(self) -> Iterator[Row]:
        return iter(self.fetchall())


def settings(path: Path) -> dict:
    """Where the database is and how to sign in, from a private file.

    It is read again for every connection, so a new password needs no restart.
    """
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid not in (0, os.geteuid())
            or info.st_mode & 0o077
        ):
            raise PermissionError("database settings must be private")
        raw = os.read(fd, 65536)
    finally:
        os.close(fd)
    try:
        found = json.loads(raw)
        ok = set(found) <= _KEYS and {"host", "database", "user", "password"} <= set(
            found
        )
        ok = ok and all(
            v and isinstance(v, str) for k, v in found.items() if k != "port"
        )
    except (ValueError, TypeError):
        ok = False
    if not ok:
        raise ValueError("invalid database settings")
    return found


def _open(path: Path):
    s = settings(path)
    local = s["host"] in ("127.0.0.1", "::1", "localhost")
    if not local and "ca" not in s:
        raise ValueError("a database on another host needs a CA file")
    try:
        return dbapi.connect(
            s["user"],
            host=s["host"],
            port=int(s.get("port", 5432)),
            database=s["database"],
            password=s["password"],
            timeout=TIMEOUT,
            ssl_context=ssl.create_default_context(cafile=s["ca"])
            if "ca" in s
            else None,
            application_name="idta-exchange",
        )
    except (exceptions.Error, OSError) as exc:
        raise _fault(exc) from None


def _namespace(name: str) -> str:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError("invalid namespace")
    return name


def prepare(path: Path, namespace: str, service: str) -> str:
    """Create or check the tables, with the rights of the database's administrator.

    `service` is the role of the running service. It may add history, not change it.
    Repeat this after a new major version of PostgreSQL, which may describe the same
    tables in other words.
    """
    namespace = _namespace(namespace)
    if not _ROLE.fullmatch(service):
        raise ValueError("invalid name of the service role")
    role = f'"{service}"'
    raw = _open(path)
    try:
        c = Connection(raw)
        c.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        c.execute(_LOCK, (namespace,))
        # Also true for a superuser.
        owner = "SELECT pg_has_role(?::name, current_user, 'MEMBER')"
        if c.execute(owner, (service,)).fetchone()[0]:
            raise ValueError("the service needs a role without the owner's rights")
        # What these tables look like on this server. Rolled back with `trial`.
        c.execute("SAVEPOINT trial")
        c.execute(f"CREATE SCHEMA {namespace}_trial")
        c.execute(f"SET LOCAL search_path = {namespace}_trial")
        for statement in _translated():
            c.execute(statement)
        want = c.execute(_STATE).fetchone()[0]
        c.execute("ROLLBACK TO SAVEPOINT trial")
        known = c.execute(
            "SELECT 1 FROM pg_namespace WHERE nspname=?", (namespace,)
        ).fetchone()
        if known is None:
            c.execute(f"CREATE SCHEMA {namespace}")
        c.execute(f"SET LOCAL search_path = {namespace}")
        if known is None:
            for statement in _translated():
                c.execute(statement)
            c.execute("INSERT INTO store_version VALUES (?,?)", (VERSION, want))
        found, wanted = (
            Counter(s.split("\n")) for s in (c.execute(_STATE).fetchone()[0], want)
        )
        if found != wanted:
            differ = sorted((found - wanted) + (wanted - found))
            raise sqlite3.DatabaseError("schema mismatch: " + " | ".join(differ[:5]))
        versions = c.execute("SELECT version FROM store_version").fetchall()
        if [tuple(r) for r in versions] != [(VERSION,)]:
            raise sqlite3.DatabaseError("unsupported schema version")
        c.execute("UPDATE store_version SET state = ?", (want,))
        c.execute(f"REVOKE ALL ON SCHEMA {namespace} FROM PUBLIC")
        c.execute(f"REVOKE ALL ON SCHEMA {namespace} FROM {role}")
        c.execute(f"GRANT USAGE ON SCHEMA {namespace} TO {role}")
        c.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA {namespace} FROM {role}")
        for table in (*_APPEND, "operations", "outbox", "store_version"):
            c.execute(f"GRANT {_allowed(table)} ON {table} TO {role}")
        c.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA {namespace} TO {role}")
        if c.execute(_TOO_MUCH, (service,)).fetchone()[0]:
            raise ValueError(
                "the service could change the history through PUBLIC or another role"
            )
        raw.commit()
        return "checked" if known else "created"
    finally:
        raw.close()


class PostgresStore:
    """Drop-in for `Store` and `ProposalStore`: both use the same tables here."""

    NAME: ClassVar[str] = "exchange"

    def __init__(
        self, path: Path, namespace: str = "exchange", owner: bool = False
    ) -> None:
        """`owner` is for a restore. The service must not have such rights."""
        if dbapi is None:
            raise RuntimeError("the PostgreSQL driver is not installed")
        self._path, self._namespace_name = Path(path), _namespace(namespace)
        with self.tx(False) as c:
            row = c.execute("SELECT version, state FROM store_version").fetchall()
            if [r[0] for r in row] != [VERSION]:
                raise sqlite3.DatabaseError("unsupported schema version")
            if c.execute(_STATE).fetchone()[0] != row[0][1]:
                raise sqlite3.DatabaseError("schema mismatch")
            user = c.execute("SELECT session_user::text").fetchone()[0]
            if not owner and c.execute(_TOO_MUCH, (user,)).fetchone()[0]:
                raise sqlite3.DatabaseError("this role could change the history")

    @contextmanager
    def tx(self, write: bool = True):
        # ponytail: a connection per transaction. Use a pool if signing in is slow.
        try:
            raw = _open(self._path)
        except (OSError, ValueError) as exc:
            # A file that is just being replaced can be missing or incomplete.
            fault = sqlite3.OperationalError(f"database settings cannot be used: {exc}")
            fault.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise fault from exc
        try:
            c = Connection(raw)
            c.execute(f"SET LOCAL search_path = {self._namespace_name}")
            c.execute(f"SET LOCAL lock_timeout = {int(store.BUSY_MS)}")
            c.execute("SET LOCAL idle_in_transaction_session_timeout = 60000")
            if write:
                # With any other level, what is read could be older than the lock.
                c.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE")
                c.execute("SET LOCAL synchronous_commit = on")
                # ponytail: one writer per schema, as with SQLite. The callers look
                # first and then insert. Lock per organisation if this is too slow.
                c.execute(_LOCK, (self._namespace_name,))
            else:
                # The answer must not mix two moments.
                c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            yield c
            try:
                raw.commit()
            except (exceptions.Error, OSError) as exc:
                # It may have been stored. Every caller can be repeated safely.
                raise _fault(exc) from None
        finally:
            try:
                raw.close()  # without a commit the server forgets everything
            except (exceptions.Error, OSError):
                pass
