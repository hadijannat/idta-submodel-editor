# SPDX-License-Identifier: MPL-2.0
"""Odd states between two connectors, and what the two workers make of them.

They were all seen on EDC 0.18.2 after the supplier had been silent: its buyer sends the
request again, and the supplier starts one item for each copy. Neither worker sees the
other's connector here, as in reality: `simulated.View` fails the test if one tries.
"""

import errno
import functools
from types import SimpleNamespace

import pytest

import buyer as B
import delivery
import repository
import supplier as S
import worker as W
from app.services.exchange import claims, operations
from app.services.exchange.operations import STEP
from app.services.exchange.store import Unavailable, canonical, sha
from inspection import signature
from inspection.claims import parse
from inspection.ledger import Ledger
from offers import OfferError
from simulated import NEXT, SHELL, SIDES, Lab, approve, new
from test_worker import settled


@pytest.fixture
def lab(tmp_path, monkeypatch):
    return Lab(tmp_path, monkeypatch)


def upset(lab, kind, change):
    """Let the buyer ask, and let `change` happen right after its request arrived."""

    def after(method, path):
        if method == "POST" and path == W.PATHS[kind]:
            change()

    lab.edc.after = after
    out = lab.buyer.tick()
    lab.edc.after = None
    return out


def table(lab, kind):
    return lab.edc.neg if kind == "negotiate" else lab.edc.tp


def last(lab, kind, role):
    return next(reversed(table(lab, kind)[role].values()))


def end_buyer(lab, kind):
    last(lab, kind, "buyer")["state"] = "TERMINATED"


def wait_for(lab, outcome="rejected", wait=60, company=None):
    """Go on with one side until one of its steps has this outcome."""
    for _ in range(60):
        out = (company or lab.buyer).tick(wait=wait)
        if out and out["outcome"] == outcome:
            return out
        assert out is None or out["outcome"] == "waiting", out
    raise AssertionError(f"never {outcome}")


def together(lab, rounds=30, wait=16):
    """Both workers go on, whatever each of them finds."""
    for _ in range(rounds):
        lab.supplier.tick(wait=wait)
        lab.buyer.tick(wait=wait)


def received(lab):
    states = [c.states().get("inspect") for c in (lab.supplier, lab.buyer)]
    assert states == ["confirmed"] * 2, (lab.supplier.states(), lab.buyer.states())
    assert lab.inbox.count() == lab.outbox.count() == 1


def attempts(company, kind):
    return [o["state"] for o in company.ops() if o["kind"] == kind]


def asked(lab, kind):
    return len([s for s in lab.edc.sent if s[2] == W.PATHS[kind]])


# --- one request, several supplier items ---------------------------------------


def test_what_the_buyer_ended_is_ended_at_the_supplier_in_time(lab):
    """As seen: agreed by the supplier, unknown to the buyer, and open for ever."""
    lab.upto("buyer", "negotiate")

    def change():
        end_buyer(lab, "negotiate")
        last(lab, "negotiate", "supplier")["state"] = "AGREED"

    assert upset(lab, "negotiate", change)["reason"] == "ended"
    lab.supplier.tick(wait=W.GRACE - 30)
    assert last(lab, "negotiate", "supplier")["state"] == "AGREED"  # still in time
    assert lab.supplier.tick(wait=60) is None
    assert last(lab, "negotiate", "supplier")["state"] == "TERMINATED"
    assert "negotiate" not in lab.supplier.states()
    wait_for(lab)


def test_a_buyers_verdict_ends_the_transfer_on_both_sides(lab):
    lab.upto("buyer", "transfer")
    asked_for = upset(lab, "transfer", lambda: end_buyer(lab, "transfer"))
    assert (asked_for["outcome"], asked_for["reason"]) == ("waiting", "ended")
    assert lab.edc.edr == {}  # a later attempt must not find this address
    wait_for(lab)
    lab.buyer.ask_again("transfer")
    together(lab)
    received(lab)


def test_an_older_transfer_never_takes_the_place_of_a_newer_one(lab):
    """The supplier looks only after the buyer has given one up and begun another."""
    lab.upto("buyer", "transfer")
    upset(lab, "transfer", lambda: end_buyer(lab, "transfer"))
    wait_for(lab)
    lab.buyer.ask_again("transfer")
    lab.buyer.do("transfer")
    assert lab.edc.states(lab.edc.tp)["supplier"] == ["STARTED"] * 2
    for _ in range(3):
        lab.supplier.tick(wait=16)
    assert attempts(lab.supplier, "transfer") == ["confirmed"]
    used = lab.buyer.last("transfer")["remote"]
    assert lab.supplier.last("transfer")["remote"] == used
    together(lab)
    received(lab)
    assert sorted(lab.edc.states(lab.edc.tp)["supplier"]) == ["STARTED", "TERMINATED"]


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_nothing_is_final_before_late_copies_have_expired(lab, kind):
    lab.upto("buyer", kind)
    upset(lab, kind, lambda: end_buyer(lab, kind))
    started = lab.clock
    while lab.buyer.states()[kind] == "bound":
        lab.buyer.tick(wait=1)
    assert W.SETTLE <= lab.clock - started < W.SETTLE + 90
    assert lab.buyer.states()[kind] == "rejected"


