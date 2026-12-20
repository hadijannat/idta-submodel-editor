# SPDX-License-Identifier: MPL-2.0
import os
import multiprocessing as mp
from pathlib import Path
import sqlite3
import threading

import pytest

import app.services.exchange.store as m
from app.services.exchange.store import (
    Conflict,
    Store,
    canonical,
    check_digest,
    parse,
    scope,
)

OPENFAIL = (sqlite3.DatabaseError, OSError, ValueError)


def mk(tmp_path):
    os.chmod(tmp_path, 0o700)
    return Store(tmp_path.resolve())


@pytest.fixture
def st(tmp_path):
    return mk(tmp_path)


def rev(c, org="a", r="r1", parent=None):
    c.execute(
        "INSERT INTO revisions VALUES (?,?,?,?,?,?,?)",
        (org, r, "p", "{}", parent, "[]", 1),
    )


def op(c, org="a", r="r1", i="o1"):
    c.execute(
        "INSERT INTO operations (org,id,revision,kind,intent,epoch,state,created,updated)"
        " VALUES (?,?,?,'k','{}','e','new',1,1)",
        (org, i, r),
    )


def test_durable_and_closed(st, tmp_path):
    with st.tx(write=True) as c:
        rev(c)
        held = c
    with pytest.raises(sqlite3.ProgrammingError):
        held.execute("SELECT 1")
    with mk(tmp_path).tx(write=False) as c:
        row = c.execute("SELECT * FROM revisions").fetchone()
        assert isinstance(row, sqlite3.Row) and row["revision"] == "r1"


def test_atomic_rollback(st):
    with pytest.raises(RuntimeError):
        with st.tx(write=True) as c:
            rev(c)
            raise RuntimeError
    with pytest.raises(sqlite3.IntegrityError):
        with st.tx(write=True) as c:
            rev(c, r="ok")
            op(c, r="missing")
    with st.tx(write=False) as c:
        assert c.execute("SELECT count(*) FROM revisions").fetchone()[0] == 0


def test_read_only(st):
    with pytest.raises(sqlite3.DatabaseError):
        with st.tx(write=False) as c:
            rev(c)


def test_fk_org_isolation(st):
    with st.tx(write=True) as c:
        rev(c, org="a")
    for f in (lambda c: op(c, org="b"), lambda c: rev(c, org="b", r="r2", parent="r1")):
        with pytest.raises(sqlite3.IntegrityError):
            with st.tx(write=True) as c:
                f(c)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE revisions SET product='x'",
        "DELETE FROM revisions",
        "UPDATE events SET event='x'",
        "DELETE FROM events",
    ],
)
def test_immutable(st, sql):
    with st.tx(write=True) as c:
        rev(c)
        op(c)
        c.execute(
            "INSERT INTO events (org,id,at,event,details) VALUES ('a','o1',1,'e','{}')"
        )
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        with st.tx(write=True) as c:
            c.execute(sql)


def test_private_modes(st, tmp_path):
    for n in ("exchange.db", "exchange.lock"):
        assert os.stat(tmp_path / n).st_mode & 0o777 == 0o600


def test_bad_dirs(tmp_path):
    d = tmp_path / "d"
    d.mkdir(mode=0o755)
    os.chmod(d, 0o755)
    with pytest.raises(PermissionError):
        Store(d.resolve())
    with pytest.raises(ValueError):
        Store(os.path.relpath(d))
    os.chmod(d, 0o700)
    (tmp_path / "ln").symlink_to(d)
    with pytest.raises(ValueError):
        Store(tmp_path.resolve() / "ln")


@pytest.mark.parametrize("name", ["exchange.db", "exchange.lock", "exchange.db-wal"])
def test_symlinked_files(tmp_path, name):
    os.chmod(tmp_path, 0o700)
    target = tmp_path / "t"
    target.write_bytes(b"")
    os.chmod(target, 0o600)
    (tmp_path / name).symlink_to(target)
    with pytest.raises(OSError):
        Store(tmp_path.resolve())


def test_loose_file_mode(st, tmp_path):
    os.chmod(tmp_path / "exchange.db", 0o644)
    with pytest.raises(PermissionError):
        mk(tmp_path)


def raw(tmp_path, sql):
    c = sqlite3.connect(tmp_path / "exchange.db")
    c.executescript(sql)
    c.close()
    os.chmod(tmp_path / "exchange.db", 0o600)


@pytest.mark.parametrize(
    "sql",
    [
        "PRAGMA user_version=7;",
        "CREATE TABLE x(y);",
        "CREATE TABLE x(y); PRAGMA user_version=1;",
    ],
)
def test_invalid_schema(tmp_path, sql):
    os.chmod(tmp_path, 0o700)
    raw(tmp_path, sql)
    with pytest.raises(sqlite3.DatabaseError):
        Store(tmp_path.resolve())


def test_missing_trigger(st, tmp_path):
    raw(tmp_path, "DROP TRIGGER events_no_delete;")
    with pytest.raises(sqlite3.DatabaseError):
        mk(tmp_path)


def test_deleted_or_truncated_db_fails_closed(st, tmp_path):
    db = tmp_path / "exchange.db"
    os.truncate(db, 0)
    with pytest.raises(OPENFAIL):
        mk(tmp_path)
    for p in tmp_path.glob("exchange.db*"):
        p.unlink()
    with pytest.raises(OPENFAIL):
        mk(tmp_path)


