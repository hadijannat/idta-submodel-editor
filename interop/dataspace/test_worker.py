# SPDX-License-Identifier: MPL-2.0
"""What a worker decides on its own, with simulated services."""

import inspect
import re
import sqlite3
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import agreements  # noqa: E402
import delivery  # noqa: E402
import offers  # noqa: E402
import pull_checks  # noqa: E402
import registry  # noqa: E402
import repository  # noqa: E402
import transfers  # noqa: E402
import transport  # noqa: E402
import worker as W  # noqa: E402
from app.services.exchange import claims, operations  # noqa: E402
from app.services.exchange.material import Blobs  # noqa: E402
from app.services.exchange.store import Conflict, Store, Unavailable, sha  # noqa: E402
from inspection import signature  # noqa: E402
from inspection import claims as evidence  # noqa: E402
from inspection.ledger import Ledger  # noqa: E402
from offers import OfferError  # noqa: E402
from test_receipt import _load, _parts, pins  # noqa: E402
from transport import Transport, TransportError  # noqa: E402

ORG, LIFE, NEXT = "supplier", sha(b"life"), sha(b"next life")
TOKEN = "eyJhbGciOi.secretsecret.signature"


class Wire(Transport):
    """A transport that records what was sent and answers from a script."""

    def __init__(self):
        self._container, self._keys = "lab", Path("/nonexistent")
        self.sent = []

    def request(self, method, url, body=b"", headers=None):
        self.sent.append((method, url))
        return 200, {}, b"{}"


class Signer:
    """The buyer's container: it holds the key and never gives it out."""

    def __init__(self):
        self.key = Ed25519PrivateKey.generate()
        self.public_pem = signature.public(self.key)
        self.trusted, self.runs = sha(self.public_pem), 0

    def candidate(self, product):
        assert product == _load("one-json")[1]
        return pins()

    def inspect(self, product, binding):
        self.runs += 1
        raw = signature.sign(self.key, binding, pins(), now=int(time.time()))
        return {"envelope": evidence.parse(raw), "inspection": {}}


class Far:
    """Both connectors, the registry, the repository and the delivery markers."""

    def __init__(self, patch):
        self.calls, self.fail, self.live = [], {}, set()
        self.lists, self.state = {}, "FINALIZED"
        self.agreement, self.summary = _parts()[1:3]
        patch.setattr(repository, "store", self.does("store", ({"passed": True}, b"")))
        patch.setattr(registry, "register", self.does("register"))
        patch.setattr(registry, "discover", self.does("discover"))
        patch.setattr(registry, "verify_denied", self.does("denied"))
        patch.setattr(registry, "withdraw", self.does("unregister"))
        patch.setattr(registry, "_get", lambda *a: None)
        patch.setattr(delivery, "stage", self.does("stage"))
        patch.setattr(delivery, "retire", self.does("retire"))
        patch.setattr(offers, "offer", self.does("offer", {"offerId": "o"}))
        patch.setattr(offers, "withdraw", self.does("unoffer", True))
        patch.setattr(W, "_close", self.does("stop", []))
        patch.setattr(agreements, "negotiate", self.negotiate)
        patch.setattr(transfers, "authorize", self.authorize)
        patch.setattr(agreements, "_list", self.listing)
        patch.setattr(agreements, "_m", self.get)
        product = _load("one-json")[1]
        got = (product, {"sha256": sha(product), "size": len(product)})
        patch.setattr(pull_checks, "receive", self.does("receive", got))

    def does(self, name, result=None):
        def call(*args, **kwargs):
            self.calls.append(name)
            if name in self.fail:
                raise self.fail[name]
            return result

        return call

    def listing(self, t, role, path=W.NEGOTIATIONS):
        return self.lists.get((role, path), [])

    def get(self, t, role, method, path, *a, **k):
        assert method == "GET"
        return {"@id": path.rsplit("/", 1)[1], "state": self.state}

    def _remote(self, name, journal, intent, ident, result):
        self.calls.append(name)
        with W.agreements.action(journal, intent) as ticket:
            if not ticket.existing:
                ticket.prepare()
                if self.fail.get(name) == "unsent":
                    raise OfferError("POST outcome unknown")
            if ticket.identity is None:
                if self.fail.get(name) == "unsent":
                    raise OfferError("not listed")
                ticket.bind(ident)
            if isinstance(self.fail.get(name), Exception):
                raise self.fail[name]
        return result

    def negotiate(self, t, offer, *, journal, **k):
        a, intent = self.agreement, {"operation": "negotiate", "offer": offer}
        return self._remote("negotiate", journal, intent, a["buyerNegotiationId"], a)

    def authorize(self, t, agreement, *, journal, reconcile_only=False, **k):
        s, intent = self.summary, {"operation": "transfer", "agreement": agreement}
        result = (s, pull_checks.Secret(TOKEN))
        name = "reopen" if reconcile_only else "transfer"
        return self._remote(name, journal, intent, s["transferId"], result)


