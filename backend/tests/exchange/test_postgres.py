# SPDX-License-Identifier: MPL-2.0
"""What only a real PostgreSQL can show.

`EXCHANGE_TEST_DATABASE` names a private folder with `admin.json` (the owner) and
`service.json` (the role `service`). `interop/postgres/up.py` starts a throwaway one.
"""

import json
import multiprocessing as mp
import os
import signal
import sqlite3
import threading
import time
from pathlib import Path

import pytest

from app.services.exchange import backup, claims, operations, postgres
from app.services.exchange.material import Blobs
from app.services.exchange.postgres import PostgresStore
from app.services.exchange.store import Conflict, Unavailable, sha

from .test_backup import dump, empty, filled  # noqa: F401
from .test_operations import EPOCH, make

FOLDER = os.environ.get("EXCHANGE_TEST_DATABASE")
pytestmark = pytest.mark.skipif(not FOLDER, reason="needs a real PostgreSQL")
ADMIN, SERVICE = (Path(FOLDER or "/") / f"{n}.json" for n in ("admin", "service"))


def admin(sql, values=()):
    raw = postgres._open(ADMIN)
    try:
        cursor = raw.cursor()
        cursor.execute(sql, values)
        found = cursor.fetchall() if cursor.description else []
        raw.commit()
        return found
    finally:
        raw.close()


@pytest.fixture
def space(tmp_path):
    """Tables of their own for each test."""
    name = "t" + sha(str(tmp_path).encode())[:20]
    assert postgres.prepare(ADMIN, name, "service") == "created"
    yield name
    admin(f"DROP SCHEMA {name} CASCADE")


@pytest.fixture
def store(space):
    return PostgresStore(SERVICE, space)


def epoch(c, name="e"):
    c.execute("INSERT INTO epochs (org,epoch,at,reason) VALUES ('a',?,1,'{}')", (name,))


def count(store):
    with store.tx(False) as c:
        return c.execute("SELECT count(*) FROM epochs").fetchone()[0]


# --- rights and tables ---------------------------------------------------------


@pytest.mark.parametrize("table", postgres._APPEND)
@pytest.mark.parametrize("change", ["DELETE FROM {}", "TRUNCATE {} CASCADE"])
def test_history_cannot_be_removed(space, store, table, change):
    for who, error in (
        (store, sqlite3.OperationalError),  # the service lacks the right
        (
            PostgresStore(ADMIN, space, True),
            sqlite3.IntegrityError,
        ),  # the owner is stopped
    ):
        with pytest.raises(error), who.tx() as c:
            c.execute(change.format(table))


@pytest.mark.parametrize(
    "change",
    [
        "DROP TRIGGER events_append ON events",
        "ALTER TABLE events DISABLE TRIGGER events_append",
        "ALTER TABLE operations ADD COLUMN x TEXT",
        "ALTER TABLE operations ALTER COLUMN kind TYPE varchar",
        "ALTER TABLE outbox DROP CONSTRAINT outbox_org_id_fkey",
        "DROP INDEX operations_withdrawal",
        "ALTER TABLE operations ALTER COLUMN state DROP NOT NULL",
        "CREATE OR REPLACE FUNCTION append_only() RETURNS trigger LANGUAGE plpgsql"
        " AS $$ BEGIN RETURN NULL; END $$",
        "UPDATE store_version SET version = 2",
        "CREATE RULE lost AS ON INSERT TO events DO INSTEAD NOTHING",
        "ALTER TABLE events ALTER COLUMN seq DROP DEFAULT",
        "ALTER TABLE events ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE events SET UNLOGGED",
    ],
)
def test_changed_tables_are_refused(space, store, change):
    within(space, change)
    for opened in (
        lambda: PostgresStore(SERVICE, space),
        lambda: postgres.prepare(ADMIN, space, "service"),
    ):
        with pytest.raises(sqlite3.DatabaseError, match="schema"):
            opened()