@pytest.mark.parametrize("state", ["AGREED", "FINALIZING"])
def test_a_spare_negotiation_is_ended_and_the_real_one_is_used(lab, state):
    lab.upto("buyer", "negotiate")
    spare = []
    copy = lambda: spare.append(lab.edc.copy_of(lab.edc.neg, state))  # noqa: E731
    assert upset(lab, "negotiate", copy)["outcome"] == "confirmed"
    lab.supplier.do("negotiate")
    assert lab.edc.neg["supplier"][spare[0]]["state"] == "TERMINATED"
    assert asked(lab, "negotiate") == 1


def test_a_spare_transfer_stays_until_the_receipt_names_the_one_in_use(lab):
    """The supplier cannot tell which of two running transfers the buyer uses."""
    lab.upto("buyer", "transfer")
    spare = []
    copy = lambda: spare.append(lab.edc.copy_of(lab.edc.tp, "STARTED"))  # noqa: E731
    assert upset(lab, "transfer", copy)["outcome"] == "confirmed"
    lab.supplier.do("transfer")
    assert len(lab.supplier.last("transfer")["result"]["copies"]) == 2
    assert set(lab.edc.states(lab.edc.tp)["supplier"]) == {"STARTED"}
    together(lab)
    received(lab)
    used = lab.supplier.last("receive")["result"]["supplierTransferId"]
    assert used == last(lab, "transfer", "buyer")["correlationId"] != spare[0]
    assert lab.edc.tp["supplier"][spare[0]]["state"] == "TERMINATED"
    assert lab.edc.tp["supplier"][used]["state"] == "STARTED"
    assert asked(lab, "transfer") == 1


def test_the_supplier_queues_nothing_that_the_buyer_has_not_begun(lab):
    for kind in ("offer", "negotiate", "transfer"):
        lab.upto("supplier", kind)
        lab.supplier.do(kind)
        lab.place += 1
        assert STEP[STEP.index(kind) + 1] not in lab.supplier.states()
        assert lab.supplier.tick() is None


def test_a_transfer_that_is_over_counts_once_a_receipt_names_it(lab):
    """The supplier was away. Its first look comes after the buyer has cleaned up."""
    lab.upto("supplier", "negotiate")
    for kind in ("transfer", "receive"):
        lab.buyer.do(kind)
    assert lab.buyer.tick()["reason"] == "receipt-held"
    for role in SIDES:
        last(lab, "transfer", role)["state"] = "TERMINATED"
    for kind in ("negotiate", "transfer", "receive", "inspect"):
        assert len(lab.inbox.waiting()) == 1  # accepted by its own step, not before
        lab.supplier.do(kind)
    assert not lab.inbox.waiting()


def test_a_receipt_is_accepted_though_the_product_was_withdrawn_unseen(lab):
    """The buyer fetched the file, and no step of the supplier recorded that."""
    lab.upto("supplier", "negotiate")
    for kind in ("transfer", "receive"):
        lab.buyer.do(kind)
    lab.supplier.withdraw()
    assert lab.buyer.tick()["reason"] == "receipt-held"
    together(lab)
    assert not lab.inbox.waiting()
    assert lab.supplier.states()["withdraw"] == "confirmed"
    assert lab.buyer.states()["inspect"] == "confirmed"


def test_a_buyer_takes_no_other_receipt_for_its_own(lab):
    """One it signed as well, but that is not the one it keeps."""
    lab.upto("supplier", "receive")
    (raw,) = lab.outbox.waiting()
    body = parse(raw)["body"]
    known, before = lab.signer.known[lab.product], body["issuedAt"] - 5
    other = signature.sign(lab.signer.key, body["binding"], known, now=before)
    assert parse(other)["body"]["receiptId"] == body["receiptId"] and other != raw
    look = lambda rid: {"state": "accepted", "receipt": parse(other)}  # noqa: E731
    lab.buyer.use(partner=SimpleNamespace(look=look))
    assert "another receipt" in lab.buyer.tick(wait=300)["error"]
    assert not lab.outbox.marked(body["receiptId"])


def test_nothing_is_accepted_while_a_spare_copy_is_open(lab, monkeypatch):
    lab.upto("supplier", "receive")
    spare = lab.edc.copy_of(lab.edc.tp, "STARTED")
    with monkeypatch.context() as m:
        m.setattr(S.agreements, "end", lambda *a: None)  # the connector is slow
        lab.supplier.do("receive")
        assert lab.supplier.do("inspect", "waiting")["reason"] == "spare-copies"
    lab.supplier.finish("inspect")
    assert lab.edc.tp["supplier"][spare]["state"] == "TERMINATED"