SHELL = repository.readback.read_product(
    _load("one-json")[1], "aasx", "3.1"
).environment["assetAdministrationShells"][0]["id"]


def approve(pins, replaces=None, at=1000, shell=SHELL, **more):
    named = dict(revision=pins["revision"], replaces=replaces, shell=shell)
    return dict(by="qa", at=at, **named, **more)


class Lab:
    def __init__(self, tmp, patch):
        self.clock, self.life = int(time.time()) - 5000, LIFE
        self.tmp, self.far, self.patch = tmp.resolve(), Far(patch), patch
        # test_receipt's transfers are dated ahead of this machine's clock
        a, s = self.far.agreement, self.far.summary
        a["contractSigningDate"] = int(time.time()) - 60
        s["startedAt"] = (int(time.time()) - 50) * 1000
        (self.tmp / "x").mkdir(mode=0o700)
        self.store, self.blobs = Store(self.tmp / "x"), Blobs(self.tmp / "x")
        self.buyer = Signer()
        self.outbox, self.inbox = (Ledger(self.tmp / n) for n in ("out", "in"))
        self.site = W.Site(
            store=self.store,
            blobs=self.blobs,
            org=ORG,
            recipient="buyer",
            services=Wire(),
            connectors=Wire(),
            root=self.tmp,
            buyer=self.buyer,
            outbox=self.outbox,
            inbox=self.inbox,
            forbidden=frozenset({sha(b"supplier key")}),
            epoch=lambda: self.life,
            now=lambda: self.clock,
        )
        order, product, _ = _load("one-json")
        self.pins = pins()
        self.revision = self.pins["revision"]
        operations.submit(
            self.store,
            self.blobs,
            ORG,
            order,
            product,
            self.pins,
            approve(self.pins),
            LIFE,
            self.clock,
        )

    def tick(self, wait=0):
        self.clock += wait
        return W.tick(self.site, "w")

    def upto(self, kind):
        """Run every step before `kind`."""
        for step in operations.STEP[: operations.STEP.index(kind)]:
            out = self.tick()
            assert (out["kind"], out["outcome"]) == (step, "confirmed"), out

    def withdraw(self, wait=W.SETTLE):
        self.clock += wait
        with self.store.tx() as c:
            return operations.enqueue(
                c, ORG, self.revision, "withdraw", {"why": "qa"}, LIFE, self.clock
            )

    def settle(self):
        """Go on until an ended request is recorded as such."""
        for _ in range(9):
            out = self.tick(wait=60)
            if out and out["outcome"] != "waiting":
                return out
            assert out is None or out["reason"] == "ended", out
        raise AssertionError("never settled")

    def states(self):
        h = operations.history(self.store, ORG, self.revision)
        return {o["kind"]: o["state"] for o in h["operations"]}

    def reasons(self):
        h = operations.history(self.store, ORG, self.revision)
        return [
            e["details"].get("reason") for e in h["events"] if e["event"] == "released"
        ]


