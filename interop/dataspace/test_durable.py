# SPDX-License-Identifier: MPL-2.0
"""The durable claim drives the unchanged negotiation and transfer code."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import agreements  # noqa: E402
import journal  # noqa: E402
import transfers  # noqa: E402
from offers import OfferError  # noqa: E402
from app.services.exchange import claims as C  # noqa: E402
from tests.exchange.test_claims import U1, U2, neg_for, remote, row  # noqa: E402
from tests.exchange.test_operations import EPOCH, make  # noqa: E402

T = 1000
AGREEMENT = {"buyerAgreementId": U1}


class Remote:
    """One connector side: what it lists, and every creating POST it received."""

    def __init__(self, monkeypatch, kind):
        self.module = agreements if kind == "negotiate" else transfers
        self.kind, self.listed, self.posts, self.lose_reply = kind, None, 0, False
        monkeypatch.setattr(agreements, "request", lambda offer: {})
        monkeypatch.setattr(
            agreements,
            "_consumer",
            lambda *a: self.listed and {"@id": self.listed},
        )
        monkeypatch.setattr(transfers, "_mine", lambda *a: self.listed)
        monkeypatch.setattr(self.module, "_m", self.post)

    def post(self, *args, **kwargs):
        self.posts += 1
        self.listed = U2
        if self.lose_reply:
            raise OfferError("lost reply")
        return {"@type": "IdResponse", "@id": U2}

    def start(self, durable, intent, reconcile_only=False):
        with journal.action(durable, intent) as ticket:
            if self.kind == "negotiate":
                return agreements._start(
                    None, "buyer", {"assetId": "a"}, ticket, reconcile_only
                )
            return transfers._start(None, AGREEMENT, ticket, reconcile_only)


@pytest.fixture(params=["negotiate", "transfer"])
def case(request, tmp_path, monkeypatch):
    store, _, oid, _ = make(tmp_path)
    op = neg_for(store, "alpha", oid)
    if request.param == "transfer":
        op = remote(store, "alpha", op, T, "buyerNegotiationId", U1)
    return (
        store,
        op,
        row(store, "alpha", op)["intent"],
        Remote(monkeypatch, request.param),
    )


def worker(store, op, now=T, who="w1", ttl=180):
    claim = C.claim(store, "alpha", op, who, EPOCH, now, ttl)
    return journal.Durable(claim, now=lambda: now)


def test_one_post_is_prepared_then_bound(case):
    store, op, intent, far = case
    d = worker(store, op)
    assert far.start(d, intent) == U2 and far.start(d, intent) == U2
    assert far.posts == 1
    r = row(store, "alpha", op)
    assert (r["state"], r["remote"]) == ("bound", U2)


def test_lost_reply_is_reconciled_by_another_worker(case):
    store, op, intent, far = case
    far.lose_reply = True
    with pytest.raises(OfferError, match="unknown"):
        far.start(worker(store, op, ttl=10), intent)
    assert row(store, "alpha", op)["state"] == "prepared"
    later = T + 1000
    assert far.start(worker(store, op, later, "w2"), intent) == U2
    assert far.posts == 1 and row(store, "alpha", op)["remote"] == U2


def test_absence_never_authorises_a_second_post(case):
    store, op, intent, far = case
    far.lose_reply = True
    with pytest.raises(OfferError):
        far.start(worker(store, op), intent)
    far.listed = None
    with pytest.raises(OfferError, match="refusing to reissue"):
        far.start(worker(store, op, T + 1000, "w2"), intent)
    assert far.posts == 1 and row(store, "alpha", op)["state"] == "prepared"


def test_replaced_worker_cannot_send(case):
    store, op, intent, far = case
    stale = worker(store, op, ttl=10)
    worker(store, op, T + 10, "w2")
    stale._now = lambda: T + 11
    with pytest.raises(OfferError, match="lease lost"):
        far.start(stale, intent)
    assert far.posts == 0


def test_full_lease_remains_when_the_request_is_sent(case):
    store, op, intent, far = case
    d = worker(store, op, ttl=20)
    d._now = lambda: T + 19
    seen = []
    send = far.post
    far.module._m = lambda *a, **k: (
        seen.append(row(store, "alpha", op)["until_at"] - (T + 19)),
        send(*a, **k),
    )[1]
    far.start(d, intent)
    assert seen == [journal.LEASE]


def test_changed_intent_and_wrong_step_refused(case):
    store, op, intent, far = case
    d = worker(store, op)
    other = "transfer" if far.kind == "negotiate" else "negotiate"
    for bad in ({**intent, "extra": 1}, {**intent, "operation": other}):
        with pytest.raises(OfferError, match="intent mismatch"):
            far.start(d, bad)
    assert far.posts == 0


def test_lease_outlives_the_transport_timeout():
    import inspect
    import re
    import transport

    limits = re.findall(r"timeout=(\d+)", inspect.getsource(transport))
    assert limits and journal.LEASE > max(map(int, limits))


def test_the_search_for_tokens_starts_again_when_a_file_vanishes(tmp_path, monkeypatch):
    import qualify_durable

    (tmp_path / "a.db").write_bytes(b"old")
    (tmp_path / "b.db-wal").write_bytes(b"token")
    real = Path.read_bytes

    def read(path):
        if path.name == "b.db-wal":  # SQLite moves its content and removes it
            (tmp_path / "a.db").write_bytes(b"old token")
            path.unlink()
        return real(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    assert qualify_durable.contents(tmp_path) == [b"old token"]
