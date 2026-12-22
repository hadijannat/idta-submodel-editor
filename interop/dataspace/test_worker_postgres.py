# SPDX-License-Identifier: MPL-2.0
"""The worker on a real PostgreSQL, whose answer to a commit can be lost.

SQLite cannot show this: there the answer comes from the same process. Each write of a
whole exchange fails once, either before the server saw the commit or after it stored
it. See `backend/tests/exchange/test_postgres.py` for `EXCHANGE_TEST_DATABASE`.
"""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest

import worker as W
from app.services.exchange import operations, postgres
from app.services.exchange.store import Unavailable, sha
from simulated import SIDES, Lab

FOLDER = os.environ.get("EXCHANGE_TEST_DATABASE")
pytestmark = pytest.mark.skipif(not FOLDER, reason="needs a real PostgreSQL")
ADMIN, SERVICE = (Path(FOLDER or "/") / f"{n}.json" for n in ("admin", "service"))
# How many writes one exchange and both withdrawals take. The last test checks it.
WRITES = 60


class Commits:
    """Counts the writes and lets number `at` fail."""

    def __init__(self, patch, at=0, how=None):
        self.count, self.writing = 0, False
        self.open, begin = postgres._open, postgres.PostgresStore.tx

        @contextmanager
        def tx(store, write=True):
            self.writing = write
            with begin(store, write) as c:
                yield c

        def opened(path):
            raw = self.open(path)
            commit = raw.commit

            def counted():
                if self.writing:
                    self.count += 1
                    if self.count == at:
                        if how == "stored":
                            commit()
                        self.cut(raw)
                commit()

            raw.commit = counted
            return raw

        patch.setattr(postgres, "_open", opened)
        patch.setattr(postgres.PostgresStore, "tx", tx)

    def cut(self, raw):
        cursor = raw.cursor()
        cursor.execute("SELECT pg_backend_pid()")
        ((pid,),) = cursor.fetchall()
        admin = self.open(ADMIN)
        admin.cursor().execute("SELECT pg_terminate_backend(%s, 5000)", (pid,))
        admin.commit()
        admin.close()


@pytest.fixture
def lab(tmp_path, monkeypatch):
    spaces = {r: r[0] + sha(str(tmp_path).encode())[:20] for r in SIDES}
    for space in spaces.values():
        postgres.prepare(ADMIN, space, "service")
    stores = {
        r: lambda root, space=space: postgres.PostgresStore(SERVICE, space)
        for r, space in spaces.items()
    }
    yield Lab(tmp_path, monkeypatch, stores=stores)
    raw = postgres._open(ADMIN)
    for space in spaces.values():
        raw.cursor().execute(f"DROP SCHEMA {space} CASCADE")
    raw.commit()
    raw.close()


def again(act):
    """What a person does: ask once more when the answer was lost."""
    for _ in range(3):
        try:
            return act()
        except (Unavailable, sqlite3.OperationalError):
            pass
    raise AssertionError("never done")


def go_on(company, until, rounds=30):
    """Repeat as the operator's loop does. Whether this step gets confirmed."""
    wait = 0
    for _ in range(rounds):
        if company.states().get(until) == "confirmed":
            return True
        try:
            out, wait = company.tick(wait=wait), 0
        except Unavailable:
            wait = 700  # until the lease has ended
            continue
        if out is None or out["outcome"] == "waiting":
            wait = 120
    return False


def exchange(lab):
    """Both workers side by side. Whether both hold the accepted receipt."""
    assert go_on(lab.supplier, "offer")
    again(lab.obtain)
    for _ in range(4):
        done = [go_on(c, "inspect", 12) for c in (lab.buyer, lab.supplier)]
        if all(done):
            return True
    return False


def asked(lab, kind):
    return len([s for s in lab.edc.sent if s[2] == W.PATHS[kind]])


@pytest.mark.parametrize("how", ["unseen", "stored"])
@pytest.mark.parametrize("at", range(1, WRITES + 1))
def test_a_lost_answer_never_repeats_or_loses_anything(lab, monkeypatch, at, how):
    writes = Commits(monkeypatch, at, how)
    received = exchange(lab)
    if not received:
        open_ = {k: s for k, s in lab.buyer.states().items() if s != "confirmed"}
        # The note "about to send" was stored, but nobody can prove that nothing was
        # sent. Only a person ends this, by withdrawing.
        assert how == "stored" and list(open_.values()) == ["prepared"], open_
        assert set(open_) <= {"negotiate", "transfer"}
        assert asked(lab, next(iter(open_))) == 0
    for company in (lab.supplier, lab.buyer):
        again(company.withdraw)
        assert go_on(company, "withdraw"), company.states()
    assert writes.count >= at
    assert max(asked(lab, kind) for kind in W.PATHS) <= 1
    assert lab.outbox.count() == lab.inbox.count() == int(received)
    for company in (lab.supplier, lab.buyer):  # replays every event
        operations.history(company.store, company.role, lab.revision)


def test_the_number_of_writes_is_known(lab, monkeypatch):
    writes = Commits(monkeypatch)
    assert exchange(lab)
    for company in (lab.supplier, lab.buyer):
        company.withdraw()
        assert go_on(company, "withdraw")
    assert writes.count == WRITES
