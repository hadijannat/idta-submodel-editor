# SPDX-License-Identifier: MPL-2.0
"""Receipts, transfers and records that come in an order nobody planned.

Every case was a silent standstill once. One side alone must not depend on what the
other company's worker does, so several of them switch off a precaution of the buyer.
"""

import copy
import time
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

import buyer as B
import pytest
import receipts
import supplier as S
import worker as W
from app.services.exchange import claims, operations
from app.services.exchange.store import Conflict, sha
from inspection import claims as evidence
from inspection import signature
from inspection.claims import parse
from simulated import LIFE, NEXT, SIDES, Lab, new
from test_replacement import postcode
from test_worker_connectors import attempts, last, received, together
from test_worker_revisions import Shop


@pytest.fixture
def lab(tmp_path, monkeypatch):
    return Lab(tmp_path, monkeypatch)


class Killed(BaseException):
    pass


def killed(*a, **k):
    raise Killed


def late_copy(lab, item):
    """An old request reaches the supplier once more, after a newer one."""
    ident, at = new(), lab.clock * 1000
    more = {"@id": ident, "state": "STARTED", "stateTimestamp": at}
    lab.edc.tp["supplier"][ident] = dict(item, **more)
    return ident


def lose_buyer(lab, life):
    lab.edc.lose("buyer")
    lab.buyer.life = life
    W.adopt(lab.buyer.site)
    lab.obtain()


def buyer_until(lab, kind):
    """The buyer goes on in this lifetime. Its former receipt may still be waiting."""

    def done():
        step = lab.buyer.last(kind) if kind in lab.buyer.states() else {}
        at = step.get("epoch"), step.get("state")
        return at == (lab.buyer.life, "confirmed")

    for _ in range(40):
        if done():
            return
        lab.buyer.tick(wait=1)
    raise AssertionError(lab.buyer.states())


def supplier_until(lab, done):
    for _ in range(20):
        if done():
            return
        lab.supplier.tick(wait=1)
    raise AssertionError(lab.supplier.states())


def transfer_again(lab, life=NEXT):
    """The buyer that lost its connector begins another transfer, and nothing more."""
    lab.clock += W.SETTLE
    lose_buyer(lab, life)
    buyer_until(lab, "transfer")


# --- which transfer counts -----------------------------------------------------------


def test_a_receipt_counts_though_an_old_copy_came_after_its_transfer(lab, monkeypatch):
    monkeypatch.setattr(B, "_settled", lambda *a: True)  # a buyer that does not wait
    lab.upto("supplier", "transfer")
    first = copy.deepcopy(last(lab, "transfer", "supplier"))
    lab.clock += 5
    lab.buyer.ask_again("transfer")
    lab.buyer.do("transfer")
    lab.supplier.do("transfer")
    lab.clock += 10
    late_copy(lab, first)
    together(lab, rounds=60)
    assert lab.buyer.states()["inspect"] == "confirmed"
    assert attempts(lab.supplier, "transfer") == ["confirmed"] * 2
    assert not lab.inbox.waiting() and lab.supplier.tick() is None


def test_an_old_copy_of_a_recorded_request_is_ended(lab, monkeypatch):
    monkeypatch.setattr(B, "_settled", lambda *a: True)
    lab.upto("buyer", "receive")
    first = copy.deepcopy(last(lab, "transfer", "supplier"))
    lab.clock += 5
    lab.buyer.ask_again("transfer")
    lab.buyer.do("transfer")
    lab.supplier.do("transfer")
    lab.buyer.do("receive")
    lab.buyer.tick()
    lab.clock += 10
    ident = late_copy(lab, first)
    together(lab)
    assert lab.edc.tp["supplier"][ident]["state"] == "TERMINATED"
    assert lab.supplier.states()["inspect"] == "confirmed"