def test_concurrent_init(tmp_path):
    os.chmod(tmp_path, 0o700)
    errs, out = [], []

    def run():
        try:
            out.append(Store(tmp_path.resolve()))
        except Exception as e:  # pragma: no cover
            errs.append(e)

    ts = [threading.Thread(target=run) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and len(out) == 8
    with out[0].tx(write=True) as c:
        rev(c)
    with out[-1].tx(write=False) as c:
        assert c.execute("SELECT count(*) FROM revisions").fetchone()[0] == 1


def test_contention_and_recovery(st, monkeypatch):
    monkeypatch.setattr(m, "BUSY_MS", 50)
    with st.tx(write=True) as c:
        rev(c)
        with pytest.raises(sqlite3.OperationalError):
            with st.tx(write=True) as c2:
                rev(c2, r="r2")
        with st.tx(write=False) as r:
            assert r.execute("SELECT count(*) FROM revisions").fetchone()[0] == 0
    with st.tx(write=True) as c:
        rev(c, r="r2")
    with st.tx(write=False) as c:
        assert c.execute("SELECT count(*) FROM revisions").fetchone()[0] == 2


def test_canonical():
    assert canonical({"b": [1, True, None], "a": "é"}) == '{"a":"é","b":[1,true,null]}'
    for bad in (
        1.5,
        float("nan"),
        (1,),
        {1: 2},
        b"x",
        {"a": {3}},
        "\ud800",
        {"\udfff": 1},
    ):
        with pytest.raises(Conflict):
            canonical(bad)


def test_parse():
    assert parse('{"a":[1,"x"]}') == {"a": [1, "x"]}
    for bad in (
        '{"a": 1}',
        '{"b":1,"a":2}',
        '{"a":1,"a":1}',
        "1.0",
        "NaN",
        "Infinity",
        "",
        "{",
        '"\\ud800"',
        '"\\u0041"',
        "[" * 100000,
        b"1",
        None,
    ):
        with pytest.raises(Conflict):
            parse(bad)


@pytest.mark.parametrize("v", ["a", "0", "a_b", "a-", "a" * 64])
def test_scope_ok(v):
    assert scope(v) == v


@pytest.mark.parametrize(
    "v",
    [
        "",
        "A",
        "-a",
        "_a",
        "a" * 65,
        "a b",
        "a/b",
        "a.b",
        "é",
        "a\n",
        "a\x00",
        " a",
        None,
        1,
        b"a",
    ],
)
def test_scope_bad(v):
    with pytest.raises((Conflict, ValueError, TypeError)):
        scope(v)


def test_digest_ok():
    d = "0123456789abcdef" * 4
    assert check_digest(d) == d


@pytest.mark.parametrize(
    "v",
    [
        "",
        "0" * 63,
        "0" * 65,
        "A" * 64,
        "g" * 64,
        " " + "0" * 63,
        "0" * 63 + "\n",
        "sha256:" + "0" * 64,
        None,
        0,
        b"0" * 64,
    ],
)
def test_digest_bad(v):
    with pytest.raises((Conflict, ValueError, TypeError)):
        check_digest(v)


def test_all_immutable_triggers_required(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    mk(base)
    c = sqlite3.connect(base / "exchange.db")
    names = [
        r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='trigger'")
    ]
    c.close()
    assert len(names) >= 4
    for i, n in enumerate(names):
        d = tmp_path / f"d{i}"
        d.mkdir()
        mk(d)
        raw(d, f'DROP TRIGGER "{n}";')
        with pytest.raises(sqlite3.DatabaseError):
            mk(d)


def test_db_deleted_under_init_marker(st, tmp_path):
    with st.tx(write=True) as c:
        rev(c)
    (tmp_path / "exchange.db").unlink()
    with pytest.raises(OPENFAIL):
        mk(tmp_path)
    with pytest.raises(OPENFAIL):
        mk(tmp_path)


def test_loose_lock_mode(st, tmp_path):
    os.chmod(tmp_path / "exchange.lock", 0o644)
    with pytest.raises(PermissionError):
        mk(tmp_path)


def test_not_a_directory(tmp_path):
    f = tmp_path / "f"
    f.write_bytes(b"")
    with pytest.raises((OSError, ValueError)):
        Store(f.resolve())


def _proc_write(root, i):
    s = Store(Path(root))
    with s.tx(write=True) as c:
        rev(c, r=f"p{i}")
    with s.tx(write=False) as c:
        assert (
            c.execute(
                "SELECT count(*) FROM revisions WHERE revision=?", (f"p{i}",)
            ).fetchone()[0]
            == 1
        )


def test_concurrent_init_processes_and_thread_readers(tmp_path):
    os.chmod(tmp_path, 0o700)
    root = tmp_path.resolve()
    ctx = mp.get_context("spawn")
    procs = [ctx.Process(target=_proc_write, args=(str(root), i)) for i in range(4)]
    errors = []
    start = threading.Barrier(4)

    def reader():
        try:
            start.wait(timeout=30)
            s = Store(root)
            for _ in range(20):
                with s.tx(write=False) as c:
                    c.execute("SELECT count(*) FROM revisions").fetchone()
        except BaseException as e:
            errors.append(e)

    threads = [threading.Thread(target=reader) for _ in range(4)]
    try:
        for p in procs:
            p.start()
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        for p in procs:
            p.join(timeout=60)
    finally:
        for p in procs:
            if p.is_alive():
                p.terminate()
                p.join(timeout=5)
    assert not any(t.is_alive() for t in threads)
    assert not errors, errors
    assert [p.exitcode for p in procs] == [0] * 4
    with Store(root).tx(write=False) as c:
        assert c.execute("SELECT count(*) FROM revisions").fetchone()[0] == 4
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
