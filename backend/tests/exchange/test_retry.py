# SPDX-License-Identifier: MPL-2.0
"""Asking again for a request that the connector has ended."""

import pytest

from app.services.exchange import claims as C
from app.services.exchange import operations as O
from app.services.exchange.store import Conflict, canonical, sha
from .test_claims import U1, U2, local, neg_for, remote, row
from .test_operations import EPOCH, make

T, WHY = 1000, {"by": "qa", "because": "supplier was down"}


@pytest.fixture
def ended(tmp_path):
    """A negotiation that was bound and then ended remotely."""
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    end(store, neg, U1)
    return store, neg, pins["revision"]


def end(store, oid, ident):
    k = C.claim(store, "alpha", oid, "w", EPOCH, T)
    k.prepare(row(store, "alpha", oid)["intent"], T)
    k.bind(ident, T)
    k.block(T, "rejected")


def test_a_retry_is_a_new_operation_beside_the_ended_one(ended):
    store, neg, rev = ended
    new = O.retry(store, "alpha", neg, WHY, T)
    old, again = row(store, "alpha", neg), row(store, "alpha", new)
    assert new != neg and (old["state"], old["remote"]) == ("rejected", U1)
    assert (again["state"], again["attempt"]) == ("requested", 1)
    assert again["intent"] == old["intent"]
    asked = [e for e in O.history(store, "alpha", rev)["events"] if e["id"] == new]
    assert asked[0]["details"]["retryOf"] == neg and asked[0]["details"]["why"] == WHY
    assert O.retry(store, "alpha", neg, {"by": "other"}, T) == new  # once


def test_the_chain_continues_from_the_attempt_that_succeeded(ended):
    store, neg, _ = ended
    new = O.retry(store, "alpha", neg, WHY, T)
    end(store, new, U2)
    third = O.retry(store, "alpha", new, WHY, T)
    assert row(store, "alpha", third)["attempt"] == 2
    u3 = "11111111-1111-4111-8111-111111111111"
    tr = remote(store, "alpha", third, T, "buyerNegotiationId", u3)
    end(store, tr, U1)
    tr2 = O.retry(store, "alpha", tr, WHY, T)
    rc = remote(store, "alpha", tr2, T, "transferId", U2)
    assert row(store, "alpha", rc)["intent"]["prior"] == tr2
    assert row(store, "alpha", local(store, "alpha", rc, T))["kind"] == "inspect"


def test_only_a_proven_end_can_be_retried(tmp_path):
    store, _, oid, _ = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    k = C.claim(store, "alpha", neg, "w", EPOCH, T)
    intent = row(store, "alpha", neg)["intent"]
    steps = (lambda: k.prepare(intent, T), lambda: k.bind(U1, T))
    for change in (lambda: None, *steps):
        change()
        with pytest.raises(Conflict, match="not an ended request"):
            O.retry(store, "alpha", neg, WHY, T)
    tr = k.finish({"buyerNegotiationId": U1}, T)
    with pytest.raises(Conflict, match="not an ended request"):
        O.retry(store, "alpha", oid, WHY, T)
    # An agreement whose file has arrived is never made again: see `test_sides.py`.
    local(store, "alpha", remote(store, "alpha", tr, T, "transferId", U2), T)
    with pytest.raises(Conflict, match="already received"):
        O.retry(store, "alpha", neg, WHY, T)


def test_an_unknown_outcome_is_never_retried(tmp_path):
    store, _, oid, _ = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    k = C.claim(store, "alpha", neg, "w", EPOCH, T)
    k.prepare(row(store, "alpha", neg)["intent"], T)
    k.block(T, "conflict")
    with pytest.raises(Conflict, match="not an ended request"):
        O.retry(store, "alpha", neg, WHY, T)


def test_no_retry_for_a_withdrawn_or_lost_revision(ended):
    store, neg, rev = ended
    with pytest.raises(Conflict, match="unknown operation"):
        O.retry(store, "beta", neg, WHY, T)
    for why in ({}, None, "text", {"x": 1.5}):
        with pytest.raises(Conflict):
            O.retry(store, "alpha", neg, why, T)
    with pytest.raises(Conflict, match="clock"):
        O.retry(store, "alpha", neg, WHY, T - 1)
    with store.tx() as c:
        O.enqueue(c, "alpha", rev, "withdraw", {"why": "x"}, EPOCH, T)
    with pytest.raises(Conflict, match="withdrawn"):
        O.retry(store, "alpha", neg, WHY, T)
    O.open_epoch(store, "alpha", sha(b"next"), {"observed": "restart"}, T)
    with pytest.raises(Conflict, match="epoch"):
        O.retry(store, "alpha", neg, WHY, T)


def test_a_withdrawal_ends_a_waiting_retry(ended):
    store, neg, rev = ended
    new = O.retry(store, "alpha", neg, WHY, T)
    with store.tx() as c:
        w = O.enqueue(c, "alpha", rev, "withdraw", {"why": "x"}, EPOCH, T)
    assert row(store, "alpha", new)["state"] == "superseded"
    assert local(store, "alpha", w, T) is None


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE operations SET attempt = 0 WHERE id = :new",
        "UPDATE operations SET attempt = 2 WHERE id = :new",
        "UPDATE operations SET attempt = 1 WHERE id = :old",
    ],
)
def test_the_attempt_cannot_be_rewritten(ended, change):
    store, neg, rev = ended
    new = O.retry(store, "alpha", neg, WHY, T)
    try:
        with store.tx() as c:
            c.execute(change, {"new": new, "old": neg})
    except Exception:
        return  # the database itself refused
    with pytest.raises(Conflict, match="identity mismatch"):
        O.history(store, "alpha", rev)


@pytest.mark.parametrize("wrong", ["nothing", "live predecessor", "older attempt"])
def test_a_forged_retry_is_not_read(ended, wrong):
    """Written past `retry`, straight into the file."""
    store, neg, rev = ended
    second = O.retry(store, "alpha", neg, WHY, T)
    if wrong != "live predecessor":
        end(store, second, U2)
    new = O.opid("alpha", rev, "negotiate", EPOCH, 2)
    text = canonical(row(store, "alpha", neg)["intent"])
    details = {
        "kind": "negotiate",
        "intentSha256": sha(text.encode()),
        "epoch": EPOCH,
        "retryOf": neg if wrong == "older attempt" else second,
        "why": WHY,
    }
    with store.tx() as c:
        c.execute(
            "INSERT INTO operations (org, id, revision, kind, intent, epoch, state,"
            " created, updated, attempt) VALUES (?,?,?,'negotiate',?,?,'requested',?,?,2)",
            ("alpha", new, rev, text, EPOCH, T, T),
        )
        c.execute("INSERT INTO outbox (org, id, due) VALUES ('alpha',?,?)", (new, T))
        O.record(c, "alpha", new, T, "requested", details)
    if wrong == "nothing":  # so the refusals below have only one cause
        assert O.history(store, "alpha", rev)
        return
    with pytest.raises(Conflict):
        O.history(store, "alpha", rev)


def test_ids_of_first_attempts_are_unchanged():
    key = {"org": "a", "revision": EPOCH, "kind": "store", "epoch": EPOCH}
    assert O.opid("a", EPOCH, "store", EPOCH) == sha(canonical(key).encode())
