# SPDX-License-Identifier: MPL-2.0
"""What the worker of one company decides, whichever side it is on."""

import inspect
import re
import sqlite3
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

import buyer as B
import delivery
import offers
import registry
import repository
import supplier as S
import transport
import worker as W
from app.services.exchange import claims, operations
from app.services.exchange.store import Store, Unavailable, canonical, sha
from inspection import signature
from inspection.ledger import Ledger
from offers import OfferError
from receipts import Desk
from simulated import LIFE, NEXT, SIDES, TOKEN, Lab
from transport import Transport, TransportError


class Wire(Transport):
    """A transport that records what was sent."""

    def __init__(self):
        self.sent, self._container, self._keys = [], "lab", None

    def request(self, method, url, body=b"", headers=None):
        self.sent.append((method, url))
        return 200, {}, b"{}"


@pytest.fixture
def lab(tmp_path, monkeypatch):
    return Lab(tmp_path, monkeypatch)


def down(*_args, **_kwargs):
    raise TransportError("down")


# --- the fence ---------------------------------------------------------------


def fenced(lab, ttl=180, role=None):
    side = lab.supplier
    item = operations.due(side.store, side.role, LIFE, lab.clock)[0]
    args = side.store, side.role, item["id"], "w", LIFE, lab.clock, ttl
    wire = Wire()
    return wire, W.Fenced(wire, claims.claim(*args), lambda: lab.clock, role)


def test_a_change_needs_more_lease_than_a_request_can_take(lab):
    wire, t = fenced(lab)
    lab.clock += 180 - W.MARGIN - 1
    t.request("POST", "http://supplier/x")
    lab.clock += 1
    for method in ("POST", "DELETE", "PUT", "PATCH"):
        with pytest.raises(TransportError, match="lease too short"):
            t.request(method, "http://supplier/x")
    t.request("GET", "http://supplier/x")
    assert [m for m, _ in wire.sent] == ["POST", "GET"]


def test_a_replaced_worker_can_no_longer_change_anything(lab):
    wire, t = fenced(lab, ttl=100)
    lab.clock += 100
    fenced(lab)  # a second worker takes over
    with pytest.raises(TransportError, match="lease lost"):
        t.request("DELETE", "http://supplier/offer")
    assert wire.sent == []


def test_the_fence_covers_the_transport_timeout_and_clock_skew():
    limits = re.findall(r"timeout=(\d+)", inspect.getsource(transport))
    assert limits and W.MARGIN >= max(map(int, limits)) + operations.SKEW
    assert W.GRACE > W.MARGIN and min([180, *W.TTL.values()]) > W.MARGIN


def test_a_worker_refuses_the_connector_of_the_other_side(lab):
    wire, t = fenced(lab, role="buyer")
    for url in (
        "http://supplier:8188/management/v3/assets",
        "http://SUPPLIER:8188/management/v3/assets",
        "http://x@supplier:8188/management/v3/assets",
        "http://denied:8188/management/v3/assets",
        "http://supplier:8185/public/../x",
    ):
        for method in ("GET", "POST"):
            with pytest.raises(TransportError, match="not our own"):
                t.request(method, url)
    assert wire.sent == []
    t.request("GET", delivery.AUD)  # where the buyer downloads
    t.request("GET", "http://buyer:8188/management/v3/assets")
    assert len(wire.sent) == 2


@pytest.mark.parametrize("role", SIDES)
def test_every_step_of_a_side_is_fenced_to_that_side(lab, role):
    """The simulation would notice too. This is the worker's own refusal."""
    company = getattr(lab, role)
    if role == "buyer":
        lab.upto("buyer", "store")
        lab.obtain()
    item = operations.due(company.store, role, LIFE, lab.clock)[0]
    args = company.store, role, item["id"], "w", LIFE, lab.clock
    w = W.Work(company.site, claims.claim(*args))
    other = SIDES[1 - SIDES.index(role)]
    for t in (w.connector, w.services):
        with pytest.raises(TransportError, match="not our own"):
            t.request("GET", f"http://{other}:8188/management/v3/assets")