@pytest.fixture
def lab(tmp_path, monkeypatch):
    return Lab(tmp_path, monkeypatch)


# --- the fence ---------------------------------------------------------------


def fenced(lab, ttl=180):
    item = operations.due(lab.store, ORG, LIFE, lab.clock)[0]
    k = claims.claim(lab.store, ORG, item["id"], "w", LIFE, lab.clock, ttl)
    wire = Wire()
    return wire, W.Fenced(wire, k, lambda: lab.clock)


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


def test_every_error_class_has_a_storable_reason():
    assert all(operations._reason(r) for r in W.FAILURES.values())


# --- the whole chain ---------------------------------------------------------


def test_a_revision_goes_from_store_to_receipt_to_withdrawal(lab):
    lab.upto("withdraw")
    assert lab.tick() is None  # withdrawal is never implied
    lab.withdraw()
    out = lab.tick()
    assert (out["kind"], out["outcome"], out["next"]) == ("withdraw", "confirmed", None)
    assert set(lab.states().values()) == {"confirmed"}
    assert lab.far.calls[-4:] == ["retire", "unoffer", "stop", "unregister"]
    assert lab.outbox.count() == lab.inbox.count() == 1
    h = operations.history(lab.store, ORG, lab.revision)["operations"]
    receipt = next(o["result"] for o in h if o["kind"] == "inspect")
    assert receipt["receiptSha256"] == sha(lab.inbox.get(receipt["receiptId"]))


def test_the_access_token_reaches_no_file(lab):
    lab.upto("withdraw")
    files = [p for p in lab.tmp.rglob("*") if p.is_file()]
    assert len(files) > 5
    assert not [p for p in files if TOKEN.encode() in p.read_bytes()]


def test_received_bytes_are_kept_apart_from_the_suppliers(lab):
    lab.upto("receive")
    digest = lab.pins["productSha256"]
    with pytest.raises((Conflict, OSError)):
        lab.blobs.get("buyer", digest)
    lab.tick()
    assert sha(lab.blobs.get("buyer", digest)) == digest


def test_a_changed_transfer_is_not_used(lab):
    lab.upto("receive")
    lab.far.summary = dict(
        lab.far.summary, supplierTransferId=lab.far.summary["transferId"]
    )
    out = lab.tick()
    assert (out["outcome"], out["reason"]) == ("waiting", "connector")
    assert "receive" not in lab.far.calls


def test_receiving_can_never_start_a_transfer(lab):
    lab.upto("receive")
    h = operations.history(lab.store, ORG, lab.revision)["operations"]
    step = next(o for o in h if o["kind"] == "transfer")
    journal = W.Confirmed(step)
    journal.load(step["intent"], W.canonical(step["intent"]))
    assert journal.existing and journal.identity == step["remote"]
    for act in (journal.prepare, lambda: journal.bind(step["remote"])):
        with pytest.raises(OfferError):
            act()
    with pytest.raises(OfferError):
        journal.load({}, W.canonical({}))


# --- failures ----------------------------------------------------------------


def test_a_failed_step_waits_longer_each_time_and_keeps_its_reason(lab):
    lab.far.fail["store"] = TransportError("bridge failure")
    for wait in (15, 30, 45):
        assert lab.tick()["reason"] == "transport"
        assert lab.tick(wait=wait - 1) is None
        lab.clock += 1
    assert lab.reasons() == ["transport"] * 3


def test_a_defect_is_not_hidden_as_a_retry(lab):
    lab.far.fail["store"] = AttributeError("defect")
    with pytest.raises(AttributeError):
        lab.tick()
    assert lab.states()["store"] == "requested" and lab.reasons() == []


