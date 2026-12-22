# SPDX-License-Identifier: MPL-2.0
"""The worker with the lab's real clients, against two simulated connectors.

The odd states here were all seen on EDC 0.18.2 after the supplier had been silent:
its buyer sends the request again, and the supplier starts one item for each copy.
"""

import base64
import copy
import errno
import functools
import json
import re
import time
import uuid
from pathlib import Path

import pytest

import agreements
import delivery
import offers
import transfers
import worker as W
from app.services.exchange import claims, operations
from app.services.exchange.store import Unavailable
from offers import OfferError
from test_worker import LIFE, NEXT, ORG, TOKEN, Lab, Wire, _load, approve, sha

HERE = Path(__file__).resolve().parent
AGREED = json.loads((HERE / "agreement-wire.json").read_text())
PULLED = json.loads((HERE / "pull-wire.json").read_text().replace("PLACEHOLDER", TOKEN))
REAL = [
    (module, name, getattr(module, name))
    for module, names in (
        (agreements, ("negotiate", "_list", "_m")),
        (transfers, ("authorize",)),
        (delivery, ("stage", "retire")),
        (W, ("_close",)),
    )
    for name in names
]
SIDES = ("supplier", "buyer")


def new():
    return str(uuid.uuid4())


class Clock:
    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    time = staticmethod(time.time)


class Connectors(Wire):
    """Both management interfaces with their negotiations, transfers and addresses."""

    def __init__(self, keys):
        super().__init__()
        self._keys, self.after = keys, None
        self.reset()

    def reset(self):
        self.neg = {r: {} for r in SIDES}
        self.tp = {r: {} for r in SIDES}
        self.agr = {r: {} for r in SIDES}
        self.edr = {}

    def request(self, method, url, body=b"", headers=None):
        role, path = re.match(
            r"http://(\w+):8188/management(/v3/.*)", url
        ).groups()  # fmt: skip
        if method != "GET" and not path.endswith("/request"):
            self.sent.append((method, role, path))
        status, out = self.do(role, method, path, json.loads(body) if body else None)
        if self.after:
            self.after(method, path)
        return status, {}, b"" if out is None else json.dumps(out).encode()

    def do(self, role, method, path, data):
        kind, *rest = path.split("/")[2:]
        if kind == "contractdefinitions":
            return 200, []
        if kind == "contractagreements":
            return 200, self.agr[role][rest[0]]
        if kind == "edrs":
            if rest == ["request"]:
                return 200, list(self.edr.values())
            if method == "DELETE":
                return (204 if self.edr.pop(rest[0], None) else 404), None
            return 200, PULLED["edr"]
        table = self.neg if kind == "contractnegotiations" else self.tp
        if method == "POST" and not rest:
            made = self.negotiate(data) if table is self.neg else self.start(data)
            return 200, {"@type": "IdResponse", "@id": made}
        if rest == ["request"]:
            return 200, list(table[role].values())
        item = table[role].get(rest[0])
        if item is None:
            return 404, None
        if rest[1:] == ["agreement"]:
            return 200, self.agr[role][item["contractAgreementId"]]
        if rest[1:] == ["terminate"]:
            if item["state"] in ("TERMINATED", "FINALIZED", "COMPLETED"):  # as in EDC
                return 409, None
            item["state"] = "TERMINATED"
            peer = table["buyer"].get(item["correlationId"])
            if peer and peer["correlationId"] == item["@id"]:
                peer["state"] = "TERMINATED"
            return 204, None
        return 200, item

    def negotiate(self, data):
        ids, own = {r: new() for r in SIDES}, {r: new() for r in SIDES}
        asset, now, shared = (
            data["policy"]["odrl:target"]["@id"],
            int(time.time()) - 100,
            new(),
        )
        for role, peer in zip(SIDES, reversed(SIDES)):
            self.neg[role][ids[role]] = dict(
                AGREED[role],
                assetId=asset,
                createdAt=now * 1000,
                correlationId=ids[peer],
                contractAgreementId=own[role],
                **{"@id": ids[role]},
            )
            agreed = copy.deepcopy(AGREED[role + "ById"])
            agreed.update({"@id": own[role], "agreementId": shared, "assetId": asset})
            agreed["contractSigningDate"] = now
            agreed["policy"]["odrl:target"] = {"@id": asset}
            self.agr[role][own[role]] = agreed
        return ids["buyer"]

    def start(self, data):
        ids = {r: new() for r in SIDES}
        mine = next(
            n
            for n in self.neg["buyer"].values()
            if n["contractAgreementId"] == data["contractId"]
        )
        theirs = self.neg["supplier"][mine["correlationId"]]["contractAgreementId"]
        contract = {"buyer": data["contractId"], "supplier": theirs}
        at = (int(time.time()) - 90) * 1000
        for role, peer in zip(SIDES, reversed(SIDES)):
            self.tp[role][ids[role]] = dict(
                PULLED[role],
                assetId=mine["assetId"],
                contractId=contract[role],
                correlationId=ids[peer],
                stateTimestamp=at,
                **{"@id": ids[role]},
            )
        b = ids["buyer"]
        self.edr[b] = dict(
            PULLED["entry"],
            transferProcessId=b,
            assetId=mine["assetId"],
            agreementId=data["contractId"],
            contractNegotiationId=mine["@id"],
            createdAt=at + 5,
            **{"@id": b},
        )
        return b

    def copy_of(self, table, state):
        """A second supplier item for the same request."""
        first = next(reversed(table["supplier"].values()))
        ident = new()
        table["supplier"][ident] = dict(first, state=state, **{"@id": ident})
        return ident

    def states(self, table):
        return {r: sorted(x["state"] for x in table[r].values()) for r in SIDES}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    lab = Lab(tmp_path, monkeypatch)
    for module, name, real in REAL:
        monkeypatch.setattr(module, name, real)
    clock = Clock()
    monkeypatch.setattr(agreements, "time", clock)
    monkeypatch.setattr(transfers, "time", clock)
    keys = lab.tmp / "keys"
    for role in ("supplier", "buyer", "denied"):
        (keys / role).mkdir(parents=True)
        text = "edc.api.auth.key=abcdefgh1234\n"
        (keys / role / "runtime.properties").write_text(text)
    lab.edc = Connectors(keys)
    lab.site = W.Site(**{**vars(lab.site), "connectors": lab.edc})
    asset = f"studio-{lab.revision}"
    parts = (f"offer-{lab.revision}", asset, new())
    oid = ":".join(base64.b64encode(p.encode()).decode() for p in parts)
    policy = dict(AGREED["offer"]["policy"], **{"@id": oid})
    offer = dict(AGREED["offer"], offerId=oid, assetId=asset, policy=policy)
    monkeypatch.setattr(offers, "offer", lab.far.does("offer", offer))
    return lab