def test_every_error_class_has_a_storable_reason():
    assert all(operations._reason(r) for r in W.FAILURES.values())
    assert W._reason(W.pull_checks.Denied("x")) == "refused"
    assert W._reason(OfferError("x")) == "connector"


# --- the whole chain ---------------------------------------------------------


def test_a_revision_goes_from_store_to_receipt_to_withdrawal(lab):
    lab.exchange()
    for company in (lab.supplier, lab.buyer):
        assert company.tick() is None  # withdrawal is never implied
        company.withdraw()
        company.finish()
        assert company.states() == dict.fromkeys(W.operations.STEP, "confirmed") | {
            "withdraw": "confirmed"
        }
    assert lab.outbox.count() == lab.inbox.count() == 1
    ours, theirs = (c.last("inspect")["result"] for c in (lab.buyer, lab.supplier))
    assert ours == theirs
    assert ours["receiptSha256"] == sha(lab.inbox.get(ours["receiptId"]))
    assert lab.edc.offered["contractdefinitions"] == lab.edc.edr == {}
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}


def test_both_sides_record_the_same_exchange(lab):
    lab.exchange()
    a, b = lab.supplier, lab.buyer
    for kind in ("negotiate", "transfer"):
        assert a.last(kind)["remote"] == b.last(kind)["remote"]
    one, two = (c.last("negotiate")["result"] for c in (a, b))
    assert set(one) - set(two) == {"supplierAgreementId"}
    assert set(two) - set(one) == {"buyerAgreementId", "offerId"}
    assert all(one[k] == two[k] for k in set(one) & set(two))
    moved = b.last("transfer")["result"]
    assert a.last("transfer")["result"]["copies"] == [moved["supplierTransferId"]]
    assert a.last("receive")["result"]["sha256"] == lab.pins["productSha256"]


def test_the_supplier_asks_for_nothing(lab):
    lab.exchange()
    asked = [
        (role, path)
        for method, role, path in lab.edc.sent
        if method == "POST" and path in W.PATHS.values()
    ]
    assert asked == [("buyer", W.NEGOTIATIONS), ("buyer", W.TRANSFERS)]


def test_the_access_token_reaches_no_file(lab):
    lab.exchange()
    files = [p for p in lab.tmp.rglob("*") if p.is_file()]
    assert len(files) > 5 and lab.edc.tokens
    assert not [p for p in files if TOKEN.encode() in p.read_bytes()]


def test_the_buyer_has_the_file_only_once_it_was_received(lab):
    lab.upto("buyer", "receive")
    digest = lab.pins["productSha256"]
    with pytest.raises((W.Conflict, OSError)):
        lab.buyer.blobs.get("buyer", digest)
    lab.buyer.do("receive")
    assert lab.buyer.blobs.get("buyer", digest) == lab.product


def test_a_changed_transfer_is_not_used(lab, monkeypatch):
    lab.upto("buyer", "receive")
    (item,) = lab.edc.tp["buyer"].values()
    item["correlationId"] = "44444444-2222-4333-8444-555555555555"
    monkeypatch.setattr(lab.edc, "download", down)
    out = lab.buyer.tick()
    assert (out["outcome"], out["reason"]) == ("waiting", "connector")
    assert "transfer changed" in out["error"]


def test_receiving_can_never_start_a_transfer(lab):
    lab.upto("buyer", "receive")
    step = lab.buyer.last("transfer")
    journal = B.Confirmed(step)
    journal.load(step["intent"], canonical(step["intent"]))
    assert journal.existing and journal.identity == step["remote"]
    for act in (journal.prepare, lambda: journal.bind(step["remote"])):
        with pytest.raises(OfferError):
            act()
    with pytest.raises(OfferError):
        journal.load({}, canonical({}))