def test_preparing_twice_changes_nothing(space, store):
    with store.tx() as c:
        epoch(c)
    assert postgres.prepare(ADMIN, space, "service") == "checked"
    assert count(store) == 1


def test_two_preparations_at_once(tmp_path):
    name, out = "t" + sha(str(tmp_path).encode() + b"2")[:20], []
    ts = [
        threading.Thread(
            target=lambda: out.append(postgres.prepare(ADMIN, name, "service"))
        )
        for _ in range(4)
    ]
    [t.start() for t in ts], [t.join() for t in ts]
    admin(f"DROP SCHEMA {name} CASCADE")
    assert sorted(out) == ["checked"] * 3 + ["created"]


def test_the_service_cannot_open_unprepared_tables():
    with pytest.raises(sqlite3.OperationalError):
        PostgresStore(SERVICE, "never_prepared")


def within(space, *statements):
    raw = postgres._open(ADMIN)
    cursor = raw.cursor()
    cursor.execute(f"SET LOCAL search_path = {space}")
    for statement in statements:
        cursor.execute(statement)
    raw.commit()
    raw.close()


RIGHTS = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "TRIGGER", "REFERENCES")
ALLOWED = {
    "revisions": {"SELECT", "INSERT"},
    "events": {"SELECT", "INSERT"},
    "epochs": {"SELECT", "INSERT"},
    "proposal_events": {"SELECT", "INSERT"},
    "operations": {"SELECT", "INSERT", "UPDATE"},
    "outbox": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    "store_version": {"SELECT"},
}


def test_the_service_has_these_rights_and_no_other(store):
    with store.tx(False) as c:
        for table, allowed in ALLOWED.items():
            for right in RIGHTS:
                ask = "SELECT has_table_privilege(?, ?)"
                found = c.execute(ask, (table, right)).fetchone()[0]
                assert found is (right in allowed), (table, right)
        ask = "SELECT has_schema_privilege(current_schema(), 'CREATE')"
        assert c.execute(ask).fetchone()[0] is False


@pytest.mark.parametrize(
    "given",
    [
        "UPDATE ON events",
        "UPDATE (at) ON events",
        "DELETE ON operations",
        "TRUNCATE ON revisions",
        "TRIGGER ON proposal_events",
        "UPDATE ON store_version",
        "CREATE ON SCHEMA {}",
    ],
)
def test_a_service_with_more_rights_does_not_start(space, given):
    within(space, f"GRANT {given.format(space)} TO service")
    with pytest.raises(sqlite3.DatabaseError, match="could change the history"):
        PostgresStore(SERVICE, space)
    postgres.prepare(ADMIN, space, "service")  # takes them away again
    if "(at)" not in given:
        PostgresStore(SERVICE, space)


@pytest.mark.parametrize("how", ["owner", "group", "inherited", "PUBLIC"])
def test_rights_through_others_count_as_well(tmp_path, space, how):
    """`prepare` names them too. It cannot take them away."""
    # A role of its own: memberships hold for the whole server and all other tests.
    other, mine, path = "g_" + space, "s_" + space, tmp_path / "mine.json"
    path.write_text(
        json.dumps(json.loads(SERVICE.read_text()) | {"user": mine, "password": mine})
    )
    path.chmod(0o600)
    admin(f"CREATE ROLE {other}")
    admin(f"CREATE ROLE {mine} LOGIN PASSWORD '{mine}'")
    try:
        assert postgres.prepare(ADMIN, space, mine) == "checked"
        PostgresStore(path, space)
        if how == "PUBLIC":
            within(space, "GRANT UPDATE ON events TO PUBLIC")
        elif how == "owner":
            admin(f"GRANT owner TO {other}")
        else:
            within(space, f"GRANT USAGE ON SCHEMA {space} TO {other}")
            within(space, f"GRANT DELETE ON epochs TO {other}")
        if how != "PUBLIC":
            inherit = "TRUE" if how == "inherited" else "FALSE"
            admin(f"GRANT {other} TO {mine} WITH INHERIT {inherit}")
        with pytest.raises(sqlite3.DatabaseError, match="could change the history"):
            PostgresStore(path, space)
        wanted = "through PUBLIC or another role|without the owner's rights"
        with pytest.raises(ValueError, match=wanted):
            postgres.prepare(ADMIN, space, mine)
    finally:
        admin(f"DROP OWNED BY {other}, {mine}")
        admin(f"DROP ROLE {other}, {mine}")