def test_a_buyer_asks_again_only_when_no_copy_can_arrive_any_more(lab):
    lab.upto("supplier", "transfer")
    lab.buyer.ask_again("transfer")
    assert lab.buyer.tick()["reason"] == "settling"
    # What it no longer uses is over at once.
    assert last(lab, "transfer", "buyer")["state"] == "TERMINATED" and not lab.edc.edr
    waited = 0
    while lab.buyer.last("transfer")["state"] == "requested":
        assert len(lab.edc.tp["buyer"]) == 1 and waited < W.SETTLE + 60
        waited += 15
        lab.buyer.tick(wait=15)
    assert waited >= W.SETTLE
    together(lab)
    received(lab)


@pytest.mark.parametrize("looked", [False, True])
def test_the_first_receipt_counts_though_the_buyer_fetched_again(lab, looked):
    """It could not be delivered. The supplier may have recorded the second transfer."""
    lab.upto("buyer", "inspect")

    class Away:
        def look(self, *a):
            raise W.TransportError("away")

    desk = lab.supplier.site.desk
    lab.buyer.use(partner=Away())
    assert lab.buyer.tick()["reason"] == "transport"
    transfer_again(lab)
    if looked:
        supplier_until(lab, lambda: lab.supplier.last("transfer")["attempt"] == 1)
    buyer_until(lab, "receive")
    lab.buyer.use(partner=desk)
    together(lab, rounds=80, wait=60)
    assert attempts(lab.buyer, "inspect") == ["confirmed"] * 2
    assert not lab.inbox.waiting() and lab.supplier.tick() is None


def test_the_first_receipt_counts_though_only_the_second_transfer_was_recorded(lab):
    """The supplier's worker was away for all of the first one."""
    lab.upto("supplier", "negotiate")
    buyer_until(lab, "receive")
    transfer_again(lab)
    supplier_until(lab, lambda: lab.supplier.states().get("transfer") == "confirmed")
    used = lab.buyer.last("transfer")["remote"]
    assert lab.supplier.last("transfer")["remote"] == used
    together(lab, rounds=60)
    assert attempts(lab.buyer, "inspect") == ["confirmed"] * 2
    assert lab.supplier.states()["inspect"] == "confirmed"
    assert attempts(lab.supplier, "negotiate") == ["confirmed"]


def test_an_old_copy_under_a_former_agreement_changes_nothing(lab, monkeypatch):
    monkeypatch.setattr(B, "_settled", lambda *a: True)  # a buyer that does not wait
    lab.upto("supplier", "transfer")
    first = copy.deepcopy(last(lab, "transfer", "supplier"))
    lab.clock += 5
    lab.buyer.ask_again("negotiate")
    lab.buyer.do("negotiate")
    lab.buyer.do("transfer")
    twice = ["confirmed"] * 2
    supplier_until(lab, lambda: attempts(lab.supplier, "negotiate") == twice)
    lab.clock += 10
    late_copy(lab, first)
    lab.supplier.tick()
    assert attempts(lab.supplier, "negotiate") == ["confirmed"] * 2
    together(lab, rounds=60)
    received(lab)


def test_a_transfer_that_ended_unused_is_not_followed(lab):
    lab.upto("buyer", "receive")
    item = late_copy(lab, last(lab, "transfer", "supplier"))
    lab.edc.tp["supplier"][item].update(correlationId=new(), state="TERMINATED")
    assert lab.supplier.tick() is None
    assert attempts(lab.supplier, "transfer") == ["confirmed"]


def test_one_look_queues_one_step(lab):
    """The receipt leads on, and the newer transfer beside it does not as well."""
    lab.upto("supplier", "receive")
    item = late_copy(lab, last(lab, "transfer", "supplier"))
    lab.edc.tp["supplier"][item]["correlationId"] = new()
    assert S._look(lab.supplier.site, lab.supplier.life) is None
    assert attempts(lab.supplier, "transfer") == ["confirmed"]


class Kept:
    """A partner's address that keeps the receipt, but the supplier never sees it."""

    def __init__(self):
        self.raw = None

    def look(self, rid):
        return None

    def take(self, raw):
        self.raw = raw
        raise W.TransportError("lost")