def upset(lab, kind, change):
    """Run one step, and let `change` happen right after its request arrived."""

    def after(method, path):
        if method == "POST" and path == W.PATHS[kind]:
            change()

    lab.edc.after = after
    out = lab.tick()
    lab.edc.after = None
    return out


def table(lab, kind):
    return lab.edc.neg if kind == "negotiate" else lab.edc.tp


def end_buyer(lab, kind):
    next(reversed(table(lab, kind)["buyer"].values()))["state"] = "TERMINATED"


def finish(lab, goal="withdraw", wait=16, tries=60):
    seen = []
    while lab.states().get(goal) != "confirmed":
        seen.append(lab.tick(wait=wait))
        assert len(seen) < tries, seen[-1]
    return [s for s in seen if s]


def results(lab, kind):
    h = operations.history(lab.store, ORG, lab.revision)["operations"]
    return [o["result"] for o in h if o["kind"] == kind]


def again(lab):
    """The same revision in a new connector lifetime."""
    lab.life = NEXT
    lab.edc.reset()
    W.adopt(lab.site)
    order, product, _ = _load("one-json")
    args = order, product, lab.pins, approve(lab.pins), NEXT, lab.clock
    operations.submit(lab.store, lab.blobs, ORG, *args)


# --- the usual course ---------------------------------------------------------


def test_the_real_clients_run_the_whole_chain(lab):
    lab.upto("withdraw")
    lab.withdraw()
    assert lab.tick()["outcome"] == "confirmed"
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}
    assert lab.edc.edr == {}
    assert results(lab, "withdraw")[0]["transfersEnded"] == list(lab.edc.tp["buyer"])