def test_a_copy_that_came_after_the_record_can_be_the_one_in_use(lab):
    lab.upto("buyer", "receive")
    late = lab.edc.copy_of(lab.edc.tp, "STARTED")
    assert late not in lab.supplier.last("transfer")["result"]["copies"]
    # The buyer's connector took the later answer.
    last(lab, "transfer", "buyer")["correlationId"] = late
    out = lab.buyer.tick()
    assert "transfer changed" in out["error"]  # what was confirmed no longer holds
    lab.buyer.ask_again("transfer")
    together(lab)
    received(lab)
    states = lab.edc.states(lab.edc.tp)
    assert states["supplier"].count("STARTED") == states["buyer"].count("STARTED") == 1


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_asking_again_leaves_one_transfer_open(lab, kind):
    lab.upto("buyer", kind)
    upset(lab, kind, lambda: end_buyer(lab, kind))
    wait_for(lab)
    lab.buyer.ask_again(kind)
    together(lab)
    received(lab)
    assert attempts(lab.buyer, kind) == ["rejected", "confirmed"]
    assert lab.edc.states(lab.edc.tp)["buyer"].count("STARTED") == 1
    for company in (lab.supplier, lab.buyer):
        company.withdraw()
        company.finish()
    assert "STARTED" not in sum(lab.edc.states(lab.edc.tp).values(), [])


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_a_person_can_ask_again_while_nothing_was_received(lab, kind):
    """A confirmed step too. The supplier follows, and one receipt comes of it."""
    lab.upto("buyer", "receive")
    lab.buyer.ask_again(kind)
    together(lab)
    received(lab)
    assert attempts(lab.buyer, kind) == ["confirmed"] * 2
    for step in ("negotiate", "transfer"):
        one, two = (c.last(step)["remote"] for c in (lab.supplier, lab.buyer))
        assert one == two
    assert lab.edc.states(lab.edc.tp)["buyer"] == ["STARTED", "TERMINATED"]
    assert lab.edc.states(lab.edc.tp)["supplier"] == ["STARTED", "TERMINATED"]


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_a_supplier_that_was_away_records_only_what_is_in_use(lab, kind):
    """The buyer asked twice before the supplier's worker looked once."""
    lab.upto("supplier", kind)
    lab.clock += W.SETTLE  # a buyer asks again only when no copy can arrive any more
    lab.buyer.ask_again(kind)
    while lab.buyer.states().get("receive") != "confirmed":
        out = lab.buyer.tick(wait=1)
        assert out is None or out["outcome"] == "confirmed", out
    together(lab)
    received(lab)
    assert attempts(lab.supplier, kind) == ["confirmed"]
    assert lab.supplier.last(kind)["remote"] == lab.buyer.last(kind)["remote"]


def test_a_supplier_that_was_away_catches_up_with_everything(lab):
    lab.upto("supplier", "negotiate")
    for kind in ("transfer", "receive"):
        lab.buyer.do(kind)
    assert lab.buyer.tick()["reason"] == "receipt-held"
    kinds = [lab.supplier.tick()["kind"] for _ in range(4)]
    assert kinds == ["negotiate", "transfer", "receive", "inspect"]
    lab.buyer.finish("inspect")
    received(lab)


def test_several_agreements_wait_for_the_transfer_that_names_one(lab):
    lab.upto("supplier", "negotiate")
    lab.buyer.ask_again("negotiate")
    lab.buyer.do("negotiate")
    assert lab.edc.states(lab.edc.neg)["supplier"] == ["FINALIZED"] * 2
    assert lab.supplier.tick() is None
    lab.buyer.do("transfer")
    lab.supplier.do("negotiate")
    assert (
        lab.supplier.last("negotiate")["remote"]
        == (lab.buyer.last("negotiate")["remote"])
    )


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_an_observation_stands_though_its_item_has_ended_since(lab, monkeypatch, kind):
    """It was bound, the worker died, and the buyer ended it in the meantime."""
    lab.upto("supplier", kind)

    class Killed(BaseException):
        pass

    def die(*a, **k):
        raise Killed

    with monkeypatch.context() as m:
        m.setattr(claims.Claim, "finish", die)
        with pytest.raises(Killed):
            lab.supplier.tick()
    assert lab.supplier.states()[kind] == "bound"
    if kind == "transfer":
        for role in SIDES:
            last(lab, kind, role)["state"] = "TERMINATED"
    lab.supplier.do(kind, wait=400)


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_a_restarted_connector_proves_no_rejection(lab, kind):
    lab.upto("buyer", kind)
    upset(lab, kind, lambda: end_buyer(lab, kind))
    while lab.buyer.reasons()[-1:] != ["ended"]:
        lab.buyer.tick(wait=1)
    lab.clock += W.SETTLE

    def restart(method, path):
        if path == f"{W.PATHS[kind]}/request":
            lab.buyer.life = NEXT

    lab.edc.after = restart  # the last look is at the new, empty connector
    assert lab.buyer.tick()["outcome"] == "waiting"
    assert lab.buyer.states()[kind] == "bound"


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_a_request_the_connector_does_not_know_is_not_sent_again(lab, kind):
    """As after an older copy of its database was put back."""
    lab.upto("buyer", kind)
    upset(lab, kind, lambda: end_buyer(lab, kind))
    del table(lab, kind)["buyer"][lab.buyer.last(kind)["remote"]]
    wait_for(lab)
    assert asked(lab, kind) == 1
    lab.buyer.ask_again(kind)
    together(lab)
    received(lab)