@pytest.mark.parametrize("recorded", [False, True])
def test_a_receipt_waits_for_no_later_transfer(lab, recorded):
    """The buyer goes no further, so only the receipt itself can lead on."""
    lab.upto("supplier", "transfer")
    if recorded:
        lab.supplier.do("transfer")
    kept = Kept()
    lab.buyer.use(partner=kept)
    buyer_until(lab, "receive")
    lab.buyer.tick()
    transfer_again(lab)
    kind = "negotiate" if recorded else "transfer"
    before = attempts(lab.supplier, kind)
    supplier_until(lab, lambda: attempts(lab.supplier, kind) == [*before, "confirmed"])
    used = lab.buyer.last("transfer")["remote"]
    for x in lab.edc.tp["supplier"].values():
        if x["correlationId"] == used:
            x["state"] = "TERMINATED"  # the buyer gave up
    lab.supplier.site.desk.take(kept.raw)
    for _ in range(4):
        lab.supplier.tick(wait=16)
    assert not lab.inbox.waiting()


@pytest.mark.parametrize("at_once", [False, True])
def test_an_ended_transfer_does_not_end_a_newer_one(lab, at_once):
    """The connector shows when it ended. Nothing shows when it began any more."""
    lab.upto("supplier", "negotiate")
    first, second = Kept(), Kept()
    lab.buyer.use(partner=first)
    buyer_until(lab, "receive")
    lab.buyer.tick()
    transfer_again(lab)
    lab.buyer.use(partner=second)
    while second.raw is None or second.raw == first.raw:
        lab.buyer.tick(wait=16)
    transfer_again(lab, sha(b"third"))
    third = lab.buyer.last("transfer")["remote"]
    desk = lab.supplier.site.desk
    for kept in second, first:  # accepting the second ends the first
        desk.take(kept.raw)
        if not at_once:
            supplier_until(lab, lambda: not lab.inbox.waiting())
    supplier_until(lab, lambda: not lab.inbox.waiting())
    (item,) = (
        x for x in lab.edc.tp["supplier"].values() if x["correlationId"] == third
    )
    assert item["state"] == "STARTED"
    lab.buyer.use(partner=desk)
    together(lab, rounds=60)
    assert attempts(lab.buyer, "inspect") == ["confirmed"] * 3


@pytest.mark.parametrize("again", [False, True])
def test_accepting_a_receipt_leaves_a_newer_transfer_open(lab, again):
    """Both places that end spare transfers: the step, and the receipt without one."""
    if again:
        lab.exchange()
        transfer_again(lab)
        buyer_until(lab, "receive")
        assert lab.buyer.tick()["reason"] == "receipt-held"
        transfer_again(lab, sha(b"third"))
    else:
        lab.upto("supplier", "inspect")
        transfer_again(lab)
    used = lab.buyer.last("transfer")["remote"]
    moved = lab.edc.tp["supplier"].values()
    (newer,) = (x for x in moved if x["correlationId"] == used)
    for _ in range(4):
        lab.supplier.tick(wait=16)
    assert newer["state"] == "STARTED" and not lab.inbox.waiting()
    together(lab, rounds=60)
    assert lab.buyer.states()["inspect"] == "confirmed"


# --- one revision does not hold up another ---------------------------------------------


def ending(monkeypatch, box, after=3000):
    """Every approval in this lab ends."""
    real = Lab.approve

    def approve(self, *a, **k):
        box["end"] = self.clock + after
        at = datetime.fromtimestamp(box["end"], timezone.utc)
        until = at.strftime("%Y-%m-%dT%H:%M:%SZ")
        terms = {**W.TERMS, "policy": W.UNTIL, "until": until}
        return real(self, *a, terms=terms, **k)

    monkeypatch.setattr(Lab, "approve", approve)


def second(shop, first):
    """Another revision, one that the worker looks at after the first."""
    for n in range(100):
        made = shop.make(postcode(f"52{n:03}"))
        if made["revision"] > first["revision"]:
            break
    shop.submit(made, first["revision"])
    shop.revision = made["revision"]
    supplier_until(shop, lambda: shop.supplier.states().get("offer") == "confirmed")
    shop.obtain(replaces=first["revision"])
    return made