def test_a_file_that_answers_another_order_is_refused(lab, monkeypatch):
    """The registry and the catalogue are the supplier's word. The file proves itself."""
    lab.upto("buyer", "store")
    lab.order += b" "
    lab.obtain()
    for kind in ("store", "discover", "offer", "negotiate", "transfer"):
        lab.buyer.do(kind)
    out = lab.buyer.tick()
    assert (out["kind"], out["reason"]) == ("receive", "connector")
    assert "not for this order" in out["error"]
    with pytest.raises((W.Conflict, OSError)):
        lab.buyer.blobs.get("buyer", lab.pins["productSha256"])


def test_a_registry_entry_that_changed_stops_the_buyer(lab, monkeypatch):
    lab.upto("buyer", "discover")
    monkeypatch.setattr(registry, "seen", lambda *a: ({}, sha(b"another")))
    out = lab.buyer.tick()
    assert (out["kind"], out["reason"]) == ("discover", "registry")


# --- failures ----------------------------------------------------------------


def test_a_failed_step_waits_longer_each_time_and_keeps_its_reason(lab):
    lab.fail["store"] = TransportError("bridge failure")
    for wait in (15, 30, 45):
        assert lab.supplier.tick()["reason"] == "transport"
        assert lab.supplier.tick(wait=wait - 1) is None
        lab.clock += 1
    assert lab.supplier.reasons() == ["transport"] * 3


def test_a_defect_is_not_hidden_as_a_retry(lab):
    lab.fail["store"] = AttributeError("defect")
    with pytest.raises(AttributeError):
        lab.supplier.tick()
    assert lab.supplier.states()["store"] == "requested"
    assert lab.supplier.reasons() == []


def test_losing_the_lease_records_nothing(lab, monkeypatch):
    def slow(*a, **k):
        lab.clock += W.TTL["store"]
        return {"passed": True}, b""

    monkeypatch.setattr(repository, "store", slow)
    assert lab.supplier.tick()["outcome"] == "lease-lost"
    assert lab.supplier.states() == {"store": "requested"}


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_an_ended_request_can_be_asked_for_again(lab, monkeypatch, kind):
    lab.upto("buyer", kind)
    table = lab.edc.neg if kind == "negotiate" else lab.edc.tp

    def refuse(method, path):
        if (method, path) == ("POST", W.PATHS[kind]):
            for items in table.values():
                next(reversed(items.values()))["state"] = "TERMINATED"

    lab.edc.after = refuse
    assert lab.buyer.tick()["reason"] == "ended"
    lab.edc.after = None
    lab.buyer.finish(kind, wait=60, state="rejected")
    old = lab.buyer.last(kind)["remote"]
    assert lab.buyer.tick(wait=900) is None  # never on its own
    lab.buyer.ask_again(kind)
    seen, real = [], B.Durable.load
    monkeypatch.setattr(
        B.Durable, "load", lambda s, *a: (seen.append(s.ended), real(s, *a))[1]
    )
    lab.buyer.do(kind)
    assert seen == [{old}]
    for _ in range(40):
        lab.supplier.tick(wait=8)
        lab.buyer.tick(wait=8)
    assert lab.buyer.states()["inspect"] == "confirmed"
    assert lab.supplier.states()["inspect"] == "confirmed"


def test_the_address_of_an_ended_transfer_is_removed(lab):
    lab.upto("supplier", "transfer")
    step = lab.buyer.last("transfer")
    lab.clock += W.SETTLE
    lab.buyer.ask_again("transfer")

    def refuse(method, path):
        if (method, path) == ("POST", W.TRANSFERS):
            next(reversed(lab.edc.tp["buyer"].values()))["state"] = "TERMINATED"

    lab.edc.after = refuse
    assert lab.buyer.tick()["reason"] == "ended"  # at once, not only with the verdict
    assert lab.edc.edr == {} and lab.buyer.last("transfer")["id"] != step["id"]


# --- a request with no known outcome ------------------------------------------