def test_other_products_are_left_alone(lab):
    lab.upto("buyer", "transfer")
    other = {}

    def change():
        for role in SIDES:
            x = dict(last(lab, "transfer", role), assetId="studio-x")
            x.update({k: new() for k in ("@id", "correlationId", "contractId")})
            other[role] = lab.edc.tp[role][x["@id"]] = x
        lab.edc.edr["x"] = {"@id": "x", "assetId": "studio-x"}

    upset(lab, "transfer", change)
    together(lab)
    received(lab)
    for company in (lab.supplier, lab.buyer):
        company.withdraw()
        company.finish()
    assert [other[r]["state"] for r in SIDES] == ["STARTED"] * 2
    assert list(lab.edc.edr) == ["x"]


def test_a_buyer_that_names_no_partner_confirms_nothing(lab):
    lab.upto("buyer", "transfer")
    none = lambda: last(lab, "transfer", "buyer").update(correlationId=None)  # noqa: E731
    assert upset(lab, "transfer", none)["outcome"] == "waiting"
    assert lab.edc.states(lab.edc.tp)["supplier"] == ["STARTED"]


def test_a_transfer_only_the_supplier_completed_can_be_asked_again(lab):
    """Its download is refused. After a while a person may ask for another."""
    lab.upto("buyer", "receive")
    last(lab, "transfer", "supplier")["state"] = "COMPLETED"
    out = lab.buyer.tick()
    assert (out["kind"], out["reason"]) == ("receive", "refused")
    started = lab.clock
    wait_for(lab, wait=30)
    assert lab.clock - started >= W.GRACE
    assert lab.buyer.states()["receive"] == "rejected"
    lab.buyer.ask_again("transfer")
    together(lab)
    received(lab)
    assert lab.edc.states(lab.edc.tp)["supplier"] == ["COMPLETED", "STARTED"]


def test_a_refused_download_can_become_possible_again(lab):
    lab.upto("buyer", "receive")
    item = last(lab, "transfer", "supplier")
    item["state"] = "SUSPENDED"
    assert lab.buyer.tick()["reason"] == "refused"
    item["state"] = "STARTED"
    lab.buyer.do("receive", wait=60)


def test_settling_starts_when_the_end_was_seen(lab):
    """Other failures of this step, or of another one, do not shorten the wait."""
    lab.upto("buyer", "transfer")
    upset(lab, "transfer", lab.edc.edr.clear)  # waits for another reason
    lab.clock += W.SETTLE
    end_buyer(lab, "transfer")
    seen = lab.clock
    while lab.buyer.states()["transfer"] == "bound":
        lab.buyer.tick(wait=1)
    assert lab.clock - seen >= W.SETTLE


def test_settling_does_not_count_from_another_step(lab):
    lab.upto("buyer", "negotiate")
    for kind in ("negotiate", "transfer"):
        upset(lab, kind, functools.partial(end_buyer, lab, kind))
        seen = lab.clock
        out = None
        while lab.buyer.states()[kind] == "bound":
            out = lab.buyer.tick(wait=1) or out
        assert (out["kind"], out["outcome"]) == (kind, "rejected")
        assert lab.clock - seen >= W.SETTLE
        lab.buyer.ask_again(kind)
        if kind == "negotiate":
            lab.buyer.do(kind)


def test_an_address_that_stays_is_noticed(lab):
    lab.exchange()
    settled(lab.buyer)
    real, kept = lab.edc.do, dict(lab.edc.edr)

    def keep(role, method, path, data):
        out = real(role, method, path, data)
        lab.edc.edr.update(kept)
        return out

    lab.edc.do = keep
    assert lab.buyer.tick()["outcome"] == "waiting"
    lab.edc.do = real
    lab.buyer.do("withdraw", wait=15)


def test_a_busy_store_is_only_a_delay(lab, monkeypatch):
    def busy(*a, **k):
        raise Unavailable("store unavailable")

    with monkeypatch.context() as m:
        m.setattr(repository, "store", busy)
        out = lab.supplier.tick()
    assert (out["outcome"], out["reason"]) == ("waiting", "store-busy")
    lab.supplier.do("store", wait=15)


# --- receipts --------------------------------------------------------------------


def test_a_receipt_for_another_transfer_is_never_accepted(lab):
    lab.upto("supplier", "receive")
    (item,) = lab.edc.tp["supplier"].values()
    step = lab.supplier.last("transfer")
    lab.edc.tp["supplier"] = {}  # nothing but the record names the transfer
    held = lab.supplier.site.desk.ledger.waiting()
    w = S._Record(lab.supplier.site, lab.revision, lab.supplier.life, {})
    assert S._compare(w, step, held[0])["binding"]["transfer"]["transferId"]
    other = dict(step, result=dict(step["result"], copies=[new()]))
    with pytest.raises(W.evidence.Refused, match="unknown-transfer"):
        S._compare(w, other, held[0])
    assert item["@id"] in step["result"]["copies"]