# --- one request, several supplier items ---------------------------------------


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_an_ended_request_is_ended_on_both_sides_first(lab, kind):
    lab.upto(kind)
    out = upset(lab, kind, lambda: end_buyer(lab, kind))
    items = table(lab, kind)["supplier"]
    if kind == "negotiate":  # as seen: agreed by the supplier, unknown to the buyer
        for x in items.values():
            x["state"] = "AGREED"
        out = lab.tick(wait=400)
    assert (out["outcome"], out["reason"]) == ("waiting", "ended")
    assert {x["state"] for x in items.values()} == {"TERMINATED"}
    if kind == "transfer":
        assert lab.edc.edr == {}  # a later attempt must not find this address
    while (out := lab.tick(wait=1)) is None or out["outcome"] == "waiting":
        pass
    assert out["outcome"] == "rejected"


def test_a_late_copy_is_ended_before_the_verdict(lab):
    lab.upto("transfer")
    upset(lab, "transfer", lambda: end_buyer(lab, "transfer"))
    started = lab.clock
    late = lab.edc.copy_of(lab.edc.tp, "STARTED")
    out = lab.tick(wait=W.SETTLE + 1)
    assert out["outcome"] == "waiting"  # it arrived in the meantime
    assert lab.edc.tp["supplier"][late]["state"] == "TERMINATED"
    assert lab.tick(wait=60)["outcome"] == "rejected"
    assert lab.clock - started > W.SETTLE


def test_nothing_is_final_before_late_copies_have_expired(lab):
    lab.upto("transfer")
    upset(lab, "transfer", lambda: end_buyer(lab, "transfer"))
    started = lab.clock
    while lab.states()["transfer"] == "bound":
        lab.tick(wait=1)
    assert W.SETTLE <= lab.clock - started < W.SETTLE + 90


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_a_spare_copy_is_ended_and_the_real_one_is_used(lab, kind):
    lab.upto(kind)
    state = "AGREED" if kind == "negotiate" else "STARTED"
    spare = []
    items = table(lab, kind)
    out = upset(lab, kind, lambda: spare.append(lab.edc.copy_of(items, state)))
    assert out["outcome"] == "waiting"
    assert items["supplier"][spare[0]]["state"] == "TERMINATED"
    assert lab.tick(wait=15)["outcome"] == "confirmed"
    assert len([s for s in lab.edc.sent if s[2] == W.PATHS[kind]]) == 1


def test_asking_again_leaves_one_transfer_open(lab):
    lab.upto("transfer")
    out = upset(lab, "transfer", lambda: end_buyer(lab, "transfer"))
    while out is None or out["outcome"] != "rejected":
        out = lab.tick(wait=60)
    operations.retry(lab.store, ORG, out["id"], {"by": "qa"}, lab.clock)
    finish(lab, "inspect")
    both = ["STARTED", "TERMINATED"]
    assert lab.edc.states(lab.edc.tp) == {r: both for r in SIDES}
    lab.withdraw()
    finish(lab)
    assert "STARTED" not in sum(lab.edc.states(lab.edc.tp).values(), [])


def last(lab, kind, role):
    return next(reversed(table(lab, kind)[role].values()))


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_a_restarted_connector_proves_no_rejection(lab, kind):
    lab.upto(kind)
    upset(lab, kind, lambda: end_buyer(lab, kind))
    while lab.reasons()[-1:] != ["ended"]:
        lab.tick(wait=1)
    lab.clock += W.SETTLE

    def restart(method, path):
        if path == f"{W.PATHS[kind]}/request":
            lab.life = NEXT

    lab.edc.after = restart  # the last look is at the new, empty connector
    assert lab.tick()["outcome"] == "waiting"
    assert lab.states()[kind] == "bound"


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_an_end_the_buyer_never_heard_of_can_be_asked_again(lab, kind):
    lab.upto(kind)
    ended = lambda: last(lab, kind, "supplier").update(state="TERMINATED")  # noqa: E731
    out = upset(lab, kind, ended)
    while out is None or out["outcome"] == "waiting":
        out = lab.tick(wait=60)
    assert out["outcome"] == "rejected"
    if kind == "transfer":
        assert lab.edc.states(lab.edc.tp)["buyer"] == ["TERMINATED"]
    operations.retry(lab.store, ORG, out["id"], {"by": "qa"}, lab.clock)
    finish(lab, "inspect")


