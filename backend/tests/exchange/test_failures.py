# SPDX-License-Identifier: MPL-2.0
"""A worker must be able to tell retry, refusal and defect apart."""

import sqlite3
import time

import pytest

from app.services.exchange import claims as C
from app.services.exchange import operations as ops
from app.services.exchange import store as S
from app.services.exchange.store import Conflict, Store

from .test_claims import U1, neg_for, outbox, row
from .test_operations import EPOCH, make


def prepared(store, oid):
    k = C.claim(store, "alpha", oid, "w1", EPOCH, 1000)
    k.prepare(row(store, "alpha", oid)["intent"], 1000)
    return k


def test_clock_far_ahead_is_refused_before_it_is_recorded(tmp_path):
    store, blobs, oid, pins = make(tmp_path)
    for now in (int(time.time()) + 3600, int(time.time() * 1000), (1 << 53) - 1):
        with pytest.raises(Conflict, match="invalid clock"):
            C.claim(store, "alpha", oid, "w1", EPOCH, now)
    now = int(time.time())
    assert C.claim(store, "alpha", oid, "w1", EPOCH, now).fence == 1


def test_busy_store_is_retryable_not_a_conflict(tmp_path, monkeypatch):
    store, blobs, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    k = prepared(store, neg)
    monkeypatch.setattr(S, "BUSY_MS", 20)
    with store.tx():
        for call in (
            lambda: k.bind(U1, 1000),
            lambda: C.claim(store, "alpha", neg, "w2", EPOCH, 5000),
            lambda: ops.open_epoch(store, "alpha", "0" * 64, {"x": 1}, 5000),
            lambda: make(tmp_path, store=store, blobs=blobs),
        ):
            with pytest.raises(S.Unavailable) as caught:
                call()
            assert isinstance(caught.value.__cause__, sqlite3.OperationalError)
    k.bind(U1, 1000)
    assert row(store, "alpha", neg)["state"] == "bound"


def test_duplicate_remote_object_is_named(tmp_path):
    store, blobs, first, _ = make(tmp_path)
    second = make(tmp_path, case="five-json", store=store, blobs=blobs)[2]
    prepared(store, neg_for(store, "alpha", first)).bind(U1, 1000)
    with pytest.raises(Conflict, match="duplicate remote"):
        prepared(store, neg_for(store, "alpha", second)).bind(U1, 1000)


def test_defects_keep_their_cause(tmp_path, monkeypatch):
    store, _, oid, _ = make(tmp_path)
    k = C.claim(store, "alpha", oid, "w1", EPOCH, 1000)
    monkeypatch.setattr(C, "record", lambda *a: 1 / 0)
    with pytest.raises(Conflict) as caught:
        k.renew(1000)
    assert isinstance(caught.value.__cause__, ZeroDivisionError)


@pytest.mark.parametrize("reason", ["conflict", "rejected"])
def test_ended_operation_is_not_reported_as_scheduled(tmp_path, reason):
    store, blobs, oid, _ = make(tmp_path)
    C.claim(store, "alpha", oid, "w1", EPOCH, 1000).block(1000, reason)
    assert row(store, "alpha", oid)["state"] == reason
    assert outbox(store, "alpha", oid) is None
    with pytest.raises(Conflict, match="operation ended"):
        make(tmp_path, store=store, blobs=blobs, now=2000)


@pytest.mark.parametrize("trigger", ["events_no_delete", "revisions_no_update"])
def test_neutralised_trigger_is_refused(tmp_path, trigger):
    store = make(tmp_path)[0]
    action, table = (
        ("DELETE", "events") if "delete" in trigger else ("UPDATE", "revisions")
    )
    db = sqlite3.connect(store.path)
    db.executescript(
        f"DROP TRIGGER {trigger};"
        f"CREATE TRIGGER {trigger} BEFORE {action} ON {table} BEGIN SELECT 1; END;"
    )
    db.close()
    with pytest.raises(sqlite3.DatabaseError, match="schema"):
        Store(tmp_path.resolve())


def test_permanent_database_fault_is_not_called_retryable(tmp_path):
    store, _, oid, _ = make(tmp_path)
    store.path.chmod(0o400)
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            C.claim(store, "alpha", oid, "w1", EPOCH, 1000)
    finally:
        store.path.chmod(0o600)


def test_unreadable_text_is_not_attached_to_the_error():
    with pytest.raises(Conflict) as caught:
        S.parse('{"token": "secret-canary')
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_clock_allowance_cannot_outlast_a_default_lease(tmp_path):
    store, _, oid, _ = make(tmp_path)
    assert ops.SKEW < 180
    now = int(time.time())
    C.claim(store, "alpha", oid, "w1", EPOCH, now)
    for ahead, why in ((ops.SKEW, "leased"), (181, "invalid clock")):
        with pytest.raises(Conflict, match=why):
            C.claim(store, "alpha", oid, "w2", EPOCH, now + ahead)