@pytest.mark.parametrize("what", ["agreement", "size", "policy"])
def test_a_receipt_must_agree_with_the_suppliers_own_records(lab, monkeypatch, what):
    lab.upto("supplier", "receive")
    if what == "agreement":
        step = lab.supplier.last("transfer")
        wrong = dict(step["intent"]["agreement"], contractSigningDate=lab.clock - 9)
        changed = dict(step, intent=dict(step["intent"], agreement=wrong))
        monkeypatch.setattr(W.Work, "transfer", lambda w: changed)
    elif what == "size":
        real = operations.revision
        more = lambda *a: dict(real(*a), size=1)  # noqa: E731
        monkeypatch.setattr(operations, "revision", more)
    else:
        monkeypatch.setattr(W, "until", lambda w: "2099-01-31T12:00:00Z")
    out = lab.supplier.tick()
    assert (out["kind"], out["reason"]) == ("receive", "receipt-refused")
    assert lab.inbox.waiting() and lab.supplier.states()["receive"] == "requested"
    monkeypatch.undo()


def test_the_buyer_waits_until_the_supplier_has_accepted(lab):
    lab.upto("supplier", "receive")
    for _ in range(3):
        assert lab.buyer.tick(wait=300)["reason"] == "receipt-held"
    (rid,) = [parse(raw)["body"]["receiptId"] for raw in lab.outbox.waiting()]
    assert not lab.outbox.marked(rid)
    lab.supplier.do("receive")
    assert lab.buyer.tick(wait=300)["reason"] == "receipt-held"
    lab.supplier.do("inspect")
    lab.buyer.do("inspect", wait=300)
    assert lab.outbox.marked(rid) and lab.signer.runs == 1


def test_a_receipt_is_accepted_after_the_product_was_withdrawn(lab):
    """The buyer had received it before. Both sides can still prove that."""
    lab.upto("supplier", "receive")
    lab.supplier.withdraw()
    lab.supplier.finish()
    assert lab.inbox.waiting() == []
    lab.buyer.finish("inspect")
    assert lab.outbox.count() == lab.inbox.count() == 1


def test_a_receipt_is_accepted_after_the_supplier_lost_its_connector(lab):
    lab.upto("supplier", "receive")
    lab.edc.lose("supplier")
    lab.supplier.life = NEXT
    W.adopt(lab.supplier.site)
    lab.supplier.tick()
    lab.buyer.finish("inspect")
    assert lab.outbox.count() == lab.inbox.count() == 1


def fetch_again(lab):
    """The buyer's connector lost its state, and a person orders the product again."""
    lab.edc.lose("buyer")
    lab.buyer.life = NEXT
    W.adopt(lab.buyer.site)
    lab.clock += W.SETTLE
    lab.obtain()
    for kind in STEP[: STEP.index("inspect")]:
        lab.buyer.do(kind)


@pytest.mark.parametrize("withdrawn", [False, True])
def test_a_buyer_that_fetches_the_product_again_gets_its_receipt_accepted(
    lab, withdrawn
):
    lab.exchange()
    before = lab.supplier.ops()
    fetch_again(lab)
    copied = lab.edc.copy_of(lab.edc.tp, "STARTED")
    assert lab.buyer.tick()["reason"] == "receipt-held"
    if withdrawn:
        lab.supplier.withdraw()
    together(lab)
    assert attempts(lab.buyer, "inspect") == ["confirmed"] * 2
    assert lab.inbox.count() == lab.outbox.count() == 2 and not lab.inbox.waiting()
    used = last(lab, "transfer", "buyer")["correlationId"]
    states = {i: x["state"] for i, x in lab.edc.tp["supplier"].items()}
    assert len(states) == 3 and states[copied] == "TERMINATED"
    left = {i for i, state in states.items() if state == "STARTED"}
    assert left == (set() if withdrawn else {used})
    if not withdrawn:  # the supplier's own record of the first exchange stands
        assert lab.supplier.ops() == before


def test_a_second_receipt_waits_until_the_former_transfer_is_over(lab, monkeypatch):
    lab.exchange()
    fetch_again(lab)
    assert lab.buyer.tick()["reason"] == "receipt-held"
    with monkeypatch.context() as m:
        m.setattr(S.agreements, "end", lambda *a: None)
        for _ in range(3):
            assert lab.supplier.tick() is None
        assert len(lab.inbox.waiting()) == 1
    lab.supplier.tick()
    lab.supplier.tick()
    assert not lab.inbox.waiting()


@pytest.mark.parametrize("wrong", ["request", "contract", "asset", "gone"])
def test_a_second_receipt_needs_its_transfer_on_the_connector(lab, wrong):
    lab.exchange()
    fetch_again(lab)
    assert lab.buyer.tick()["reason"] == "receipt-held"
    item = last(lab, "transfer", "supplier")
    if wrong == "gone":
        del lab.edc.tp["supplier"][item["@id"]]
    else:
        key = {"request": "correlationId", "contract": "contractId"}.get(wrong)
        item[key or "assetId"] = new() if key else "studio-x"
    together(lab)
    assert len(lab.inbox.waiting()) == 1
    assert attempts(lab.buyer, "inspect") == ["confirmed", "requested"]
    told = lab.supplier.tick()  # and it goes on with everything else
    assert (told["kind"], told["reason"]) == (None, "receipt-unmatched")
    assert told["revisions"] == [lab.revision]


