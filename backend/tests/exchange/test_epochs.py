# SPDX-License-Identifier: MPL-2.0
"""A connector that lost its state opens a new epoch; reviewed revisions survive it."""

import sqlite3

import pytest

from app.services.exchange import claims as C
from app.services.exchange import operations as ops
from app.services.exchange.store import Conflict, sha

from .test_claims import U1, U2, local, neg_for, outbox, remote, row
from .test_operations import EPOCH, approve, make, parts

NEXT = sha(b"connector restarted empty")
WHY = {"supplier": "restarted", "offers": 0}


def switch(store, epoch=NEXT, now=2000, why=WHY):
    return ops.open_epoch(store, "alpha", epoch, why, now)


def resubmit(store, blobs, now=2000, epoch=NEXT):
    order, product, pins = parts()
    approval = approve(pins, reason="connector state lost")
    return ops.submit(store, blobs, "alpha", order, product, pins, approval, epoch, now)


def withdraw(store, pins, now=1000):
    with store.tx() as c:
        return ops.enqueue(
            c, "alpha", pins["revision"], "withdraw", {"why": "stop"}, EPOCH, now
        )


def test_new_epoch_restarts_chain_and_keeps_old_history(tmp_path):
    store, blobs, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    k = C.claim(store, "alpha", neg, "w1", EPOCH, 1000, 10)
    k.prepare(row(store, "alpha", neg)["intent"], 1000)
    k.bind(U1, 1000)
    before = ops.history(store, "alpha", pins["revision"])["events"]
    assert switch(store) == [neg]
    lost = row(store, "alpha", neg)
    assert (lost["state"], lost["remote"]) == ("remote_lost", U1)
    again = resubmit(store, blobs)
    after = ops.history(store, "alpha", pins["revision"])
    assert after["events"][: len(before)] == before
    assert after["events"][len(before)]["details"] == {"epoch": NEXT}
    kinds = [o["kind"] for o in after["operations"]]
    assert kinds == ["store", "discover", "offer", "negotiate", "store"]
    assert again != oid and row(store, "alpha", again)["epoch"] == NEXT


def test_epoch_change_reaches_every_revision_of_the_organisation(tmp_path):
    store, blobs, first, _ = make(tmp_path)
    second = make(tmp_path, case="five-json", store=store, blobs=blobs)[2]
    other = make(tmp_path, org="beta", store=store, blobs=blobs)[2]
    assert set(switch(store)) == {first, second}
    assert outbox(store, "alpha", first) is outbox(store, "alpha", second) is None
    assert row(store, "beta", other)["state"] == "requested"


def test_unattested_or_retired_epoch_is_refused(tmp_path):
    store, blobs, oid, _ = make(tmp_path)
    with pytest.raises(Conflict, match="epoch is not current"):
        resubmit(store, blobs)
    switch(store)
    with pytest.raises(Conflict, match="epoch is not current"):
        resubmit(store, blobs, epoch=EPOCH)
    with pytest.raises(Conflict, match="epoch already retired"):
        switch(store, EPOCH)
    with pytest.raises(Conflict, match="invalid reason"):
        switch(store, sha(b"third"), why={})
    assert switch(store, now=2001) == []


def test_epoch_waits_for_requests_that_may_be_in_flight(tmp_path):
    store, _, oid, _ = make(tmp_path)
    C.claim(store, "alpha", oid, "w1", EPOCH, 1000, 10)
    with pytest.raises(Conflict, match="still leased"):
        switch(store, now=1009)
    assert row(store, "alpha", oid)["state"] == "requested"
    assert switch(store, now=1010) == [oid]


def test_delivered_product_is_inspected_across_epochs(tmp_path):
    store, _, oid, _ = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    tr = remote(store, "alpha", neg, 1000, "buyerNegotiationId", U1)
    rc = remote(store, "alpha", tr, 1000, "transferId", U2)
    ins = local(store, "alpha", rc, 1000)
    assert switch(store) == []
    assert local(store, "alpha", ins, 2000) is None


def test_a_worker_cannot_declare_remote_loss(tmp_path):
    store, _, oid, _ = make(tmp_path)
    k = C.claim(store, "alpha", oid, "w1", EPOCH, 1000)
    with pytest.raises(Conflict, match="invalid reason"):
        k.block(1000, "remote_lost")


def test_withdrawn_revision_is_never_offered_again(tmp_path):
    store, blobs, oid, pins = make(tmp_path)
    neg_for(store, "alpha", oid)
    w = withdraw(store, pins)
    local(store, "alpha", w, 1000)
    switch(store)
    with pytest.raises(Conflict, match="revision withdrawn"):
        resubmit(store, blobs)


@pytest.mark.parametrize("sql", ["DELETE FROM epochs", "UPDATE epochs SET at=0"])
def test_epochs_are_append_only(tmp_path, sql):
    store = make(tmp_path)[0]
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with store.tx() as c:
            c.execute(sql)