def test_the_same_constraint_twice_is_a_difference(space):
    within(
        space,
        "ALTER TABLE outbox ADD CONSTRAINT again FOREIGN KEY (org, id)"
        " REFERENCES operations (org, id)",
    )
    with pytest.raises(sqlite3.DatabaseError):
        PostgresStore(SERVICE, space)
    with pytest.raises(sqlite3.DatabaseError, match="constraint outbox"):
        postgres.prepare(ADMIN, space, "service")


def test_the_owner_is_no_service(tmp_path, space):
    with pytest.raises(sqlite3.DatabaseError, match="could change the history"):
        PostgresStore(ADMIN, space)
    with pytest.raises(ValueError, match="without the owner's rights"):
        postgres.prepare(ADMIN, space, "owner")
    with pytest.raises(ValueError, match="name of the service"):
        postgres.prepare(ADMIN, space, 'x"; DROP')


def test_a_role_may_have_a_dash(space):
    role = "idta-" + space
    admin(f'CREATE ROLE "{role}"')
    try:
        assert postgres.prepare(ADMIN, space, role) == "checked"
    finally:
        admin(f'DROP OWNED BY "{role}"')
        admin(f'DROP ROLE "{role}"')


def test_a_server_that_describes_the_tables_differently(space, store):
    """As after an upgrade: the same tables, but the recorded words are the old ones."""
    within(space, "UPDATE store_version SET state = 'in other words'")
    with pytest.raises(sqlite3.DatabaseError, match="schema mismatch"):
        PostgresStore(SERVICE, space)
    assert postgres.prepare(ADMIN, space, "service") == "checked"
    PostgresStore(SERVICE, space)


def test_preparing_names_what_differs(space):
    within(space, "ALTER TABLE operations ADD COLUMN surprise TEXT")
    with pytest.raises(sqlite3.DatabaseError, match="column operations surprise"):
        postgres.prepare(ADMIN, space, "service")


def test_every_text_is_ordered_by_its_bytes(space):
    found = admin(
        "SELECT table_name, column_name, collation_name FROM information_schema.columns"
        " WHERE table_schema = %s AND data_type = 'text' AND table_name <> 'store_version'",
        (space,),
    )
    assert len(found) > 10 and {row[2] for row in found} == {"C"}, found


# --- one writer, reads of one moment -------------------------------------------


def test_a_read_sees_one_moment(store):
    with store.tx(False) as c:
        assert c.execute("SELECT count(*) FROM epochs").fetchone()[0] == 0
        with store.tx() as w:
            epoch(w)
        assert c.execute("SELECT count(*) FROM epochs").fetchone()[0] == 0
    assert count(store) == 1


def test_a_second_writer_waits_and_then_sees_the_first(store):
    order = []

    def second():
        with store.tx() as c:
            order.append(c.execute("SELECT count(*) FROM epochs").fetchone()[0])

    with store.tx() as c:
        t = threading.Thread(target=second)
        t.start()
        time.sleep(0.5)
        assert order == []
        epoch(c)
    t.join(20)
    assert order == [1]


@pytest.fixture
def careless(monkeypatch):
    """A server whose defaults are not the ones the callers need."""
    real = postgres._open

    def changed(path):
        raw = real(path)
        cursor = raw.cursor()
        level = "TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        cursor.execute(f"SET SESSION CHARACTERISTICS AS {level}")
        cursor.execute("SET SESSION synchronous_commit = off")
        raw.commit()
        return raw

    monkeypatch.setattr(postgres, "_open", changed)