# --- one side alone ----------------------------------------------------------------


def test_the_supplier_alone_lost_its_state_and_one_receipt_comes_of_it(lab):
    """The buyer keeps a contract that no longer means anything, and gets no bytes."""
    lab.upto("buyer", "transfer")
    lab.edc.lose("supplier")
    lab.supplier.life = NEXT
    W.adopt(lab.supplier.site)
    lab.approve()
    for kind in ("store", "discover", "offer"):
        lab.supplier.do(kind)
    assert lab.buyer.tick()["reason"] == "ended"
    wait_for(lab)
    lab.buyer.ask_again("negotiate")
    together(lab)
    received(lab)


@pytest.mark.parametrize("role", SIDES)
def test_one_side_can_stop_for_long_at_any_point(lab, role):
    """Whichever worker is away, the other neither fails nor repeats anything."""
    lab.upto("supplier", "offer")
    lab.supplier.do("offer")
    lab.obtain()
    here, away = lab.supplier, lab.buyer
    if role == "supplier":
        here, away = away, here
    for _ in range(12):
        for _ in range(6):
            here.tick(wait=60)
        away.tick(wait=60)
    together(lab)
    received(lab)
    assert asked(lab, "negotiate") == asked(lab, "transfer") == 1


# --- withdrawal ----------------------------------------------------------------


@pytest.mark.parametrize("role", SIDES)
def test_withdrawal_closes_access_without_the_partners_worker(lab, role):
    """Only this side works, and the partner's connector hears of nothing."""
    lab.exchange()
    lab.edc.apart = True
    company = getattr(lab, role)
    settled(company)
    company.do("withdraw")
    assert lab.edc.states(lab.edc.tp)[role] == ["TERMINATED"]
    if role == "supplier":
        assert lab.edc.edr  # the buyer still has its address, and it opens nothing
        (token,) = lab.edc.tokens.values()
        assert lab.edc.download({"Authorization": token})[0] == 403
        assert B.on_offer(lab.buyer.site, SHELL) is None
    else:
        assert lab.edc.edr == {}


@pytest.mark.parametrize("role", SIDES)
def test_a_transfer_left_by_an_earlier_connector_is_ended(lab, role):
    lab.exchange()
    company = getattr(lab, role)
    settled(company)
    company.life = NEXT  # recorded in one lifetime, still listed in another
    company.do("withdraw")
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}


def test_withdrawal_ends_what_the_store_does_not_know(lab):
    lab.exchange()
    lab.edc.copy_of(lab.edc.tp, "STARTED")
    lab.edc.copy_of(lab.edc.neg, "AGREED")
    lab.supplier.withdraw()
    lab.supplier.finish()
    states = lab.edc.states(lab.edc.tp)
    assert set(states["supplier"]) == {"TERMINATED"}
    assert "AGREED" not in lab.edc.states(lab.edc.neg)["supplier"]


@pytest.mark.parametrize("role", SIDES)
@pytest.mark.parametrize("code", [409, 500])
def test_withdrawal_is_not_confirmed_while_a_transfer_runs(lab, role, code):
    lab.exchange()
    company = getattr(lab, role)
    company.withdraw()
    real = lab.edc.do

    def refuse(who, method, path, data):
        return (code, None) if path.endswith("terminate") else real(
            who, method, path, data
        )  # fmt: skip

    lab.edc.do = refuse
    for _ in range(3):
        assert company.tick(wait=W.SETTLE)["outcome"] == "waiting"
    assert "STARTED" in lab.edc.states(lab.edc.tp)[role]
    lab.edc.do = real
    company.finish()
    assert lab.edc.states(lab.edc.tp)[role] == ["TERMINATED"]


def test_a_transfer_that_cannot_be_confirmed_is_ended_too(lab):
    lab.upto("buyer", "transfer")
    out = upset(lab, "transfer", lab.edc.edr.clear)
    assert out["outcome"] == "waiting" and lab.buyer.states()["transfer"] == "bound"
    lab.buyer.withdraw()
    lab.buyer.finish()
    assert lab.buyer.states()["transfer"] == "rejected"
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}


def test_a_revision_exchanged_in_two_lifetimes_can_be_withdrawn(lab):
    lab.exchange()
    for company in (lab.supplier, lab.buyer):
        lab.edc.lose(company.role)
        company.life = NEXT
        W.adopt(company.site)
    lab.approve()
    for kind in ("store", "discover", "offer"):
        lab.supplier.do(kind)
    lab.obtain()
    together(lab)
    assert attempts(lab.buyer, "inspect") == ["confirmed"] * 2
    for company in (lab.supplier, lab.buyer):
        company.withdraw()
        company.finish()


def test_a_full_disk_does_not_keep_the_offer_open(lab, monkeypatch):
    lab.exchange()
    settled(lab.supplier)
    lab.services.registry.log.clear()

    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")

    # The settling look has retired the file already: this one fails before that.
    with monkeypatch.context() as m:
        m.setattr(delivery, "retire", full)
        out = lab.supplier.tick()
    assert (out["outcome"], out["reason"]) == ("waiting", "local")
    assert lab.edc.offered["contractdefinitions"] == {}
    assert lab.services.registry.db == {}
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}
    lab.supplier.do("withdraw", wait=60)