def test_other_products_are_left_alone(lab):
    lab.upto("transfer")
    other = {}

    def change():
        ident, item = new(), last(lab, "transfer", "supplier")
        other.update(item, state="STARTED", assetId="studio-x", correlationId=new())
        other["@id"] = ident
        lab.edc.tp["supplier"][ident] = other
        lab.edc.edr["x"] = {"@id": "x", "assetId": "studio-x"}
        end_buyer(lab, "transfer")

    out = upset(lab, "transfer", change)
    while out is None or out["outcome"] == "waiting":
        out = lab.tick(wait=60)
    lab.withdraw()
    finish(lab)
    assert other["state"] == "STARTED" and list(lab.edc.edr) == ["x"]


def test_a_buyer_that_names_no_partner_ends_nothing(lab):
    lab.upto("transfer")
    none = lambda: last(lab, "transfer", "buyer").update(correlationId=None)  # noqa: E731
    assert upset(lab, "transfer", none)["outcome"] == "waiting"
    assert lab.edc.states(lab.edc.tp)["supplier"] == ["STARTED"]


def test_a_completed_copy_does_not_block(lab):
    lab.upto("transfer")

    def change():
        end_buyer(lab, "transfer")
        lab.edc.copy_of(lab.edc.tp, "COMPLETED")

    out = upset(lab, "transfer", change)
    while out is None or out["outcome"] == "waiting":
        out = lab.tick(wait=60)
    assert out["outcome"] == "rejected"


def test_a_transfer_only_the_supplier_completed_can_be_asked_again(lab):
    lab.upto("transfer")

    def change():
        last(lab, "transfer", "supplier")["state"] = "COMPLETED"
        lab.edc.edr.clear()

    out = upset(lab, "transfer", change)
    while out is None or out["outcome"] == "waiting":
        out = lab.tick(wait=60)
    assert out["outcome"] == "rejected"
    assert lab.edc.states(lab.edc.tp) == {
        "supplier": ["COMPLETED"],
        "buyer": ["TERMINATED"],
    }


def test_settling_starts_when_the_end_was_seen(lab):
    """Other failures of this step, or of another one, do not shorten the wait."""
    lab.upto("transfer")
    upset(lab, "transfer", lab.edc.edr.clear)  # waits for another reason
    lab.clock += W.SETTLE
    end_buyer(lab, "transfer")
    seen = lab.clock
    while lab.states()["transfer"] == "bound":
        lab.tick(wait=1)
    assert lab.clock - seen >= W.SETTLE


def test_settling_does_not_count_from_another_step(lab):
    lab.upto("negotiate")
    for kind in ("negotiate", "transfer"):
        out = upset(lab, kind, functools.partial(end_buyer, lab, kind))
        seen = lab.clock
        while out is None or out["outcome"] == "waiting":
            out = lab.tick(wait=1)
        assert (out["kind"], out["outcome"]) == (kind, "rejected")
        assert lab.clock - seen >= W.SETTLE
        operations.retry(lab.store, ORG, out["id"], {"by": "qa"}, lab.clock)
        if kind == "negotiate":
            assert lab.tick()["outcome"] == "confirmed"


def test_an_address_that_stays_is_noticed(lab):
    lab.upto("withdraw")
    lab.withdraw()
    real, kept = lab.edc.do, dict(lab.edc.edr)

    def keep(role, method, path, data):
        out = real(role, method, path, data)
        lab.edc.edr.update(kept)
        return out

    lab.edc.do = keep
    assert lab.tick()["outcome"] == "waiting"
    lab.edc.do = real
    assert lab.tick(wait=15)["outcome"] == "confirmed"


