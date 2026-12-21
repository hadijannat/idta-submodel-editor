# SPDX-License-Identifier: MPL-2.0
"""Withdrawal is reachable once a registration may exist and nothing can republish after it."""

import pytest

from app.services.exchange import claims as C
from app.services.exchange import operations as ops
from app.services.exchange.store import Conflict

from .test_claims import U1, U2, local, neg_for, outbox, remote, row, to_offer
from .test_operations import EPOCH, make

T = 1000


def withdraw(store, pins, now=T, why="stop"):
    with store.tx() as c:
        return ops.enqueue(
            c, "alpha", pins["revision"], "withdraw", {"why": why}, EPOCH, now
        )


def claim(store, oid, now=T, ttl=180, who="w1"):
    return C.claim(store, "alpha", oid, who, EPOCH, now, ttl)


def test_refused_before_any_registration(tmp_path):
    store, _, oid, pins = make(tmp_path)
    with pytest.raises(Conflict, match="unknown operation"):
        withdraw(store, pins)
    twin = local(store, "alpha", oid, T)
    withdraw(store, pins)
    assert row(store, "alpha", twin)["state"] == "superseded"


def test_live_offer_without_buyer(tmp_path):
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    w = withdraw(store, pins)
    assert withdraw(store, pins) == w
    assert row(store, "alpha", neg)["state"] == "superseded"
    assert outbox(store, "alpha", neg) is None
    with pytest.raises(Conflict):
        claim(store, neg)
    assert claim(store, w).finish({"withdrawn": True}, T) is None


def test_waits_for_a_worker_that_may_be_publishing(tmp_path):
    store, _, oid, pins = make(tmp_path)
    offer = to_offer(store, "alpha", oid)
    k = claim(store, offer, ttl=10)
    w = withdraw(store, pins)
    with pytest.raises(Conflict, match="still leased"):
        claim(store, w, T + 9)
    assert k.finish({"o": 1}, T + 9) is None  # recorded, but schedules nothing
    assert row(store, "alpha", offer)["state"] == "confirmed"
    assert claim(store, w, T + 9).finish({"withdrawn": True}, T + 9) is None
    kinds = [
        o["kind"] for o in ops.history(store, "alpha", pins["revision"])["operations"]
    ]
    assert kinds == ["store", "discover", "offer", "withdraw"]


def test_dead_publisher_is_superseded_when_its_lease_ends(tmp_path):
    store, _, oid, pins = make(tmp_path)
    offer = to_offer(store, "alpha", oid)
    k = claim(store, offer, ttl=10)
    w = withdraw(store, pins)
    with pytest.raises(Conflict, match="withdrawal requested"):
        claim(store, offer, T + 10, who="w2")
    claim(store, w, T + 10)
    assert row(store, "alpha", offer)["state"] == "superseded"
    with pytest.raises(Conflict):
        k.finish({"o": 1}, T + 11)


def test_leased_negotiation_cannot_prepare_after_withdrawal(tmp_path):
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    k = claim(store, neg)
    withdraw(store, pins)
    with pytest.raises(Conflict, match="withdrawal requested"):
        k.prepare(row(store, "alpha", neg)["intent"], T)


@pytest.mark.parametrize("bound", [False, True])
def test_uncertain_remote_work_stays_open_for_reconciliation(tmp_path, bound):
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    k = claim(store, neg, ttl=10)
    k.prepare(row(store, "alpha", neg)["intent"], T)
    if bound:
        k.bind(U1, T)
    w = withdraw(store, pins)
    claim(store, w, T + 10)
    assert row(store, "alpha", neg)["state"] == ("bound" if bound else "prepared")
    k2 = claim(store, neg, T + 10, who="w2")
    if not bound:
        k2.bind(U1, T + 10)
    assert k2.finish({"buyerNegotiationId": U1}, T + 10) is None
    assert row(store, "alpha", neg)["state"] == "confirmed"


def test_withdrawal_waits_for_reconciliation_before_it_is_confirmed(tmp_path):
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    claim(store, neg, ttl=10).prepare(row(store, "alpha", neg)["intent"], T)
    w = claim(store, withdraw(store, pins), T + 10)
    with pytest.raises(Conflict, match="unreconciled"):
        w.finish({"withdrawn": True}, T + 10)
    k = claim(store, neg, T + 10, who="w2")
    k.bind(U1, T + 10)
    k.finish({"buyerNegotiationId": U1}, T + 10)
    assert w.finish({"withdrawn": True}, T + 11) is None


def test_undelivered_transfer_is_not_fetched_after_withdrawal(tmp_path):
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    tr = remote(store, "alpha", neg, T, "buyerNegotiationId", U1)
    rc = remote(store, "alpha", tr, T, "transferId", U2)
    withdraw(store, pins)
    assert row(store, "alpha", rc)["state"] == "superseded"


def test_product_already_being_received_can_still_be_inspected(tmp_path):
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    tr = remote(store, "alpha", neg, T, "buyerNegotiationId", U1)
    k = claim(store, remote(store, "alpha", tr, T, "transferId", U2))
    withdraw(store, pins)
    ins = k.finish({"received": True}, T)
    assert row(store, "alpha", ins)["kind"] == "inspect"
    assert local(store, "alpha", ins, T) is None


def test_delayed_step_is_superseded_before_it_is_due(tmp_path):
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    claim(store, neg).release(T, delay=500)
    withdraw(store, pins, T + 1)
    assert row(store, "alpha", neg)["state"] == "superseded"


@pytest.mark.parametrize("reason", ["conflict", "rejected"])
def test_withdrawal_can_be_delayed_but_never_abandoned(tmp_path, reason):
    store, _, oid, pins = make(tmp_path)
    neg_for(store, "alpha", oid)
    w = withdraw(store, pins)
    k = claim(store, w)
    with pytest.raises(Conflict, match="withdrawal must be completed"):
        k.block(T, reason)
    k.release(T, delay=60)
    assert claim(store, w, T + 60).finish({"withdrawn": True}, T + 60) is None


def test_renewals_cannot_hold_back_withdrawal(tmp_path):
    store, _, oid, pins = make(tmp_path)
    k = claim(store, to_offer(store, "alpha", oid), ttl=10)
    k.renew(T, 20)
    w = withdraw(store, pins)
    with pytest.raises(Conflict, match="withdrawal requested"):
        k.renew(T + 1, 180)
    assert claim(store, w, T + 20).fence == 1


def test_offer_can_be_deleted_while_a_negotiation_is_reconciled(tmp_path):
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    claim(store, neg).prepare(row(store, "alpha", neg)["intent"], T)
    k = claim(store, withdraw(store, pins))
    with pytest.raises(Conflict, match="unreconciled"):
        k.finish({"withdrawn": True}, T)


def test_withdrawn_revision_is_not_reported_as_scheduled(tmp_path):
    store, blobs, oid, pins = make(tmp_path)
    neg_for(store, "alpha", oid)
    withdraw(store, pins)
    with pytest.raises(Conflict, match="revision withdrawn"):
        make(tmp_path, store=store, blobs=blobs)