def test_unregistering_does_not_need_a_connector(lab):
    lab.exchange()
    lab.supplier.withdraw()
    lab.supplier.site.connector.down = True
    assert lab.services.registry.db
    lab.supplier.tick()
    assert lab.services.registry.db == {}


@pytest.mark.parametrize("state", ["TERMINATED", "FINALIZING"])
def test_an_agreement_only_the_buyer_finished_can_be_withdrawn(lab, state):
    lab.upto("buyer", "negotiate")
    alone = lambda: last(lab, "negotiate", "supplier").update(state=state)  # noqa: E731
    assert upset(lab, "negotiate", alone)["outcome"] == "confirmed"
    assert lab.supplier.tick() is None  # nothing that it could record
    for company in (lab.supplier, lab.buyer):
        company.withdraw()
        company.finish()
    assert lab.edc.states(lab.edc.neg)["supplier"] == ["TERMINATED"]


def test_a_buyer_whose_supplier_lost_everything_can_withdraw(lab):
    lab.exchange()
    lab.edc.lose("supplier")
    lab.buyer.withdraw()
    lab.buyer.finish()
    assert lab.edc.states(lab.edc.tp)["buyer"] == ["TERMINATED"]
    assert lab.edc.edr == {}


@pytest.mark.parametrize("role", SIDES)
def test_many_exchanges_do_not_keep_a_transfer_open(lab, role):
    lab.exchange()
    for _ in range(200):
        x = dict(last(lab, "negotiate", role), assetId="studio-x")
        x["@id"] = new()
        lab.edc.neg[role][x["@id"]] = x
    company = getattr(lab, role)
    company.withdraw()
    company.finish()
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}


def test_settling_starts_with_the_answer_not_the_request(lab):
    lab.upto("buyer", "transfer")
    kept = {}

    def hide():
        kept.update(lab.edc.edr)
        lab.edc.edr.clear()

    upset(lab, "transfer", hide)
    lab.edc.edr.update(kept)
    lab.buyer.do("transfer", wait=W.SETTLE)  # long after it was sent
    lab.buyer.withdraw(wait=0)
    assert lab.buyer.tick()["reason"] == "settling"


def test_an_ended_copy_does_not_end_the_transfer_in_use(lab):
    lab.upto("buyer", "transfer")
    kept = {}

    def change():
        lab.edc.copy_of(lab.edc.tp, "TERMINATED")
        kept.update(lab.edc.edr)
        lab.edc.edr.clear()  # the address takes a while

    assert upset(lab, "transfer", change)["outcome"] == "waiting"
    for _ in range(5):
        out = lab.buyer.tick(wait=301)
        assert out["outcome"] == "waiting" and out["reason"] != "ended"
    assert lab.edc.states(lab.edc.tp)["buyer"] == ["STARTED"]
    lab.edc.edr.update(kept)
    lab.buyer.do("transfer", wait=301)
    together(lab)
    received(lab)


def test_settling_counts_from_the_newest_request(lab):
    lab.upto("buyer", "transfer")
    lab.clock += 400  # the negotiation is long over, the transfer is not
    lab.buyer.do("transfer")
    lab.buyer.withdraw(wait=5)
    assert lab.buyer.tick()["reason"] == "settling"


def test_the_supplier_settles_from_its_own_first_look(lab):
    """It cannot know when the buyer sent last, so it counts from closing everything."""
    lab.exchange()
    lab.supplier.withdraw(wait=W.SETTLE * 9)
    assert lab.supplier.tick()["reason"] == "settling"
    closed = lab.clock
    late = lab.edc.copy_of(lab.edc.tp, "STARTED")
    lab.supplier.finish(wait=1, tries=300)
    assert W.SETTLE <= lab.clock - closed < W.SETTLE + 60
    assert lab.edc.tp["supplier"][late]["state"] == "TERMINATED"


def test_a_supplier_nobody_asked_does_not_wait(lab):
    lab.upto("buyer", "store")
    lab.supplier.withdraw(wait=0)
    lab.supplier.do("withdraw")


@pytest.mark.parametrize("role", SIDES)
def test_settling_is_judged_before_looking(lab, monkeypatch, role):
    """Otherwise a copy could arrive after the look and before the judgement."""
    lab.exchange()  # its last step waited 15 seconds
    company, real = getattr(lab, role), W.close
    if role == "supplier":
        company.withdraw()
        assert company.tick()["reason"] == "settling"
        lab.clock += W.SETTLE - 5
    else:
        company.withdraw(wait=W.SETTLE - 5 - 15)

    def slow(*args):
        out = real(*args)
        lab.clock += 10
        return out

    monkeypatch.setattr(W, "close", slow)
    assert company.tick()["reason"] == "settling"
    company.do("withdraw", wait=60)


def test_settling_covers_the_life_of_a_request_and_two_clocks():
    assert W.SETTLE >= 60 + 5 + operations.SKEW  # identity token, its leeway