def test_a_transfer_from_before_the_end_is_recorded_after_it(tmp_path, monkeypatch):
    box = {}
    ending(monkeypatch, box)
    shop = Shop(tmp_path, monkeypatch)
    first = shop.first
    shop.upto("buyer", "receive")
    shop.clock += W.SETTLE
    shop.buyer.ask_again("transfer")
    shop.buyer.do("transfer")
    shop.buyer.do("receive")
    assert shop.buyer.tick()["reason"] == "receipt-held"
    shop.clock = box["end"] + 60  # the supplier's worker was away until now
    together(shop, rounds=40)
    assert shop.supplier.states()["inspect"] == "confirmed"
    second(shop, first)
    together(shop, rounds=60)
    assert shop.supplier.states()["inspect"] == "confirmed"


def test_a_person_gets_no_transfer_after_the_end(tmp_path, monkeypatch):
    box = {}
    ending(monkeypatch, box)
    shop = Shop(tmp_path, monkeypatch)
    shop.upto("buyer", "receive")
    shop.clock = box["end"] + 1
    with pytest.raises(Conflict, match="access has ended"):
        shop.buyer.ask_again("transfer")


@pytest.mark.parametrize("why", sorted(S._LATER))
def test_a_revision_that_has_to_wait_does_not_stop_the_others(
    tmp_path, monkeypatch, why
):
    shop = Shop(tmp_path, monkeypatch)
    first = shop.first
    shop.upto("supplier", "negotiate")
    real = S._follow

    def follow(site, life, one, *a):
        if one["revision"] == first["revision"]:
            raise Conflict(why)
        return real(site, life, one, *a)

    monkeypatch.setattr(S, "_follow", follow)
    second(shop, first)
    together(shop, rounds=60)
    assert shop.supplier.states()["inspect"] == "confirmed"
    told = shop.supplier.tick()
    assert told["revisions"] == [first["revision"]] and told["error"] == why


def test_damaged_records_stop_the_worker(lab, monkeypatch):
    lab.upto("supplier", "negotiate")
    real = S._follow

    def damaged(*a):
        real(*a)  # so a step is due
        raise Conflict("evidence mismatch")

    monkeypatch.setattr(S, "_follow", damaged)
    told = lab.supplier.tick()
    assert told["error"] == "evidence mismatch" and told["kind"] is None
    assert lab.supplier.states()["negotiate"] == "requested"


# --- a crash while something is recorded --------------------------------------------------


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
@pytest.mark.parametrize("at", ["_prepared", "_bound", "finish"])
def test_a_crash_while_recording_leaves_nothing_in_between(lab, monkeypatch, kind, at):
    lab.upto("supplier", kind)
    with monkeypatch.context() as m:
        m.setattr(claims.Claim, at, killed)
        with pytest.raises(Killed):
            lab.supplier.tick()
    wanted = "bound" if at == "finish" else "requested"
    assert lab.supplier.states()[kind] == wanted
    lab.clock += W.SETTLE
    lab.buyer.ask_again("negotiate")  # and the buyer goes on in another way
    together(lab, rounds=60)
    received(lab)


@pytest.mark.parametrize("listed", [False, True])
def test_a_recorded_request_that_is_gone_does_not_block_a_withdrawal(
    lab, monkeypatch, listed
):
    lab.upto("supplier", "transfer")
    with monkeypatch.context() as m:
        m.setattr(claims.Claim, "finish", killed)
        with pytest.raises(Killed):
            lab.supplier.tick()
    assert lab.supplier.states()["transfer"] == "bound"
    if not listed:  # the connector got a copy of its database from before
        lab.edc.tp["supplier"] = {}
    lab.supplier.withdraw()
    lab.supplier.finish()
    wanted = "confirmed" if listed else "conflict"
    assert lab.supplier.states()["transfer"] == wanted