def test_losing_the_lease_records_nothing(lab, monkeypatch):
    def slow(*a, **k):
        lab.clock += W.TTL["store"]
        return {"passed": True}, b""

    monkeypatch.setattr(repository, "store", slow)
    assert lab.tick()["outcome"] == "lease-lost"
    assert lab.states() == {"store": "requested"}


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_a_terminated_request_is_rejected(lab, kind):
    lab.upto(kind)
    lab.far.fail[kind] = OfferError("not live")
    assert lab.tick()["outcome"] == "waiting"  # still running remotely
    lab.far.state = "TERMINATED"
    assert lab.settle()["outcome"] == "rejected"
    assert lab.states()[kind] == "rejected"


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_an_ended_request_can_be_asked_for_again(lab, kind):
    lab.upto(kind)
    lab.far.fail[kind], lab.far.state = OfferError("not live"), "TERMINATED"
    first = lab.settle()
    assert first["outcome"] == "rejected"
    assert lab.tick(wait=900) is None  # never on its own
    operations.retry(lab.store, ORG, first["id"], {"by": "qa"}, lab.clock)
    lab.far.fail.clear()
    ident = {"negotiate": "buyerNegotiationId", "transfer": "transferId"}[kind]
    new = "44444444-2222-4333-8444-555555555555"
    result = lab.far.agreement if kind == "negotiate" else lab.far.summary
    old, result[ident] = result[ident], new
    seen = []
    real = W.Durable.load
    lab.patch.setattr(
        W.Durable, "load", lambda s, *a: (seen.append(s.ended), real(s, *a))[1]
    )
    out = lab.tick()
    assert (out["kind"], out["outcome"]) == (kind, "confirmed"), out
    assert seen == [{old}]
    while lab.states().get("inspect") != "confirmed":
        assert lab.tick()["outcome"] == "confirmed"


def test_the_address_of_an_ended_transfer_is_removed(lab, monkeypatch):
    lab.upto("transfer")
    ident = lab.far.summary["transferId"]
    lab.far.fail["transfer"], lab.far.state = OfferError("not live"), "TERMINATED"
    lab.far.lists["buyer", "/v3/edrs"] = [{"@id": ident}]
    deleted, read = [], lab.far.get

    def manage(t, role, method, path, *a, **k):
        if method == "DELETE":
            lab.far.lists.clear()
            return deleted.append((role, path))
        return read(t, role, method, path)

    monkeypatch.setattr(agreements, "_m", manage)
    assert lab.tick()["reason"] == "ended"  # at once, not only with the verdict
    assert deleted == [("buyer", f"/v3/edrs/{ident}")]


# --- a request with no known outcome ------------------------------------------


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_an_unknown_outcome_is_only_given_up_for_a_withdrawal(lab, kind):
    lab.upto(kind)
    lab.far.fail[kind] = "unsent"
    assert lab.tick()["reason"] == "outcome-unknown"
    assert lab.tick(wait=W.GRACE * 4)["outcome"] == "waiting"
    assert lab.states()[kind] == "prepared"
    lab.withdraw()
    path, asset = W.PATHS[kind], f"studio-{lab.revision}"
    lab.far.lists["supplier", path] = [{"@id": "x", "assetId": asset}]
    seen = [lab.tick(wait=400), lab.tick()]
    assert {o["outcome"] for o in seen} == {"waiting"}  # one side still lists it
    lab.far.lists.clear()
    seen = [lab.tick(wait=400), lab.tick()]
    assert {o["kind"]: o["outcome"] for o in seen}[kind] == "conflict"
    while lab.states()["withdraw"] != "confirmed":
        assert lab.tick(wait=15) is not None
    assert lab.states()[kind] == "conflict"


def test_an_unknown_outcome_is_not_given_up_while_it_may_still_arrive(lab):
    lab.upto("negotiate")
    lab.far.fail["negotiate"] = "unsent"
    start = lab.clock
    lab.tick()
    lab.withdraw(wait=0)
    while lab.states()["negotiate"] == "prepared":
        lab.tick(wait=1)
        assert lab.clock - start < W.GRACE + 60
    assert lab.clock - start >= W.GRACE


# --- withdrawal ---------------------------------------------------------------