def test_a_refused_end_is_tried_again(lab):
    lab.upto("transfer")
    real = lab.edc.do

    def refuse(role, method, path, data):
        if path.endswith("terminate"):
            return 500, None
        return real(role, method, path, data)

    lab.edc.do = refuse

    def change():
        end_buyer(lab, "transfer")

    out = upset(lab, "transfer", change)
    assert (out["outcome"], out["reason"]) == ("waiting", "ended")
    lab.clock += W.SETTLE
    assert lab.tick()["outcome"] == "waiting"  # the supplier's item still runs
    lab.edc.do = real
    while out is None or out["outcome"] == "waiting":
        out = lab.tick(wait=60)
    assert out["outcome"] == "rejected"


def test_a_busy_store_is_only_a_delay(lab, monkeypatch):
    lab.upto("store")

    def busy(*a, **k):
        raise Unavailable("store unavailable")

    with monkeypatch.context() as m:
        m.setattr(W.repository, "store", busy)
        out = lab.tick()
    assert (out["outcome"], out["reason"]) == ("waiting", "store-busy")
    assert lab.tick(wait=15)["outcome"] == "confirmed"


# --- withdrawal ----------------------------------------------------------------


def test_a_transfer_left_by_an_earlier_connector_is_ended(lab):
    lab.upto("withdraw")
    lab.withdraw()
    lab.life = NEXT  # recorded in one lifetime, still listed in the next
    assert lab.tick()["outcome"] == "confirmed"
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}


def test_withdrawal_ends_what_the_store_does_not_know(lab):
    lab.upto("withdraw")
    lab.edc.copy_of(lab.edc.tp, "STARTED")
    lab.edc.copy_of(lab.edc.neg, "AGREED")
    lab.withdraw()
    finish(lab)
    states = lab.edc.states(lab.edc.tp)
    assert set(states["supplier"]) == {"TERMINATED"}
    assert "AGREED" not in lab.edc.states(lab.edc.neg)["supplier"]


def test_withdrawal_is_not_confirmed_while_a_transfer_runs(lab):
    lab.upto("withdraw")
    lab.withdraw()
    real = lab.edc.do

    def refuse(role, method, path, data):
        return (409, None) if path.endswith("terminate") else real(
            role, method, path, data
        )  # fmt: skip

    lab.edc.do = refuse
    for _ in range(3):
        assert lab.tick(wait=60)["outcome"] == "waiting"
    lab.edc.do = real
    assert lab.tick(wait=60)["outcome"] == "confirmed"


def test_a_transfer_that_cannot_be_confirmed_is_ended_too(lab):
    lab.upto("transfer")
    out = upset(lab, "transfer", lab.edc.edr.clear)
    assert out["outcome"] == "waiting" and lab.states()["transfer"] == "bound"
    lab.withdraw()
    finish(lab)
    assert lab.states()["transfer"] == "rejected"
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}


def test_a_revision_exchanged_in_two_lifetimes_can_be_withdrawn(lab):
    lab.upto("withdraw")
    again(lab)
    lab.upto("withdraw")
    lab.clock += W.SETTLE
    with lab.store.tx() as c:
        args = lab.revision, "withdraw", {"why": "qa"}, NEXT, lab.clock
        operations.enqueue(c, ORG, *args)
    assert lab.tick()["outcome"] == "confirmed"


def test_a_full_disk_does_not_keep_the_offer_open(lab, monkeypatch):
    lab.upto("withdraw")
    lab.withdraw()

    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")

    lab.far.calls.clear()
    with monkeypatch.context() as m:
        m.setattr(delivery, "_publish", full)
        out = lab.tick()
    assert (out["outcome"], out["reason"]) == ("waiting", "local")
    assert {"unoffer", "unregister"} <= set(lab.far.calls)
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}
    assert lab.tick(wait=15)["outcome"] == "confirmed"


def test_unregistering_does_not_need_a_connector(lab):
    lab.upto("withdraw")
    lab.withdraw()

    def gone():
        raise W.LabError("docker inspect failed")

    lab.site = W.Site(**{**vars(lab.site), "epoch": gone})
    lab.far.calls.clear()
    lab.tick()
    assert "unregister" in lab.far.calls


@pytest.mark.parametrize("state", ["TERMINATED", "FINALIZING"])
def test_an_agreement_only_the_buyer_finished_can_be_withdrawn(lab, state):
    lab.upto("negotiate")
    alone = lambda: last(lab, "negotiate", "supplier").update(state=state)  # noqa: E731
    upset(lab, "negotiate", alone)
    lab.withdraw()
    finish(lab)
    assert lab.edc.states(lab.edc.neg)["supplier"] == ["TERMINATED"]