@pytest.mark.parametrize("withdrawing", [False, True])
def test_a_recorded_request_is_not_given_up_at_the_first_trouble(
    lab, monkeypatch, withdrawing
):
    lab.upto("supplier", "transfer")
    with monkeypatch.context() as m:
        m.setattr(claims.Claim, "finish", killed)
        with pytest.raises(Killed):
            lab.supplier.tick()
    items = lab.edc.tp["supplier"]
    if withdrawing:
        lab.supplier.withdraw()
    with monkeypatch.context() as m:
        if withdrawing:  # listed, and for a moment it cannot be read

            def broken(*a):
                raise S.OfferError("not now")

            m.setattr(S.pull_checks, "theirs", broken)
        else:  # gone after this worker had compared its records
            m.setattr(lab.edc, "tp", {**lab.edc.tp, "supplier": {}})
            m.setattr(S, "_look", lambda *a: None)
            site = lab.supplier.site
            lab.supplier.use(side=replace(site.side, look=S._look))
        for _ in range(12):
            lab.supplier.tick(wait=30)
    assert lab.supplier.states()["transfer"] == "bound" and items


# --- the connector's database is older than the records --------------------------------------


@pytest.mark.parametrize("path", ["neg", "tp"])
def test_the_supplier_notices_that_a_contract_is_missing(lab, path):
    lab.upto("buyer", "receive")
    setattr(lab.edc, path, {**getattr(lab.edc, path), "supplier": {}})
    told = lab.supplier.tick()
    assert "does not know a recorded" in told["error"] and told["kind"] is None


def test_nothing_is_done_while_the_records_cannot_be_compared(lab):
    lab.upto("supplier", "offer")
    real = lab.edc.do

    def do(role, method, path, data):
        if (role, path) == ("supplier", "/v3/contractdefinitions/request"):
            return 500, None
        return real(role, method, path, data)

    lab.edc.do = do
    assert lab.supplier.tick()["kind"] is None
    assert lab.supplier.states()["offer"] == "requested"
    lab.edc.do = real
    lab.supplier.do("offer")


def test_another_worker_that_withdraws_meanwhile_is_no_older_database(lab, monkeypatch):
    lab.exchange()
    real, busy = operations.on_offer, []

    def read(*a):
        out = real(*a)
        if not busy:
            busy.append(1)
            lab.supplier.withdraw()
            W.tick(lab.supplier.site, "other")
        return out

    monkeypatch.setattr(S.operations, "on_offer", read)
    S._look(lab.supplier.site, lab.supplier.life)


# --- what cannot go on is said ----------------------------------------------------------------


def about_another(lab, raw):
    """A genuine receipt of this buyer about a revision our records do not have."""
    b = parse(raw)["body"]["binding"]
    order, product = b"another order", b"another product"
    pins = dict(
        b["pins"],
        orderSha256=sha(order),
        productSha256=sha(product),
        revision=sha(order + product),
        size=len(product),
    )
    same = {"profile": "identity/1", "source": sha(product), "derived": sha(product)}
    pins["mapping"] = {"profile": "identity/1", "sha256": evidence.digest(same)}
    asset = "studio-" + pins["revision"]
    agreement = copy.deepcopy(b["agreement"])
    agreement["assetId"] = agreement["policy"]["odrl:target"]["@id"] = asset
    spec = S.offers.specifications(pins["revision"], pins["productSha256"], None)
    policy = {k: v for k, v in spec["policydefinitions"].items() if k != "@context"}
    below = parse(raw)["body"]["receiptId"]
    while True:  # one that is read before the other
        ids = {"transferId": new(), "supplierTransferId": new()}
        moved = dict(b["transfer"], assetId=asset, **ids)
        made = evidence.evidence(pins, agreement, moved, policy)
        out = signature.sign(lab.signer.key, made, pins, now=int(time.time()))
        if parse(out)["body"]["receiptId"] < below:
            return pins["revision"], out