@pytest.mark.parametrize("broken", ["retire", "unoffer", "stop", "unregister"])
def test_one_failure_does_not_keep_the_other_ways_open(lab, broken):
    lab.upto("withdraw")
    lab.withdraw()
    lab.far.fail[broken] = TransportError("down")
    lab.far.calls.clear()
    assert lab.tick()["outcome"] == "waiting"
    assert lab.far.calls == ["retire", "unoffer", "stop", "unregister"]
    assert lab.states()["withdraw"] == "requested"
    lab.far.fail.clear()
    assert lab.tick(wait=15)["outcome"] == "confirmed"


def test_a_store_that_cannot_be_read_now_is_only_a_wait(lab, monkeypatch):
    """A database on another host can be away at any moment, for reading too."""
    away = sqlite3.OperationalError("away")
    away.sqlite_errorcode = sqlite3.SQLITE_BUSY

    def fail(*_):
        raise away

    lab.upto("withdraw")
    lab.withdraw()
    with monkeypatch.context() as patch:
        # Only what the worker itself reads. The claims have their own guard.
        broken = {k: fail for k in ("open_access", "withdrawing", "current_epoch")}
        own = SimpleNamespace(**{**vars(operations), **broken})
        patch.setattr(W, "operations", own)
        assert lab.tick()["reason"] == "store-busy"
        with pytest.raises(Unavailable):
            W.Work.withdrawing(SimpleNamespace(site=lab.site, revision=lab.revision))
        with pytest.raises(Unavailable):
            W.adopt(lab.site)
    assert W.adopt(lab.site) == []
    assert lab.tick(wait=15)["outcome"] == "confirmed"


def test_a_transfer_settled_during_withdrawal_is_still_ended(lab):
    lab.upto("transfer")
    lab.far.fail["transfer"] = OfferError("slow")
    lab.tick()
    assert lab.states()["transfer"] == "bound"
    lab.withdraw(wait=0)
    first = lab.tick()
    assert (first["kind"], first["reason"]) == ("withdraw", "unreconciled")
    assert {"stop", "unoffer"} <= set(lab.far.calls)
    lab.far.fail.clear()
    kinds = []
    while lab.states()["withdraw"] != "confirmed":
        out = lab.tick(wait=15)
        kinds.append(out and out["kind"])
    assert "transfer" in kinds and lab.far.calls[-2:] == ["stop", "unregister"]
    assert "receive" not in lab.states()


def test_withdrawal_goes_on_without_any_connector(lab):
    lab.upto("withdraw")
    lab.withdraw()

    def gone():
        raise W.LabError("docker inspect failed")

    site = lab.site
    lab.site = W.Site(**{**vars(site), "epoch": gone})
    lab.far.fail["stop"] = TransportError("no such container")
    lab.far.calls.clear()
    assert lab.tick()["outcome"] == "waiting"
    assert lab.far.calls == ["retire", "unoffer", "stop", "unregister"]


def test_a_later_revision_in_the_registry_is_left_alone(lab, monkeypatch):
    lab.upto("withdraw")
    lab.withdraw()
    later = {"specificAssetIds": []}
    monkeypatch.setattr(registry, "_get", lambda *a: later)
    monkeypatch.setattr(registry, "_rev", lambda d: sha(b"later revision"))
    listed = [["old shell"], []]
    monkeypatch.setattr(registry, "_lookup", lambda *a: listed.pop(0))
    lab.far.calls.clear()
    assert lab.tick()["outcome"] == "waiting"  # still found under the old revision
    assert lab.tick(wait=15)["outcome"] == "confirmed"
    assert "unregister" not in lab.far.calls


# --- the receipt ---------------------------------------------------------------


def crash(lab, monkeypatch, name):
    """Stop the inspecting worker right after one ledger call has committed."""
    real = getattr(W, name) if name == "deliver" else getattr(Ledger, name)

    class Killed(BaseException):
        pass

    def die(*args, **kwargs):
        real(*args, **kwargs)
        raise Killed

    with monkeypatch.context() as m:
        m.setattr(W if name == "deliver" else Ledger, name, die)
        with pytest.raises(Killed):
            lab.tick()
    lab.clock += W.TTL["inspect"]


