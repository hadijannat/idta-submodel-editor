# SPDX-License-Identifier: MPL-2.0
"""Save, check and restore an exchange, or move it from SQLite to PostgreSQL.

A backup is a new private folder with every row, every stored file and a list of
digests that is written last. It holds orders and products, so keep it as safe as the
exchange itself. Passwords and keys are not part of it.
"""

from __future__ import annotations

import argparse
import calendar
import fcntl
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from . import operations, postgres, proposals
from .material import Blobs
from .store import Conflict, Store, canonical, parse, scope, sha

FORMAT = 1
MANIFEST = "manifest.json"
# In an order that every reference allows, and with an order for the rows.
EXCHANGE = {
    "revisions": "created, org, revision",
    "operations": "org, id",
    "outbox": "org, id",
    "events": "seq",
    "epochs": "seq",
}
PROPOSALS = {"proposal_events": "org, seq"}
TABLES = {**EXCHANGE, **PROPOSALS}
# Rows that are never changed or removed, so a later backup has to contain them.
LASTING = ("revisions", "events", "epochs", "proposal_events")
STAMP = "%Y%m%dT%H%M%SZ"
STAMPED = r"\d{8}T\d{6}Z"


class BackupError(RuntimeError):
    """The backup or its target cannot be used. Nothing was reported as done."""


def _need(ok: Any, message: str) -> None:
    if not ok:
        raise BackupError(message)


def stores(
    root: Path, database: Path | None = None, owner: bool = False
) -> tuple[Any, Any]:
    """The stores for the exchange and its proposals. PostgreSQL holds both in one."""
    if database is None:
        return Store(root), proposals.ProposalStore(root)
    one = postgres.PostgresStore(database, owner=owner)
    return one, one


def _write(path: Path, data: bytes) -> str:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return sha(data)


def _sync(folder: Path) -> None:
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _rows(c, table: str) -> bytes:
    found = c.execute(f"SELECT * FROM {table} ORDER BY {TABLES[table]}").fetchall()
    return b"".join(
        canonical(dict(zip(r.keys(), tuple(r)))).encode() + b"\n" for r in found
    )


def _files(root: Path) -> list[tuple[str, str]]:
    """Every stored file. One that is still being written has another name."""
    found, material = [], root / "material"
    if material.is_dir():
        for org in sorted(p for p in material.iterdir() if p.is_dir()):
            found += [
                (org.name, f.name)
                for f in sorted(org.iterdir())
                if not f.name.startswith(".tmp-")
            ]
    return found


def _present(root: Path, database: Path | None) -> Any:
    if database is not None:
        return postgres.PostgresStore(database)
    # Opening it would create an empty one.
    _need((root / "exchange.db").is_file(), "no exchange in this folder")
    return Store(root)


def follow(root: Path, org: str, start: str, database: Path | None = None) -> dict:
    """Every step and event of the one revision that starts like this."""
    main = _present(root, database)
    with main.tx(False) as c:
        rows = c.execute("SELECT revision FROM revisions WHERE org=?", (org,))
        found = [r[0] for r in rows.fetchall() if r[0].startswith(start)]
    _need(len(found) == 1, f"{len(found)} revisions start like this")
    return {"revision": found[0], **operations.history(main, org, found[0])}


def save(root: Path, target: Path, database: Path | None = None) -> dict:
    """Write a backup of a running exchange into the new folder `target`."""
    main = asked = _present(root, database)
    if database is None:
        some = (root / "proposals.db").is_file()  # none without a first proposal
        asked = proposals.ProposalStore(root) if some else None
    tables = dict.fromkeys(TABLES, b"")
    # The exchange comes first: it may lack a decision that the proposals know, which
    # a person can repeat, but never the other way round. The files come last, because
    # each one is stored before a row names it and none is ever removed.
    with main.tx(False) as c:
        for table in TABLES if asked is main else EXCHANGE:
            tables[table] = _rows(c, table)
    if asked is not main and asked is not None:
        with asked.tx(False) as c:
            for table in PROPOSALS:
                tables[table] = _rows(c, table)
    files = _files(root)
    _need(
        not files or tables["revisions"] or tables["proposal_events"],
        "files but no records: is this the right database?",
    )
    blobs = Blobs(root)
    os.mkdir(target, 0o700)
    kept = Blobs(target)
    listed = {t: _write(target / f"{t}.jsonl", raw) for t, raw in tables.items()}
    for org, digest in files:
        try:
            kept.put(org, blobs.get(org, digest))  # compares the digest
        except Conflict as exc:
            raise Conflict(f"stored file {org} {digest}: {exc}") from None
    manifest = {"format": FORMAT, "tables": listed, "files": [list(f) for f in files]}
    _write(target / ".manifest", canonical(manifest).encode())
    told = _summary(*_load(target, ".manifest"))
    # Without this name the folder is no backup, however far it came.
    os.rename(target / ".manifest", target / MANIFEST)
    _sync(target)
    _sync(target.parent)
    return told


