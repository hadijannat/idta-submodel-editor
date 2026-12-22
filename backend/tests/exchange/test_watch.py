# SPDX-License-Identifier: MPL-2.0
"""What a worker reads to learn which of the partner's requests concern it."""

import pytest

from app.services.exchange import claims as C
from app.services.exchange import operations as O
from app.services.exchange.store import Conflict, sha

from .test_claims import U1, U2, local, neg_for, remote
from .test_operations import EPOCH, make

T, WHY = 1000, {"by": "qa", "because": "the supplier has new keys"}
U3 = "11111111-1111-4111-8111-111111111111"
OTHER = sha(b"another connector")


def withdraw(store, rev, now=T):
    with store.tx() as c:
        return O.enqueue(c, "alpha", rev, "withdraw", {"why": "qa"}, EPOCH, now)


def seen(store, rev):
    with store.tx(False) as c:
        return O.remotes(c, "alpha", rev, EPOCH)


@pytest.fixture
def made(tmp_path):
    store, _, oid, pins = make(tmp_path)
    return store, pins["revision"], oid


def test_nothing_is_watched_before_the_offer_is_confirmed(made):
    store, rev, oid = made
    assert O.expecting(store, "alpha", EPOCH) == []
    assert O.on_offer(store, "alpha", EPOCH) == (set(), set())
    neg_for(store, "alpha", oid)
    (one,) = O.expecting(store, "alpha", EPOCH)
    assert one["revision"] == rev and one["negotiate"]["state"] == "requested"
    assert one["transfer"] is None
    assert O.on_offer(store, "alpha", EPOCH) == ({rev}, {rev})


def test_the_ids_of_every_request_are_known_and_watching_ends_with_the_file(made):
    store, rev, oid = made
    neg = neg_for(store, "alpha", oid)
    tr = remote(store, "alpha", neg, T, "buyerNegotiationId", U1)
    rc = remote(store, "alpha", tr, T, "transferId", U2)
    again = O.retry(store, "alpha", tr, WHY, T)
    second = remote(store, "alpha", again, T, "transferId", U3)
    known = {"negotiate": {U1}, "transfer": {U2, U3}}
    assert seen(store, rev) == known
    (one,) = O.expecting(store, "alpha", EPOCH)
    assert one["transfer"]["id"] == again
    assert second != rc
    local(store, "alpha", second, T)
    assert O.expecting(store, "alpha", EPOCH) == []


def test_another_connector_or_company_has_nothing_to_watch(made):
    store, rev, oid = made
    remote(store, "alpha", neg_for(store, "alpha", oid), T, "buyerNegotiationId", U1)
    for org, life in (("alpha", OTHER), ("beta", EPOCH)):
        assert O.expecting(store, org, life) == []
        assert O.on_offer(store, org, life) == (set(), set())
        assert not any(O.relied_on(store, org, life).values())


def test_a_withdrawn_offer_may_stand_until_it_is_ended(made):
    store, rev, oid = made
    neg_for(store, "alpha", oid)
    gone = withdraw(store, rev)
    assert O.expecting(store, "alpha", EPOCH) == []
    # Asked for, not done: the connector may still show it, and need not.
    assert O.on_offer(store, "alpha", EPOCH) == (set(), {rev})
    held = C.claim(store, "alpha", gone, "w", EPOCH, T)
    held.finish({"done": True}, T)
    assert O.on_offer(store, "alpha", EPOCH) == (set(), set())


def test_only_what_is_still_needed_must_be_on_the_buyers_connector(made):
    store, rev, oid = made
    neg = neg_for(store, "alpha", oid)
    needed = lambda: O.relied_on(store, "alpha", EPOCH)  # noqa: E731
    assert needed() == {"negotiate": set(), "transfer": set()}
    tr = remote(store, "alpha", neg, T, "buyerNegotiationId", U1)
    assert needed() == {"negotiate": {U1}, "transfer": set()}
    remote(store, "alpha", tr, T, "transferId", U2)
    assert needed() == {"negotiate": {U1}, "transfer": {U2}}
    again = O.retry(store, "alpha", tr, WHY, T)
    assert needed() == {"negotiate": {U1}, "transfer": set()}  # the former one is over
    rc = remote(store, "alpha", again, T, "transferId", U3)
    assert needed() == {"negotiate": {U1}, "transfer": {U3}}
    local(store, "alpha", rc, T)
    assert needed() == {"negotiate": set(), "transfer": set()}  # the file is here


def test_nothing_is_needed_after_a_withdrawal(made):
    store, rev, oid = made
    remote(store, "alpha", neg_for(store, "alpha", oid), T, "buyerNegotiationId", U1)
    withdraw(store, rev)
    assert not any(O.relied_on(store, "alpha", EPOCH).values())


@pytest.mark.parametrize("read", (O.expecting, O.on_offer, O.relied_on))
def test_a_lifetime_that_is_none_is_refused(made, read):
    with pytest.raises(Conflict):
        read(made[0], "alpha", "not a digest")