@pytest.mark.parametrize("name", ["put", "_ack", "deliver"])
def test_a_crash_never_makes_a_second_receipt(lab, monkeypatch, name):
    lab.upto("inspect")
    crash(lab, monkeypatch, name)
    out = lab.tick()
    assert out["outcome"] == "confirmed", out
    assert lab.buyer.runs == 1
    assert lab.outbox.count() == lab.inbox.count() == 1


@pytest.mark.parametrize("name", ["put", "deliver"])
def test_a_crash_long_ago_does_not_block_inspection(lab, monkeypatch, name):
    lab.upto("inspect")
    crash(lab, monkeypatch, name)
    later = time.time() + signature.MAX_AGE + 5
    monkeypatch.setattr(W.time, "time", lambda: later)
    assert lab.tick()["outcome"] == "confirmed"
    # Undelivered, it is signed again. Delivered in time, it stands.
    assert lab.buyer.runs == (2 if name == "put" else 1)
    assert lab.outbox.count() == lab.inbox.count() == 1


def test_other_received_bytes_are_refused(lab, monkeypatch):
    lab.upto("inspect")
    monkeypatch.setattr(lab.buyer, "candidate", lambda b: dict(pins(), size=1))
    out = lab.tick()
    assert (out["outcome"], out["reason"]) == ("waiting", "receipt-refused")
    assert lab.outbox.count() == lab.inbox.count() == 0


# --- connector lifetimes --------------------------------------------------------


def test_nothing_runs_against_a_new_connector_until_it_is_adopted(lab):
    lab.upto("negotiate")
    lab.life = NEXT
    assert lab.tick() is None and "negotiate" not in lab.far.calls
    assert W.adopt(lab.site) == [
        o["id"]
        for o in operations.history(lab.store, ORG, lab.revision)["operations"]
        if o["kind"] == "negotiate"
    ]
    assert lab.states()["negotiate"] == "remote_lost"
    assert W.adopt(lab.site) == []


def test_the_first_start_registers_the_connectors(tmp_path, lab):
    (tmp_path / "new").mkdir(mode=0o700)
    site = replace(lab.site, store=Store(tmp_path / "new"))
    lab.far.lists["supplier", W.TRANSFERS] = [{"assetId": "studio-old"}]
    with pytest.raises(OfferError, match="still holds"):
        W.adopt(site)
    lab.far.lists.clear()
    assert W.adopt(site) == W.adopt(site) == []
    with site.store.tx(False) as c:
        assert operations.current_epoch(c, ORG) == LIFE


@pytest.mark.parametrize("role", ["supplier", "buyer"])
@pytest.mark.parametrize("path", [W.NEGOTIATIONS, W.TRANSFERS])
def test_a_half_restarted_pair_is_not_adopted(lab, role, path):
    lab.upto("negotiate")
    lab.life = NEXT
    lab.far.lists[role, path] = [{"@id": "x", "assetId": "studio-other"}]
    with pytest.raises(OfferError, match="still holds"):
        W.adopt(lab.site)
    lab.far.lists.clear()
    lab.far.lists["supplier", "/v3/contractdefinitions"] = [{"@id": "offer-1"}]
    with pytest.raises(OfferError, match="still live"):
        W.adopt(lab.site)
    assert lab.states()["negotiate"] == "requested"


def test_the_same_revision_can_be_exchanged_again_after_a_restart(lab):
    lab.upto("negotiate")
    lab.life = NEXT
    W.adopt(lab.site)
    order, product, _ = _load("one-json")
    operations.submit(
        lab.store,
        lab.blobs,
        ORG,
        order,
        product,
        lab.pins,
        approve(lab.pins),
        NEXT,
        lab.clock,
    )
    lab.upto("withdraw")
    h = operations.history(lab.store, ORG, lab.revision)["operations"]
    assert [o["state"] for o in h].count("remote_lost") == 1
    assert [o["epoch"] for o in h if o["kind"] == "inspect"] == [NEXT]