def test_the_defaults_of_the_server_do_not_matter(store, careless):
    test_a_second_writer_waits_and_then_sees_the_first(store)
    with store.tx() as c:
        assert c.execute("SHOW synchronous_commit").fetchone()[0] == "on"


def test_a_read_cannot_write(store):
    with pytest.raises(sqlite3.OperationalError, match="25006"):
        with store.tx(False) as c:
            epoch(c)
    assert count(store) == 0


def _race(folder, space, root, oid, ready, go, out):
    store = PostgresStore(Path(folder) / "service.json", space)
    ready.put(1)
    go.wait(60)
    try:
        out.put(claims.claim(store, "alpha", oid, f"w{os.getpid()}", EPOCH, 1000).owner)
    except Conflict:
        out.put(None)


def test_processes_cannot_claim_the_same_step(tmp_path, space, store):
    oid = make(tmp_path, store=store)[2]
    ctx = mp.get_context("spawn")
    ready, out, go = ctx.Queue(), ctx.Queue(), ctx.Event()
    args = FOLDER, space, str(tmp_path), oid, ready, go, out
    ps = [ctx.Process(target=_race, args=args) for _ in range(4)]
    [p.start() for p in ps], [ready.get(timeout=60) for _ in ps]
    go.set()
    got = [out.get(timeout=60) for _ in ps]
    [p.join(30) for p in ps]
    assert len([g for g in got if g]) == 1, got


# --- losses --------------------------------------------------------------------


def _die(folder, space, conn, committed):
    store = PostgresStore(Path(folder) / "service.json", space)
    with store.tx() as c:
        epoch(c)
        if not committed:
            conn.send("staged")
            time.sleep(600)
    conn.send("committed")
    time.sleep(600)


@pytest.mark.parametrize("committed", [False, True])
def test_a_killed_writer_leaves_all_or_nothing(space, store, committed):
    ctx = mp.get_context("spawn")
    here, there = ctx.Pipe(duplex=False)
    p = ctx.Process(target=_die, args=(FOLDER, space, there, committed))
    p.start()
    assert here.poll(60) and here.recv() == ("committed" if committed else "staged")
    os.kill(p.pid, signal.SIGKILL)
    p.join(30)
    with store.tx() as c:  # its lock is free again
        found = c.execute("SELECT count(*) FROM epochs").fetchone()[0]
    assert found == int(committed)


def test_a_lost_connection_can_be_tried_again(tmp_path, store):
    oid = make(tmp_path, store=store)[2]
    real = operations.current

    def cut(c, org, i):
        pid = c.execute("SELECT pg_backend_pid()").fetchone()[0]
        admin("SELECT pg_terminate_backend(%s, 5000)", (pid,))
        return real(c, org, i)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(claims, "current", cut)
        with pytest.raises(Unavailable):
            claims.claim(store, "alpha", oid, "w", EPOCH, 1000)
    assert claims.claim(store, "alpha", oid, "w", EPOCH, 1000).fence == 1


def test_an_unreachable_database_is_no_refusal(tmp_path, store):
    oid = make(tmp_path, store=store)[2]
    away = tmp_path / "away.json"
    there = json.loads(SERVICE.read_text()) | {"port": "1"}
    away.write_text(json.dumps(there))
    away.chmod(0o600)
    store._path = away
    with pytest.raises(Unavailable):
        claims.claim(store, "alpha", oid, "w", EPOCH, 1000)
    store._path = SERVICE
    claims.claim(store, "alpha", oid, "w", EPOCH, 1000)