def _series(folder: Path) -> list[Path]:
    """The complete backups that `add` wrote here, the oldest first."""
    return sorted(
        p
        for p in folder.iterdir()
        if re.fullmatch(STAMPED, p.name) and (p / MANIFEST).is_file()
    )


def _leftovers(folder: Path) -> list[Path]:
    """What a killed run was writing or removing."""
    return sorted(
        p for p in folder.iterdir() if re.fullmatch(rf"\.part-{STAMPED}", p.name)
    )


def _continues(last: Path, new: Path) -> None:
    """Refuse an exchange that lost records: rotation would remove the good backups."""
    try:
        listed, added = _manifest(last), _manifest(new)
        tables = {t: (last / f"{t}.jsonl").read_bytes() for t in LASTING}
        whole = all(sha(raw) == listed["tables"][t] for t, raw in tables.items())
    except (BackupError, OSError):
        whole = False
    _need(
        whole,
        f"the last backup {last.name} is damaged. Move it away and run this again",
    )
    for table, old in tables.items():
        now = (new / f"{table}.jsonl").read_bytes()
        _need(
            set(old.split(b"\n")) <= set(now.split(b"\n")),
            f"this exchange lacks {table} of the backup {last.name}. After a restore,"
            " start with a new folder",
        )
    _need(
        {tuple(f) for f in listed["files"]} <= {tuple(f) for f in added["files"]},
        f"this exchange lacks files of the backup {last.name}",
    )