def test_a_receipt_about_nothing_we_know_waits_and_holds_nobody_up(lab):
    """As after an older copy of the records: the receipts are kept elsewhere."""
    lab.upto("supplier", "receive")
    (raw,) = lab.inbox.waiting()
    unknown, other = about_another(lab, raw)
    lab.supplier.site.desk.take(other)
    lab.supplier.withdraw()  # so that no step accepts the good one
    together(lab, rounds=40)
    assert lab.buyer.states()["inspect"] == "confirmed"
    assert lab.inbox.waiting() == [other]
    told = lab.supplier.tick()
    assert (told["reason"], told["revisions"]) == ("receipt-unmatched", [unknown])


def test_a_receipt_that_no_record_proves_is_reported(lab):
    """The supplier lost its connector before it had recorded the transfer."""
    lab.upto("supplier", "transfer")
    lab.buyer.do("receive")
    assert lab.buyer.tick()["reason"] == "receipt-held"
    lab.edc.lose("supplier")
    lab.supplier.life = NEXT
    W.adopt(lab.supplier.site)
    together(lab)
    told = lab.supplier.tick()
    assert (told["reason"], told["revisions"]) == ("receipt-unmatched", [lab.revision])
    assert len(lab.inbox.waiting()) == 1  # never accepted without a proof


def test_a_transfer_that_ended_before_the_download_can_be_asked_for_again(lab):
    lab.upto("buyer", "receive")
    for role in SIDES:
        last(lab, "transfer", role)["state"] = "TERMINATED"
    assert lab.buyer.tick()["reason"] == "refused"
    for _ in range(40):
        lab.buyer.tick(wait=30)
    assert lab.buyer.states()["receive"] == "rejected"
    lab.buyer.ask_again("transfer")
    together(lab)
    received(lab)


def test_an_answer_that_cannot_be_written_down_is_refused():
    with pytest.raises(evidence.Refused, match="answer"):
        receipts.answer({"state": "held", "receipt": {"a": "\ud800"}})


def test_many_receipts_cost_no_more_requests(lab):
    """How many wait is up to the partner."""
    lab.upto("supplier", "transfer")
    lab.buyer.do("receive")
    lab.buyer.tick()
    lab.edc.lose("supplier")
    lab.supplier.life = NEXT
    W.adopt(lab.supplier.site)
    together(lab)
    (raw,) = lab.inbox.waiting()
    asked = []
    lab.edc.before = lambda method, path: asked.append(path)
    assert lab.supplier.tick()["reason"] == "receipt-unmatched"
    alone = len(asked)
    lab.inbox.waiting = lambda: [raw] * 50
    asked.clear()
    assert lab.supplier.tick()["reason"] == "receipt-unmatched"
    assert len(asked) == alone > 0


def test_receipts_that_mix_a_real_transfer_with_another_request_cost_little(
    lab, monkeypatch
):
    lab.upto("supplier", "receive")
    (raw,) = lab.inbox.waiting()
    together(lab)
    (item,) = lab.edc.tp["supplier"].values()
    invented = {"transferId": sha(b"x"), "supplierTransferId": item["@id"]}
    monkeypatch.setattr(S, "_moved", lambda raw: invented)
    asked = []
    lab.edc.before = lambda method, path: asked.append(path)
    counts = []
    for many in 1, 50:
        lab.inbox.waiting = lambda many=many: [raw] * many
        asked.clear()
        assert lab.supplier.tick()["reason"] == "receipt-unmatched"
        counts.append(len(asked))
    assert counts[0] == counts[1] > 0


@pytest.mark.parametrize("began, ended", [(3, ["late"]), (0, [])])
def test_a_transfer_of_unknown_age_is_not_taken_for_an_older_one(began, ended):
    former = {"kind": "transfer", "state": "confirmed", "epoch": LIFE, "remote": "a"}
    w = SimpleNamespace(
        row={"epoch": LIFE}, steps=lambda: [former | {"result": {"startedAt": began}}]
    )
    late = {"@id": "late", "correlationId": "a", "state": "STARTED"}
    step = {"remote": "b", "result": {"startedAt": 5}}
    body = {"binding": {"transfer": {"supplierTransferId": "used"}}}
    spare = S._spent(w, [late | {"stateTimestamp": 9}], step, body)
    assert [x["@id"] for x in spare] == ended