def test_a_new_password_needs_no_restart(tmp_path, store):
    old = json.loads(SERVICE.read_text())
    mine = tmp_path / "mine.json"
    role = "r" + sha(str(tmp_path).encode())[:12]
    admin(f"CREATE ROLE {role} LOGIN PASSWORD 'first-{role}' IN ROLE service")
    try:
        store._path = mine
        for password in (f"first-{role}", f"second-{role}"):
            admin(f"ALTER ROLE {role} PASSWORD '{password}'")
            mine.unlink(missing_ok=True)
            mine.write_text(json.dumps(old | {"user": role, "password": password}))
            mine.chmod(0o600)
            assert count(store) == 0
        mine.write_text(json.dumps(old | {"user": role, "password": "wrong"}))
        # As in the middle of a change: the caller waits and tries again.
        with pytest.raises(Unavailable) as caught:
            operations.due(store, "alpha", EPOCH, 1000)
        told = f"{caught.value} {caught.value.__cause__}"
        assert "28P01" in told and "wrong" not in told and role not in told
        mine.write_text(json.dumps(old | {"user": role, "password": f"second-{role}"}))
        assert count(store) == 0
    finally:
        admin(f"DROP ROLE {role}")


def test_a_settings_file_in_the_middle_of_a_change(tmp_path, store):
    whole, mine = SERVICE.read_text(), tmp_path / "mine.json"
    store._path = mine
    for text in (None, "", whole[:20]):
        mine.unlink(missing_ok=True)
        if text is not None:
            mine.write_text(text)
            mine.chmod(0o600)
        with pytest.raises(Unavailable):
            operations.due(store, "alpha", EPOCH, 1000)
    mine.write_text(whole)
    assert operations.due(store, "alpha", EPOCH, 1000) == []


# --- settings --------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"password": ""},
        {"extra": "x"},
        {"host": None},
        {"host": "db.example"},  # another host without a CA
    ],
)
def test_unusable_settings(tmp_path, change):
    path = tmp_path / "s.json"
    path.write_text(json.dumps(json.loads(SERVICE.read_text()) | change))
    path.chmod(0o600)
    with pytest.raises(ValueError):
        postgres._open(path)


def test_settings_that_others_can_read_are_refused(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(SERVICE.read_text())
    path.chmod(0o640)
    with pytest.raises(PermissionError):
        postgres.settings(path)
    path.chmod(0o600)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(postgres.os, "geteuid", lambda: os.getuid() + 1)
        with pytest.raises(PermissionError):
            postgres.settings(path)
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(OSError):
        postgres.settings(link)


# --- moving ------------------------------------------------------------------------


def test_an_exchange_moves_to_postgres_and_back(
    filled,  # noqa: F811
    tmp_path,
    space,
    monkeypatch,
):
    monkeypatch.setattr(postgres.PostgresStore.__init__, "__defaults__", (space, False))
    there, back = empty(tmp_path, "there"), empty(tmp_path, "back")
    told = backup.save(filled, tmp_path / "b1")
    series = empty(tmp_path, "series")
    first = backup.add(filled, series, 2)["backup"]
    with pytest.raises((sqlite3.OperationalError, Unavailable)):
        backup.restore(tmp_path / "b1", there, SERVICE)  # needs the owner's rights
    for f in (there / "material").rglob("*"):
        assert f.stat().st_mode & 0o077 == 0
    assert backup.restore(tmp_path / "b1", there, ADMIN) == told
    assert dump(there, SERVICE) == dump(filled)
    # New history goes on after the old one, with the rights of the service.
    main, _ = backup.stores(there, SERVICE)
    (due, *_) = operations.due(main, "alpha", EPOCH, 5000)
    claims.claim(main, "alpha", due["id"], "w2", EPOCH, 5000)
    again = backup.save(there, tmp_path / "b2", SERVICE)
    # A series goes on after the move, because nothing in it is missing.
    monkeypatch.setattr(backup.time, "strftime", lambda *_: "29991231T235959Z")
    args = ["add", "--root", str(there), "--database", str(SERVICE)]
    assert backup.main([*args, "--folder", str(series), "--keep", "2"]) == 0
    assert [p.name for p in backup._series(series)] == [first, "29991231T235959Z"]
    assert backup.check(series / "29991231T235959Z") == again
    assert again["rows"]["events"] == told["rows"]["events"] + 1
    assert backup.restore(tmp_path / "b2", back) == again
    assert dump(back) == dump(there, SERVICE)
    assert Blobs(back)