def unsent(lab, kind):
    """The request is recorded as about to be sent, and never leaves."""

    def lose(method, path):
        if (method, path) == ("POST", W.PATHS[kind]):
            raise TransportError("no answer")

    lab.edc.before = lose


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_an_unknown_outcome_is_only_given_up_for_a_withdrawal(lab, kind):
    lab.upto("buyer", kind)
    unsent(lab, kind)
    buyer = lab.buyer
    assert buyer.tick()["reason"] == "outcome-unknown"
    assert buyer.tick(wait=W.GRACE * 4)["outcome"] == "waiting"
    assert buyer.states()[kind] == "prepared"
    buyer.withdraw()
    table = lab.edc.neg if kind == "negotiate" else lab.edc.tp
    late = {"@id": "x", "assetId": f"studio-{lab.revision}", "state": "FINALIZED"}
    table["buyer"]["x"] = late
    seen = [buyer.tick(wait=400), buyer.tick()]
    assert {o["outcome"] for o in seen} == {"waiting"}  # it is listed after all
    del table["buyer"]["x"]
    seen = [buyer.tick(wait=400), buyer.tick()]
    assert {o["kind"]: o["outcome"] for o in seen}[kind] == "conflict"
    buyer.finish(wait=15)
    assert buyer.states()[kind] == "conflict"


def test_an_unknown_outcome_is_not_given_up_while_it_may_still_arrive(lab):
    lab.upto("buyer", "negotiate")
    unsent(lab, "negotiate")
    start = lab.clock
    lab.buyer.tick()
    lab.buyer.withdraw(wait=0)
    while lab.buyer.states()["negotiate"] == "prepared":
        lab.buyer.tick(wait=1)
        assert lab.clock - start < W.GRACE + 60
    assert lab.clock - start >= W.GRACE


# --- withdrawal ---------------------------------------------------------------

WAYS = {
    "supplier": [
        (delivery, "retire"),
        (offers, "retire"),
        (W, "close"),
        (S, "_unregister"),
    ],
    "buyer": [(W, "close"), (B, "_forget")],
}


def settled(company):
    """A withdrawal that has nothing left to wait for."""
    company.withdraw()
    if company.role == "supplier":  # it cannot know when the buyer asked last
        assert company.tick()["reason"] == "settling"
        company.lab.clock += W.SETTLE


@pytest.mark.parametrize(
    "role,broken", [(r, i) for r in SIDES for i in range(len(WAYS[r]))]
)
def test_one_failure_does_not_keep_the_other_ways_open(lab, monkeypatch, role, broken):
    lab.exchange()
    company, calls = getattr(lab, role), []
    settled(company)

    def watched(name, real):
        def call(*args):
            calls.append(name)
            return real(*args)

        return call

    with monkeypatch.context() as m:
        for i, (owner, name) in enumerate(WAYS[role]):
            real = down if i == broken else getattr(owner, name)
            m.setattr(owner, name, watched(name, real))
        assert company.tick()["outcome"] == "waiting"
    assert calls == [name for _, name in WAYS[role]]
    assert company.states()["withdraw"] == "requested"
    company.do("withdraw", wait=60)


def test_a_store_that_cannot_be_read_now_is_only_a_wait(lab, monkeypatch):
    """A database on another host can be away at any moment, for reading too."""
    away = sqlite3.OperationalError("away")
    away.sqlite_errorcode = sqlite3.SQLITE_BUSY

    def fail(*_):
        raise away

    lab.exchange()
    side = lab.supplier
    settled(side)
    with monkeypatch.context() as patch:
        # Only what the worker itself reads. The claims have their own guard.
        broken = {k: fail for k in ("open_access", "withdrawing", "current_epoch")}
        own = SimpleNamespace(**{**vars(operations), **broken})
        patch.setattr(W, "operations", own)
        assert side.tick()["reason"] == "store-busy"
        with pytest.raises(Unavailable):
            W.Work.withdrawing(SimpleNamespace(site=side.site, revision=lab.revision))
        with pytest.raises(Unavailable):
            W.adopt(side.site)
    assert W.adopt(side.site) == []
    side.do("withdraw", wait=60)