@pytest.mark.parametrize("lost", ["terminated", "restarted"])
def test_a_buyer_that_never_heard_of_the_end_is_told(lab, lost):
    lab.upto("withdraw")
    if lost == "restarted":
        lab.edc.tp["supplier"].clear()
        lab.edc.neg["supplier"].clear()
        lab.life = NEXT
    else:
        last(lab, "transfer", "supplier")["state"] = "TERMINATED"
    lab.withdraw()
    finish(lab)
    assert lab.edc.states(lab.edc.tp)["buyer"] == ["TERMINATED"]
    assert lab.edc.edr == {}


def test_many_exchanges_do_not_keep_a_transfer_open(lab):
    lab.upto("withdraw")
    for role in SIDES:
        for _ in range(200):
            x = dict(last(lab, "negotiate", role), assetId="studio-x")
            x["@id"] = new()
            lab.edc.neg[role][x["@id"]] = x
    lab.withdraw()
    finish(lab)
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}


def test_settling_starts_with_the_answer_not_the_request(lab):
    lab.upto("transfer")
    kept = {}

    def hide():
        kept.update(lab.edc.edr)
        lab.edc.edr.clear()

    upset(lab, "transfer", hide)
    lab.edc.edr.update(kept)
    assert lab.tick(wait=W.SETTLE)["outcome"] == "confirmed"  # long after it was sent
    lab.withdraw(wait=0)
    assert lab.tick()["reason"] == "settling"


def test_an_ended_copy_does_not_end_the_transfer_in_use(lab):
    lab.upto("transfer")
    kept = {}

    def change():
        lab.edc.copy_of(lab.edc.tp, "TERMINATED")
        kept.update(lab.edc.edr)
        lab.edc.edr.clear()  # the address takes a while

    assert upset(lab, "transfer", change)["outcome"] == "waiting"
    for _ in range(5):
        out = lab.tick(wait=301)
        assert out["outcome"] == "waiting" and out["reason"] != "ended"
    assert lab.edc.states(lab.edc.tp)["buyer"] == ["STARTED"]
    lab.edc.edr.update(kept)
    assert lab.tick(wait=301)["outcome"] == "confirmed"


def test_settling_counts_from_the_newest_request(lab):
    lab.upto("transfer")
    lab.clock += 400  # the negotiation is long over, the transfer is not
    assert lab.tick()["outcome"] == "confirmed"
    lab.withdraw(wait=5)
    assert lab.tick()["reason"] == "settling"


def test_settling_is_judged_before_looking(lab, monkeypatch):
    """Otherwise a copy could arrive after the look and before the judgement."""
    lab.upto("withdraw")
    lab.withdraw(wait=W.SETTLE - 5)
    real = W._forget

    def slow(*args):
        real(*args)
        lab.clock += 10

    monkeypatch.setattr(W, "_forget", slow)
    assert lab.tick()["reason"] == "settling"
    assert lab.tick(wait=15)["outcome"] == "confirmed"


def test_settling_covers_the_life_of_a_request_and_two_clocks():
    assert W.SETTLE >= 60 + 5 + operations.SKEW  # identity token, its leeway


def test_withdrawal_waits_for_copies_that_may_still_arrive(lab):
    lab.upto("receive")
    answered = lab.clock
    lab.withdraw(wait=0)
    out = lab.tick()
    assert (out["outcome"], out["reason"]) == ("waiting", "settling")
    assert lab.edc.states(lab.edc.tp) == {r: ["TERMINATED"] for r in SIDES}  # at once
    late = lab.edc.copy_of(lab.edc.tp, "STARTED")
    finish(lab, wait=1, tries=300)
    assert lab.clock - answered >= W.SETTLE
    assert lab.edc.tp["supplier"][late]["state"] == "TERMINATED"


# --- a worker that was replaced ---------------------------------------------------


def slow(real, lab, seconds):
    def call(*a, **k):
        out = real(*a, **k)
        lab.clock += seconds
        return out

    return call


