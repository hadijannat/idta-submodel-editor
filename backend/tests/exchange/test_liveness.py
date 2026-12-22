# SPDX-License-Identifier: MPL-2.0
"""A requested withdrawal can always be completed, also after a connector restart."""

import sqlite3

import pytest

from app.services.exchange import claims as C
from app.services.exchange import operations as ops
from app.services.exchange.store import Conflict

from .test_claims import U1, local, neg_for, row, to_offer
from .test_epochs import NEXT, resubmit, switch
from .test_operations import EPOCH, make

T = 1000
DONE = {"withdrawn": True}


def withdraw(store, pins, now=T, epoch=EPOCH):
    with store.tx() as c:
        return ops.enqueue(
            c, "alpha", pins["revision"], "withdraw", {"why": "stop"}, epoch, now
        )


def claim(store, oid, now=T, ttl=180, who="w1", epoch=EPOCH):
    return C.claim(store, "alpha", oid, who, epoch, now, ttl)


@pytest.mark.parametrize("dead", [False, True], ids=["live", "expired"])
@pytest.mark.parametrize("state", ["unsent", "sent", "bound"])
def test_withdrawal_completes_around_an_uncertain_negotiation(tmp_path, state, dead):
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    k = claim(store, neg, ttl=10)
    k.prepare(row(store, "alpha", neg)["intent"], T)
    if state == "bound":
        k.bind(U1, T)
    w = claim(store, withdraw(store, pins))
    with pytest.raises(Conflict, match="unreconciled"):
        w.finish(DONE, T)
    now = T + 1
    if dead:
        now = T + 10
        k = claim(store, neg, now, who="w2")
    if state == "unsent":
        k.block(now, "conflict")
    else:
        if state == "sent":
            k.bind(U1, now)
        assert k.finish({"buyerNegotiationId": U1}, now) is None
    assert w.finish(DONE, now) is None


def test_pending_withdrawal_survives_a_connector_restart(tmp_path):
    store, blobs, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    claim(store, neg, ttl=10).prepare(row(store, "alpha", neg)["intent"], T)
    w = withdraw(store, pins)
    assert switch(store) == [neg]
    assert withdraw(store, pins, 2000, NEXT) == w
    assert claim(store, w, 2000).finish(DONE, 2000) is None
    assert withdraw(store, pins, 2000, NEXT) == w
    with pytest.raises(Conflict, match="revision withdrawn"):
        resubmit(store, blobs)


@pytest.mark.parametrize("again", [False, True], ids=["old-only", "resubmitted"])
def test_revision_offered_before_a_restart_can_be_withdrawn_after_it(tmp_path, again):
    store, blobs, oid, pins = make(tmp_path)
    neg_for(store, "alpha", oid)
    switch(store)
    new = resubmit(store, blobs) if again else None
    w = withdraw(store, pins, 2000, NEXT)
    if again:
        assert row(store, "alpha", new)["state"] == "superseded"
    assert claim(store, w, 2000, epoch=NEXT).finish(DONE, 2000) is None


def test_a_withdrawal_waits_for_a_worker_that_is_storing(tmp_path):
    store, blobs, oid, pins = make(tmp_path)
    neg_for(store, "alpha", oid)
    switch(store)
    k = claim(store, resubmit(store, blobs), 2000, epoch=NEXT, ttl=600)
    w = withdraw(store, pins, 2000, NEXT)
    with pytest.raises(Conflict, match="still leased"):
        claim(store, w, 2000, epoch=NEXT)
    with pytest.raises(Conflict, match="withdrawal requested"):
        k.renew(2000, 600)
    # Stopping halfway would leave a hole. It may end, but nothing follows it.
    assert k.finish({"s": 1}, 2000) is None
    assert claim(store, w, 2000, epoch=NEXT).finish(DONE, 2000) is None


def test_failed_discovery_can_be_withdrawn(tmp_path):
    store, _, oid, pins = make(tmp_path)
    with pytest.raises(Conflict, match="unknown operation"):
        withdraw(store, pins)
    twin = local(store, "alpha", oid, T)
    claim(store, twin).block(T, "conflict")
    assert claim(store, withdraw(store, pins)).finish(DONE, T) is None


def test_withdrawal_waits_for_a_worker_that_may_be_registering(tmp_path):
    store, _, oid, pins = make(tmp_path)
    twin = local(store, "alpha", oid, T)
    k = claim(store, twin, ttl=10)
    w = withdraw(store, pins)
    with pytest.raises(Conflict, match="still leased"):
        claim(store, w)
    assert k.finish({"registered": True}, T) is None
    assert claim(store, w).finish(DONE, T) is None


def test_only_one_withdrawal_exists_for_a_revision(tmp_path):
    store, _, oid, pins = make(tmp_path)
    to_offer(store, "alpha", oid)
    withdraw(store, pins)
    switch(store)
    withdraw(store, pins, 2000, NEXT)
    history = ops.history(store, "alpha", pins["revision"])["operations"]
    assert [o["kind"] for o in history].count("withdraw") == 1


def test_the_database_itself_refuses_a_second_withdrawal(tmp_path):
    store, _, oid, pins = make(tmp_path)
    to_offer(store, "alpha", oid)
    withdraw(store, pins)
    with store.tx() as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO operations SELECT org, 'other', revision, kind, intent,"
            " 'epoch-later', state, 0, NULL, NULL, NULL, NULL, created, updated, 0"
            " FROM operations WHERE kind = 'withdraw'"
        )