def test_a_transfer_settled_during_withdrawal_is_still_ended(lab):
    lab.upto("buyer", "transfer")
    buyer, kept = lab.buyer, {}

    def hide(method, path):
        if (method, path) == ("POST", W.TRANSFERS):
            kept.update(lab.edc.edr)
            lab.edc.edr.clear()  # the address takes a while

    lab.edc.after = hide
    buyer.tick()
    lab.edc.after = None
    assert buyer.states()["transfer"] == "bound"
    buyer.withdraw(wait=0)
    first = buyer.tick()
    assert (first["kind"], first["reason"]) == ("withdraw", "unreconciled")
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}
    lab.edc.edr.update(kept)
    kinds = {out["kind"] for out in buyer.finish(wait=15)}
    assert "transfer" in kinds and lab.edc.edr == {}
    assert "receive" not in buyer.states()


@pytest.mark.parametrize("role", SIDES)
def test_withdrawal_goes_on_without_any_connector(lab, monkeypatch, role):
    lab.exchange()
    company, calls = getattr(lab, role), []
    settled(company)
    company.site.connector.down = True
    with monkeypatch.context() as m:
        for owner, name in WAYS[role]:
            real = getattr(owner, name)
            spy = lambda *a, n=name, r=real: (calls.append(n), r(*a))[1]  # noqa: E731
            m.setattr(owner, name, spy)
        assert company.tick()["outcome"] == "waiting"
    assert calls == [name for _, name in WAYS[role]]


def test_a_later_revision_in_the_registry_is_left_alone(lab, monkeypatch):
    lab.exchange()
    side = lab.supplier
    settled(side)
    monkeypatch.setattr(registry, "_get", lambda *a: {"specificAssetIds": []})
    monkeypatch.setattr(registry, "_rev", lambda d: sha(b"later revision"))
    listed, removed = [["old shell"], []], []
    monkeypatch.setattr(registry, "_lookup", lambda *a: listed.pop(0))
    monkeypatch.setattr(registry, "withdraw", lambda *a, **k: removed.append(a))
    assert side.tick()["outcome"] == "waiting"  # still found under the old revision
    side.do("withdraw", wait=60)
    assert removed == []


# --- the receipt ---------------------------------------------------------------


class Killed(BaseException):
    pass


def crash(company, monkeypatch, owner, name):
    """Stop this worker right after one call has been carried out."""
    real = getattr(owner, name)

    def die(*args, **kwargs):
        real(*args, **kwargs)
        raise Killed

    with monkeypatch.context() as m:
        m.setattr(owner, name, die)
        with pytest.raises(Killed):
            company.tick(wait=15)
    company.lab.clock += W.TTL["inspect"]


def both(lab, rounds=20):
    """Let both workers go on until each has the accepted receipt."""
    for _ in range(rounds):
        for company in (lab.supplier, lab.buyer):
            company.tick(wait=60)
    assert lab.supplier.states()["inspect"] == lab.buyer.states()["inspect"]
    assert lab.buyer.states()["inspect"] == "confirmed"


@pytest.mark.parametrize("owner,name", [(Ledger, "put"), (Desk, "take")])
def test_a_crash_never_makes_a_second_receipt(lab, monkeypatch, owner, name):
    lab.upto("buyer", "inspect")
    crash(lab.buyer, monkeypatch, owner, name)
    both(lab)
    assert lab.signer.runs == lab.outbox.count() == lab.inbox.count() == 1


@pytest.mark.parametrize("role", SIDES)
def test_a_crash_after_accepting_changes_nothing(lab, monkeypatch, role):
    lab.upto(*("supplier", "inspect") if role == "supplier" else ("buyer", "accepted"))
    crash(getattr(lab, role), monkeypatch, Ledger, "accept")
    both(lab)
    assert lab.signer.runs == lab.outbox.count() == lab.inbox.count() == 1


@pytest.mark.parametrize("owner,name", [(Ledger, "put"), (Desk, "take")])
def test_a_crash_long_ago_does_not_block_inspection(lab, monkeypatch, owner, name):
    lab.upto("buyer", "inspect")
    crash(lab.buyer, monkeypatch, owner, name)
    later = [time.time() + signature.MAX_AGE + 5]
    monkeypatch.setattr(time, "time", lambda: later[0])
    if name == "put":  # it may still be on its way, to a clock that is behind
        assert lab.buyer.tick(wait=601)["reason"] == "receipt-refused"
        assert lab.signer.runs == 1
    later[0] += W.MARGIN
    both(lab)
    # Undelivered, it is signed again. Delivered in time, it stands.
    assert lab.signer.runs == (2 if name == "put" else 1)
    assert lab.outbox.count() == lab.inbox.count() == 1