def test_a_replaced_receiver_stores_nothing(lab, monkeypatch):
    lab.upto("receive")
    pull = W.pull_checks
    monkeypatch.setattr(pull, "receive", slow(pull.receive, lab, 181))
    assert lab.tick()["outcome"] == "lease-lost"
    with pytest.raises((OSError, ValueError)):
        lab.blobs.get("buyer", lab.pins["productSha256"])


def test_a_replaced_inspector_writes_no_receipt(lab):
    lab.upto("inspect")
    lab.buyer.inspect = slow(lab.buyer.inspect, lab, 601)
    assert lab.tick()["outcome"] == "lease-lost"
    assert lab.outbox.count() == lab.inbox.count() == 0


def test_a_replaced_inspector_acknowledges_nothing(lab, monkeypatch):
    lab.upto("inspect")
    with monkeypatch.context() as m:
        lost = functools.partial(W.deliver, drop_ack=True)
        m.setattr(W, "deliver", lost)  # it arrived, but its sender was not told
        assert lab.tick()["outcome"] == "waiting"
    assert lab.inbox.count() == 1
    acknowledged = []
    monkeypatch.setattr(W, "deliver", lambda *a, **k: acknowledged.append(a))
    lab.buyer.candidate = slow(lab.buyer.candidate, lab, 601)
    assert lab.tick(wait=60)["outcome"] == "lease-lost" and acknowledged == []


@pytest.mark.parametrize("kind", ["offer", "withdraw"])
def test_a_late_worker_does_not_touch_the_delivery_markers(lab, monkeypatch, kind):
    lab.upto(kind)
    if kind == "withdraw":
        lab.withdraw()
    seen = []
    for name in ("stage", "retire"):
        monkeypatch.setattr(delivery, name, lambda *a: seen.append(a))
    real = claims.claim

    def late(*a):
        k = real(*a)
        lab.clock += 180 - W.MARGIN
        return k

    monkeypatch.setattr(claims, "claim", late)
    assert lab.tick()["outcome"] == "waiting" and seen == []


def test_steps_of_a_lost_connector_do_not_crowd_out_a_withdrawal(lab, monkeypatch):
    lab.upto("withdraw")
    for i in range(50):
        order, product = f"o{i}".encode(), f"p{i}".encode()
        digest = sha(product)
        same = {"profile": "identity/1", "source": digest, "derived": digest}
        mapping = dict(lab.pins["mapping"], sha256=sha(W.canonical(same).encode()))
        pins = dict(
            lab.pins,
            orderSha256=sha(order),
            productSha256=digest,
            size=len(product),
            revision=sha(order + product),
            mapping=mapping,
        )
        approval = approve(pins, shell=f"urn:shell:{i}")
        args = order, product, pins, approval, LIFE, lab.clock
        operations.submit(lab.store, lab.blobs, ORG, *args)
    lab.clock += 1
    lab.withdraw()
    lab.life = NEXT
    lab.edc.reset()
    out = lab.tick(wait=60)
    assert (out["kind"], out["outcome"]) == ("withdraw", "confirmed")


def test_adoption_notices_another_restart(lab, monkeypatch):
    lab.upto("negotiate")
    lives = [NEXT, sha(b"third life")]
    lab.site = W.Site(**{**vars(lab.site), "epoch": lambda: lives.pop(0)})
    with pytest.raises(OfferError, match="restarted again"):
        W.adopt(lab.site)
    assert lab.states()["negotiate"] == "requested"


def test_attempts_of_another_lifetime_are_not_passed_over(lab):
    lab.upto("transfer")
    out = upset(lab, "transfer", lambda: end_buyer(lab, "transfer"))
    while out is None or out["outcome"] != "rejected":
        out = lab.tick(wait=60)
    again(lab)
    while lab.states().get("offer") != "confirmed" or not any(
        o["kind"] == "negotiate" and o["epoch"] == NEXT
        for o in operations.history(lab.store, ORG, lab.revision)["operations"]
    ):
        lab.tick()
    item = operations.due(lab.store, ORG, NEXT, lab.clock)[0]
    k = claims.claim(lab.store, ORG, item["id"], "w", NEXT, lab.clock)
    w = W.Work(lab.site, k)
    assert w.ended("transfer") == set()
    with pytest.raises(OfferError, match="no transfer"):
        w.transfer()
