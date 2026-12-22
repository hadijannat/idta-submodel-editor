# SPDX-License-Identifier: MPL-2.0
"""The worker on a real PostgreSQL, whose answer to a commit can be lost.

SQLite cannot show this: there the answer comes from the same process. Each write of a
whole exchange fails once, either before the server saw the commit or after it stored
it. See `backend/tests/exchange/test_postgres.py` for `EXCHANGE_TEST_DATABASE`.
"""

import os
import sqlite3
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import pytest

import test_worker as bench
from app.services.exchange import operations, postgres
from app.services.exchange.store import Unavailable, sha
from offers import OfferError
from test_worker import LIFE, ORG, W

FOLDER = os.environ.get("EXCHANGE_TEST_DATABASE")
pytestmark = pytest.mark.skipif(not FOLDER, reason="needs a real PostgreSQL")
ADMIN, SERVICE = (Path(FOLDER or "/") / f"{n}.json" for n in ("admin", "service"))
# How many writes one exchange and its withdrawal take. The last test checks it.
WRITES = 23


class Honest(bench.Far):
    """Connectors that only find a request which really was sent."""

    def __init__(self, patch):
        super().__init__(patch)
        self.sent = Counter()

    def _remote(self, name, journal, intent, ident, result):
        kind = "transfer" if name == "reopen" else name
        with W.agreements.action(journal, intent) as ticket:
            if not ticket.existing:
                ticket.prepare()
                self.sent[kind] += 1
            if ticket.identity is None:
                if not self.sent[kind]:
                    raise OfferError("not listed")
                ticket.bind(ident)
        return result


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
    space = "t" + sha(str(tmp_path).encode())[:20]
    postgres.prepare(ADMIN, space, "service")
    monkeypatch.setattr(
        bench, "Store", lambda root: postgres.PostgresStore(SERVICE, space)
    )
    monkeypatch.setattr(bench, "Far", Honest)
    yield bench.Lab(tmp_path, monkeypatch)
    raw = postgres._open(ADMIN)
    raw.cursor().execute(f"DROP SCHEMA {space} CASCADE")
    raw.commit()
    raw.close()


def go_on(lab, until, rounds=30):
    """Repeat as the operator's loop does. Whether this step gets confirmed."""
    wait = 0
    for _ in range(rounds):
        if lab.states().get(until) == "confirmed":
            return True
        try:
            out, wait = lab.tick(wait=wait), 0
        except Unavailable:
            wait = 700  # until the lease has ended
            continue
        if out is None or out["outcome"] == "waiting":
            wait = 120
    return False


def withdraw(lab):
    for _ in range(2):
        try:
            return lab.withdraw()
        except sqlite3.OperationalError:  # the bench asks without the usual guard
            pass
    raise AssertionError("not withdrawn")


@pytest.mark.parametrize("how", ["unseen", "stored"])
@pytest.mark.parametrize("at", range(1, WRITES + 1))
def test_a_lost_answer_never_repeats_or_loses_anything(lab, monkeypatch, at, how):
    writes = Commits(monkeypatch, at, how)
    received = go_on(lab, "inspect")
    open_ = {k: s for k, s in lab.states().items() if s != "confirmed"}
    if not received:
        # The note "about to send" was stored, but nobody can prove that nothing was
        # sent. Only a person ends this, by withdrawing.
        assert how == "stored" and list(open_.values()) == ["prepared"], open_
        assert set(open_) <= {"negotiate", "transfer"}
        assert lab.far.sent[next(iter(open_))] == 0
    withdraw(lab)
    assert go_on(lab, "withdraw"), lab.states()
    assert writes.count >= at
    assert max(lab.far.sent.values(), default=0) <= 1
    assert lab.outbox.count() == lab.inbox.count() == int(received)
    operations.history(lab.store, ORG, lab.revision)  # replays every event


def test_the_number_of_writes_is_known(lab, monkeypatch):
    writes = Commits(monkeypatch)
    assert go_on(lab, "inspect")
    withdraw(lab)
    assert go_on(lab, "withdraw")
    assert writes.count == WRITES and lab.life == LIFE