def test_other_received_bytes_are_refused(lab, monkeypatch):
    lab.upto("buyer", "inspect")
    other = dict(lab.pins, productSha256=sha(b"other"))
    monkeypatch.setattr(lab.signer, "candidate", lambda *_: other)
    out = lab.buyer.tick()
    # The same file would be refused each time, and each time costs an inspection.
    assert (out["outcome"], out["error"]) == ("conflict", "pins-mismatch")
    assert lab.signer.runs == lab.outbox.count() == lab.inbox.count() == 0


# --- connector lifetimes --------------------------------------------------------


@pytest.mark.parametrize("role,kind", [("supplier", "offer"), ("buyer", "negotiate")])
def test_nothing_runs_against_a_new_connector_until_it_is_adopted(lab, role, kind):
    lab.upto(role, kind)
    company = getattr(lab, role)
    company.life, sent = NEXT, len(lab.edc.sent)
    assert company.tick()["reason"] == "not-adopted" and len(lab.edc.sent) == sent
    assert W.adopt(company.site) == [company.last(kind)["id"]]
    assert company.states()[kind] == "remote_lost"
    assert W.adopt(company.site) == []


@pytest.mark.parametrize("role", SIDES)
def test_the_first_start_registers_ones_own_connector(tmp_path, lab, role):
    (tmp_path / "new").mkdir(mode=0o700)
    company = getattr(lab, role)
    site = replace(company.site, store=Store(tmp_path / "new"))
    lab.edc.tp[role]["x"] = {"@id": "x", "assetId": "studio-old"}
    with pytest.raises(OfferError, match="still holds"):
        W.adopt(site)
    lab.edc.tp[role].clear()
    assert W.adopt(site) == W.adopt(site) == []
    with site.store.tx(False) as c:
        assert operations.current_epoch(c, role) == LIFE


@pytest.mark.parametrize("role", SIDES)
@pytest.mark.parametrize("path", ["neg", "tp"])
def test_a_connector_that_kept_something_is_not_adopted(lab, role, path):
    lab.upto("buyer", "negotiate")
    company, other = getattr(lab, role), SIDES[1 - SIDES.index(role)]
    company.life = NEXT
    own = lab.edc.offered if role == "supplier" else lab.edc.buyers
    own["contractdefinitions"].clear()
    item = {"@id": "x", "assetId": "studio-other"}
    getattr(lab.edc, path)[role]["x"] = item
    with pytest.raises(OfferError, match="still holds"):
        W.adopt(company.site)
    del getattr(lab.edc, path)[role]["x"]
    own["contractdefinitions"]["offer-1"] = {"@id": "offer-1"}
    with pytest.raises(OfferError, match="still live"):
        W.adopt(company.site)
    own["contractdefinitions"].clear()
    # What the partner's connector still has is the partner's own affair.
    getattr(lab.edc, path)[other]["x"] = item
    W.adopt(company.site)


@pytest.mark.parametrize("lost", [("supplier",), ("buyer",), SIDES])
def test_the_same_revision_can_be_exchanged_again_after_a_restart(lab, lost):
    lab.upto("buyer", "negotiate")
    for role in lost:
        lab.edc.lose(role)
        getattr(lab, role).life = NEXT
        W.adopt(getattr(lab, role).site)
    if "supplier" in lost:
        lab.approve()
        for kind in ("store", "discover", "offer"):
            lab.supplier.do(kind)
    if "buyer" in lost:
        lab.obtain()
    both(lab)
    for role in SIDES:
        steps = [o for o in getattr(lab, role).ops() if o["kind"] == "inspect"]
        assert [o["epoch"] for o in steps] == [NEXT if role in lost else LIFE]