def add(root: Path, folder: Path, keep: int, database: Path | None = None) -> dict:
    """Write the next backup of a series and remove those beyond the newest `keep`."""
    _need(keep >= 1, "keep at least one backup")
    _need(not folder.stat().st_mode & 0o077, "the folder must be private (mode 0700)")
    fd = os.open(folder / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BackupError("another backup is still running") from None
        for left in _leftovers(folder):
            shutil.rmtree(left, ignore_errors=True)  # tried again below
        before = _series(folder)
        # The time before the first read: everything decided until then is in it.
        name = time.strftime(STAMP, time.gmtime())
        _need(
            not before or name > before[-1].name,
            "the clock is not after the last backup",
        )
        part = folder / f".part-{name}"
        try:
            told = save(root, part, database)
            if before:
                _continues(before[-1], part)
            os.rename(part, folder / name)
        except BaseException:
            shutil.rmtree(part, ignore_errors=True)
            raise
        _sync(folder)
        old = [*before, folder / name][:-keep]
        for path in old:
            # First out of the series, so that a half removed one never counts.
            os.rename(path, folder / f".part-{path.name}")
        for left in _leftovers(folder):
            try:
                shutil.rmtree(left)
            except OSError as exc:
                what = f"the backup {name} is complete, but {left.name} stays: {exc}"
                raise BackupError(what) from None
        return {**told, "backup": name, "removed": len(old)}
    finally:
        os.close(fd)


def age(folder: Path, limit: int) -> dict:
    """How old the newest backup of a series is. Older than `limit` is an error."""
    found = _series(folder)
    _need(found, "no complete backup in this folder")
    begun = calendar.timegm(time.strptime(found[-1].name, STAMP))
    seconds = int(time.time()) - begun
    _need(seconds >= 0, f"the backup {found[-1].name} is from the future")
    _need(seconds <= limit, f"the last backup {found[-1].name} is {seconds} s old")
    return {"backup": found[-1].name, "seconds": seconds, "backups": len(found)}


def _manifest(source: Path, name: str = MANIFEST) -> dict:
    try:
        manifest = parse((source / name).read_text("utf-8"))
    except (OSError, ValueError, Conflict):
        raise BackupError("no complete backup in this folder") from None
    _need(
        isinstance(manifest, dict)
        and set(manifest) == {"format", "tables", "files"}
        and manifest["format"] == FORMAT
        and isinstance(manifest["tables"], dict)
        and set(manifest["tables"]) == set(TABLES)
        and isinstance(manifest["files"], list)
        and all(
            isinstance(f, list) and len(f) == 2 and all(isinstance(x, str) for x in f)
            for f in manifest["files"]
        ),
        "unknown backup format",
    )
    return manifest


def _load(
    source: Path, name: str = MANIFEST
) -> tuple[dict[str, list[dict]], list[tuple[str, str]]]:
    """Everything in a backup, after it was compared, completed and replayed."""
    manifest = _manifest(source, name)
    tables = {}
    for table, digest in manifest["tables"].items():
        raw = (source / f"{table}.jsonl").read_bytes()
        _need(sha(raw) == digest, f"damaged table: {table}")
        tables[table] = [
            # Not `splitlines`: a stored text may hold other line separators.
            parse(line)
            for line in raw.decode().split("\n")[:-1]
        ]
    files = [(scope(org), digest) for org, digest in manifest["files"]]
    kept = Blobs(source)
    for org, digest in files:
        kept.get(org, digest)
    # A buyer decides before it has the file. Its short pins name nothing else.
    got = {
        (r["org"], r["revision"])
        for r in tables["operations"]
        if r["kind"] == "receive" and r["state"] == "confirmed"
    }
    named = []
    for row in tables["revisions"]:
        pins = parse(row["pins"])
        if "size" not in pins and (row["org"], row["revision"]) not in got:
            pins["productSha256"] = pins["orderSha256"]
        named.append((row["org"], pins))
    for row in tables["proposal_events"]:
        if row["event"] == "proposed":
            named.append((row["org"], parse(row["details"])["pins"]))
    listed = set(files)
    for org, pins in named:
        for key in ("orderSha256", "productSha256"):
            what = f"a record without its files: {org} {pins[key]}"
            _need((org, pins[key]) in listed, what)
    tables["revisions"] = _parents_first(tables["revisions"])
    # While a backup is written, this copy stays inside it: a killed run leaves none of
    # the records elsewhere. A finished backup is not written to.
    inside = source if name != MANIFEST else None
    with tempfile.TemporaryDirectory(dir=inside) as folder:
        _fill(tables, *stores(Path(folder).resolve()))
    return tables, files


def _parents_first(waiting: list[dict]) -> list[dict]:
    """Revisions name their predecessors, so those have to be there already."""
    known: set[tuple] = set()
    ordered: list[dict] = []
    while waiting:
        ready = [
            r
            for r in waiting
            if r["parent"] is None or (r["org"], r["parent"]) in known
        ]
        _need(ready, "a revision without its predecessor")
        ordered += ready
        known |= {(r["org"], r["revision"]) for r in ready}
        waiting = [r for r in waiting if (r["org"], r["revision"]) not in known]
    return ordered


def _summary(tables: dict[str, list[dict]], files: list) -> dict:
    last = max((r["at"] for r in tables["events"]), default=None)
    counts = {name: len(rows) for name, rows in tables.items()}
    return {"rows": counts, "files": len(files), "lastEventAt": last}


def check(source: Path) -> dict:
    """Read a whole backup and compare every digest."""
    return _summary(*_load(source))


def _empty(c, tables) -> None:
    for table in tables:
        _need(
            c.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0,
            "the target already holds an exchange",
        )


def _insert(c, table: str, rows: list[dict]) -> None:
    _empty(c, [table])
    for row in rows:
        names = sorted(row)
        _need(all(n.isidentifier() for n in names), "invalid column")
        c.execute(
            f"INSERT INTO {table} ({', '.join(names)})"
            f" VALUES ({', '.join('?' * len(names))})",
            tuple(row[n] for n in names),
        )


def _fill(tables: dict[str, list[dict]], main: Any, asked: Any) -> None:
    if asked is not main:  # first: see `save`
        with asked.tx() as c:
            for table in PROPOSALS:
                _insert(c, table, tables[table])
    with main.tx() as c:
        for table in TABLES if asked is main else EXCHANGE:
            _insert(c, table, tables[table])
        if asked is main:
            for table in ("events", "epochs"):
                c.execute(
                    f"SELECT setval(pg_get_serial_sequence('{table}', 'seq'),"
                    f" (SELECT coalesce(max(seq), 0) + 1 FROM {table}), false)"
                )
    # Reading replays each history and refuses one that does not add up.
    for row in tables["revisions"]:
        try:
            operations.history(main, row["org"], row["revision"])
        except Conflict as exc:
            what = f"history of {row['org']} {row['revision']}: {exc}"
            raise Conflict(what) from None
    for org in sorted({r["org"] for r in tables["proposal_events"]}):
        proposals.listing(asked, org)


def restore(source: Path, root: Path, database: Path | None = None) -> dict:
    """Fill an empty exchange from a backup. It must be stopped until this returns."""
    tables, files = _load(source)
    # Without `--database`, a later backup would quietly save the old records.
    _need(
        database is None or not (root / "exchange.db").exists(),
        "the folder already holds an exchange without PostgreSQL",
    )
    main, asked = stores(root, database, owner=True)
    # All of them before anything is written: a decision or a file that got into an
    # exchange in use could never be removed again.
    with main.tx(False) as c:
        _empty(c, EXCHANGE)
    with asked.tx(False) as c:
        _empty(c, PROPOSALS)
    kept, blobs = Blobs(source), Blobs(root)
    # Files first, so that no row ever names one that is missing.
    for org, digest in files:
        blobs.put(org, kept.get(org, digest))
    _fill(tables, main, asked)
    return _summary(tables, files)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.services.exchange.backup")
    sub = p.add_subparsers(dest="command", required=True)
    q = sub.add_parser("prepare", help="create or check the PostgreSQL tables")
    q.add_argument("--admin", type=Path, required=True, help="settings of the owner")
    q.add_argument("--service", required=True, help="database role of the service")
    for name in ("save", "restore"):
        q = sub.add_parser(name)
        q.add_argument("--root", type=Path, required=True, help="EXCHANGE_ROOT")
        q.add_argument("--database", type=Path, help="settings of the PostgreSQL")
        q.add_argument("--backup", type=Path, required=True, help="backup folder")
    q = sub.add_parser("add", help="write the next backup of a series, for a timer")
    q.add_argument("--root", type=Path, required=True, help="EXCHANGE_ROOT")
    q.add_argument("--database", type=Path, help="settings of the PostgreSQL")
    q.add_argument("--folder", type=Path, required=True, help="folder of the series")
    q.add_argument("--keep", type=int, required=True, help="how many to keep")
    q = sub.add_parser("age", help="fail if the newest backup of a series is too old")
    q.add_argument("--folder", type=Path, required=True, help="folder of the series")
    q.add_argument("--limit", type=int, required=True, help="seconds")
    q = sub.add_parser("history", help="every step and event of one revision")
    q.add_argument("--root", type=Path, required=True, help="EXCHANGE_ROOT")
    q.add_argument("--database", type=Path, help="settings of the PostgreSQL")
    q.add_argument("--org", required=True, help="organisation")
    q.add_argument("--revision", required=True, help="the revision or its start")
    sub.add_parser("check").add_argument("--backup", type=Path, required=True)
    a = p.parse_args(argv)
    # The stores take no relative path and no link.
    for name in ("root", "backup", "folder"):
        if getattr(a, name, None):
            setattr(a, name, getattr(a, name).resolve())
    try:
        if a.command == "prepare":
            found: dict = {"tables": postgres.prepare(a.admin, "exchange", a.service)}
        elif a.command == "save":
            found = save(a.root, a.backup, a.database)
        elif a.command == "add":
            found = add(a.root, a.folder, a.keep, a.database)
        elif a.command == "age":
            found = age(a.folder, a.limit)
        elif a.command == "restore":
            found = restore(a.backup, a.root, a.database)
        elif a.command == "history":
            found = follow(a.root, a.org, a.revision, a.database)
        else:
            found = check(a.backup)
    except (BackupError, Conflict, OSError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, **found}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