def test_withdrawal_waits_for_copies_that_may_still_arrive(lab):
    lab.upto("buyer", "receive")
    for company in (lab.supplier, lab.buyer):
        company.withdraw(wait=0)
        assert company.tick()["reason"] == "settling"
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}  # at once
    closed, late = lab.clock, lab.edc.copy_of(lab.edc.tp, "STARTED")
    for company in (lab.supplier, lab.buyer):
        company.finish(wait=1, tries=300)
    assert lab.clock - closed >= W.SETTLE
    assert lab.edc.tp["supplier"][late]["state"] == "TERMINATED"


# --- a worker that was replaced ---------------------------------------------------


def slow(real, lab, seconds):
    def call(*a, **k):
        out = real(*a, **k)
        lab.clock += seconds
        return out

    return call


def test_a_replaced_receiver_stores_nothing(lab, monkeypatch):
    lab.upto("buyer", "receive")
    pull = B.pull_checks
    monkeypatch.setattr(pull, "receive", slow(pull.receive, lab, 181))
    assert lab.buyer.tick()["outcome"] == "lease-lost"
    with pytest.raises((OSError, ValueError)):
        lab.buyer.blobs.get("buyer", lab.pins["productSha256"])


def test_a_replaced_inspector_writes_no_receipt(lab):
    lab.upto("buyer", "inspect")
    lab.signer.inspect = slow(lab.signer.inspect, lab, 601)
    assert lab.buyer.tick()["outcome"] == "lease-lost"
    assert lab.outbox.count() == lab.inbox.count() == 0


@pytest.mark.parametrize("role", SIDES)
def test_a_replaced_worker_accepts_nothing(lab, monkeypatch, role):
    lab.upto(*("supplier", "inspect") if role == "supplier" else ("buyer", "accepted"))
    owner = S if role == "supplier" else lab.signer
    name = "_receipt" if role == "supplier" else "candidate"
    monkeypatch.setattr(owner, name, slow(getattr(owner, name), lab, 601))
    accepted = []
    monkeypatch.setattr(Ledger, "accept", lambda *a: accepted.append(a))
    out = getattr(lab, role).tick(wait=15)
    assert out["outcome"] == "lease-lost" and accepted == []


@pytest.mark.parametrize("kind", ["offer", "withdraw"])
def test_a_late_worker_does_not_touch_the_delivery_markers(lab, monkeypatch, kind):
    lab.upto("supplier", "offer")
    if kind == "withdraw":
        lab.supplier.do("offer")
        lab.supplier.withdraw()
    seen = []
    for name in ("stage", "retire"):
        monkeypatch.setattr(delivery, name, lambda *a: seen.append(a))
    real = claims.claim

    def late(*a):
        k = real(*a)
        lab.clock += 180 - W.MARGIN
        return k

    monkeypatch.setattr(claims, "claim", late)
    assert lab.supplier.tick()["outcome"] == "waiting" and seen == []


def test_steps_of_a_lost_connector_do_not_crowd_out_a_withdrawal(lab):
    lab.exchange()
    for i in range(50):
        order, product = f"o{i}".encode(), f"p{i}".encode()
        digest = sha(product)
        same = {"profile": "identity/1", "source": digest, "derived": digest}
        mapping = dict(lab.pins["mapping"], sha256=sha(canonical(same).encode()))
        pins = dict(
            lab.pins,
            orderSha256=sha(order),
            productSha256=digest,
            size=len(product),
            revision=sha(order + product),
            mapping=mapping,
        )
        approval = approve(pins, shell=f"urn:shell:{i}")
        s = lab.supplier
        args = order, product, pins, approval, s.life, lab.clock
        operations.submit(s.store, s.blobs, "supplier", *args)
    lab.clock += 1
    lab.supplier.withdraw()
    lab.edc.lose("supplier")
    lab.supplier.do("withdraw", wait=60)


@pytest.mark.parametrize("role,kind", [("supplier", "offer"), ("buyer", "negotiate")])
def test_adoption_notices_another_restart(lab, monkeypatch, role, kind):
    lab.upto(role, kind)
    company, lives = getattr(lab, role), [NEXT, sha(b"third life")]
    monkeypatch.setattr(W, "life", lambda site: lives.pop(0))
    with pytest.raises(OfferError, match="restarted again"):
        W.adopt(company.site)
    assert company.states()[kind] == "requested"


def test_attempts_of_another_lifetime_are_not_passed_over(lab):
    lab.upto("buyer", "transfer")
    upset(lab, "transfer", lambda: end_buyer(lab, "transfer"))
    wait_for(lab)
    lab.edc.lose("buyer")
    lab.buyer.life = NEXT
    W.adopt(lab.buyer.site)
    lab.obtain()
    for kind in ("store", "discover", "offer"):
        lab.buyer.do(kind)
    item = operations.due(lab.buyer.store, "buyer", NEXT, lab.clock)[0]
    k = claims.claim(lab.buyer.store, "buyer", item["id"], "w", NEXT, lab.clock)
    w = W.Work(lab.buyer.site, k)
    assert w.known("transfer") == set()
    with pytest.raises(OfferError, match="no transfer"):
        w.transfer()
