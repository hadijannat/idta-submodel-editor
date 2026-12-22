# SPDX-License-Identifier: MPL-2.0
"""What each company's own exchange records when the other one works elsewhere."""

import pytest

from app.services.exchange import backup, progress
from app.services.exchange import claims as C
from app.services.exchange import operations as O
from app.services.exchange.material import Blobs
from app.services.exchange.store import Conflict, Store, canonical, sha

from .test_claims import U1, U2, local, neg_for, remote, row
from .test_operations import EPOCH, approve, make, parts

T, WHY = 1000, {"by": "qa", "because": "the supplier has new keys"}
U3 = "11111111-1111-4111-8111-111111111111"
U4 = "22222222-2222-4222-8222-222222222222"


def reject(store, oid):
    C.claim(store, "alpha", oid, "w", EPOCH, T).block(T, "rejected")


def newest(store, rev, kind):
    with store.tx(False) as c:
        return O.newest(c, "alpha", rev, kind, EPOCH)


@pytest.fixture
def sent(tmp_path):
    """An agreement and a transfer are confirmed. The file was not received yet."""
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    tr = remote(store, "alpha", neg, T, "buyerNegotiationId", U1)
    rc = remote(store, "alpha", tr, T, "transferId", U2)
    return store, pins["revision"], neg, tr, rc


# --- asking again before anything was received --------------------------------


def test_a_transfer_is_asked_for_again_under_the_same_agreement(sent):
    store, rev, _, tr, rc = sent
    again = O.retry(store, "alpha", tr, WHY, T)
    assert row(store, "alpha", tr)["state"] == "confirmed"  # it did happen
    assert row(store, "alpha", rc)["state"] == "superseded"
    assert row(store, "alpha", again)["intent"] == row(store, "alpha", tr)["intent"]
    second = remote(store, "alpha", again, T, "transferId", U3)
    got = row(store, "alpha", second)
    assert (got["kind"], got["attempt"], got["intent"]["prior"]) == (
        "receive",
        1,
        again,
    )
    assert row(store, "alpha", local(store, "alpha", second, T))["kind"] == "inspect"
    assert O.retry(store, "alpha", tr, WHY, T) == again  # once


def test_an_agreement_is_asked_for_again_and_the_steps_follow_it(sent):
    store, rev, neg, tr, rc = sent
    again = O.retry(store, "alpha", neg, WHY, T)
    with pytest.raises(Conflict, match="prior stage not confirmed"):
        O.retry(store, "alpha", tr, WHY, T)  # it belongs to the former agreement
    second = remote(store, "alpha", again, T, "buyerNegotiationId", U3)
    got = row(store, "alpha", second)
    assert (got["kind"], got["attempt"]) == ("transfer", 1)
    assert got["intent"]["agreement"] == {"buyerNegotiationId": U3}
    third = remote(store, "alpha", second, T, "transferId", U4)
    assert (third != rc) and row(store, "alpha", third)["attempt"] == 1


def test_a_refused_download_can_be_followed_by_another_transfer(sent):
    store, rev, _, tr, rc = sent
    reject(store, rc)
    again = O.retry(store, "alpha", tr, WHY, T)
    second = remote(store, "alpha", again, T, "transferId", U3)
    assert row(store, "alpha", second)["attempt"] == 1


def test_nothing_is_asked_again_once_the_file_was_received(sent):
    store, rev, neg, tr, rc = sent
    local(store, "alpha", rc, T)
    for oid in (neg, tr):
        with pytest.raises(Conflict, match="already received"):
            O.retry(store, "alpha", oid, WHY, T)


def test_a_download_that_runs_is_not_overtaken(sent):
    store, rev, neg, tr, rc = sent
    held = C.claim(store, "alpha", rc, "w", EPOCH, T)
    for oid in (neg, tr):
        with pytest.raises(Conflict, match="still leased"):
            O.retry(store, "alpha", oid, WHY, T)
    assert row(store, "alpha", rc)["state"] == "requested"
    held.finish({"ok": True}, T)


@pytest.mark.parametrize("state", ["prepared", "bound", "conflict"])
def test_a_transfer_that_may_exist_comes_first(tmp_path, state):
    store, _, oid, _ = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    tr = remote(store, "alpha", neg, T, "buyerNegotiationId", U1)
    k = C.claim(store, "alpha", tr, "w", EPOCH, T)
    k.prepare(row(store, "alpha", tr)["intent"], T)
    if state == "bound":
        k.bind(U2, T)
    if state == "conflict":
        k.block(T, "conflict")
    else:
        k.release(T)
    with pytest.raises(Conflict, match="unreconciled"):
        O.retry(store, "alpha", neg, WHY, T)
    assert row(store, "alpha", tr)["state"] == state


def test_an_ended_transfer_gives_way_to_a_new_agreement(tmp_path):
    """The supplier lost its contracts, so it refuses transfers under the old one."""
    store, _, oid, _ = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    tr = remote(store, "alpha", neg, T, "buyerNegotiationId", U1)
    k = C.claim(store, "alpha", tr, "w", EPOCH, T)
    k.prepare(row(store, "alpha", tr)["intent"], T)
    k.bind(U2, T)
    k.block(T, "rejected")
    second = remote(
        store,
        "alpha",
        O.retry(store, "alpha", neg, WHY, T),
        T,
        "buyerNegotiationId",
        U3,
    )
    assert row(store, "alpha", second)["attempt"] == 1


def test_no_repetition_of_other_confirmed_steps(sent):
    store, rev, *_ = sent
    for kind in ("store", "discover", "offer"):
        with pytest.raises(Conflict, match="not an ended request"):
            O.retry(store, "alpha", newest(store, rev, kind)["id"], WHY, T)


def test_no_repetition_after_a_withdrawal(sent):
    store, rev, neg, tr, _ = sent
    with store.tx() as c:
        O.enqueue(c, "alpha", rev, "withdraw", {"why": "x"}, EPOCH, T)
    for oid in (neg, tr):
        with pytest.raises(Conflict, match="withdrawn"):
            O.retry(store, "alpha", oid, WHY, T)


# --- what a person sees --------------------------------------------------------


def stages(store, rev):
    return {s["stage"]: s for s in progress.progress(store, "alpha", rev)["stages"]}


def test_a_refused_download_offers_both_requests(sent):
    store, rev, neg, tr, rc = sent
    assert not any("retry" in s for s in stages(store, rev).values())
    reject(store, rc)
    seen = stages(store, rev)
    assert {n: s["retry"] for n, s in seen.items() if "retry" in s} == {
        "negotiated": neg,
        "transferred": tr,
    }
    O.retry(store, "alpha", tr, WHY, T)
    seen = stages(store, rev)
    assert not any("retry" in s for s in seen.values())
    assert seen["transferred"]["state"] == "waiting"


def test_an_ended_transfer_offers_the_agreement_as_well(tmp_path):
    store, _, oid, pins = make(tmp_path)
    neg = neg_for(store, "alpha", oid)
    tr = remote(store, "alpha", neg, T, "buyerNegotiationId", U1)
    reject(store, tr)
    seen = stages(store, pins["revision"])
    assert (seen["negotiated"]["retry"], seen["transferred"]["retry"]) == (neg, tr)


def test_nothing_is_offered_after_a_withdrawal_or_a_loss(sent):
    store, rev, neg, tr, rc = sent
    reject(store, rc)
    with store.tx() as c:
        O.enqueue(c, "alpha", rev, "withdraw", {"why": "x"}, EPOCH, T)
    assert not any("retry" in s for s in stages(store, rev).values())


def test_a_loss_after_a_refusal_is_a_loss(sent):
    store, rev, neg, tr, rc = sent
    O.retry(store, "alpha", tr, WHY, T)  # so the download gives way
    reject(store, newest(store, rev, "transfer")["id"])
    assert "retry" in stages(store, rev)["negotiated"]
    O.open_epoch(store, "alpha", sha(b"next"), {"observed": "loss"}, T)
    seen = stages(store, rev)
    assert not any("retry" in s for s in seen.values())
    assert seen["negotiated"]["state"] == "lost"


def test_a_download_that_gave_way_is_lost_with_its_connector(sent):
    store, rev, neg, tr, rc = sent
    O.retry(store, "alpha", neg, WHY, T)
    O.open_epoch(store, "alpha", sha(b"next"), {"observed": "loss"}, T)
    assert stages(store, rev)["transferred"]["state"] == "lost"


def test_a_repeated_agreement_shows_the_transfer_as_waiting(sent):
    store, rev, neg, *_ = sent
    O.retry(store, "alpha", neg, WHY, T)
    seen = stages(store, rev)
    assert seen["negotiated"]["state"] == "waiting"
    assert seen["transferred"]["state"] == "waiting"


# --- a side that only observes -------------------------------------------------


def observe(store, oid, key, ident):
    k = C.claim(store, "alpha", oid, "w", EPOCH, T)
    k.prepare(row(store, "alpha", oid)["intent"], T)
    k.bind(ident, T)
    return k.finish({key: ident}, T, follow=False)


def test_a_step_the_partner_may_never_take_is_not_queued(tmp_path):
    store, _, oid, pins = make(tmp_path)
    rev = pins["revision"]
    offer = local(store, "alpha", local(store, "alpha", oid, T), T)
    with pytest.raises(Conflict, match="prior stage not confirmed"):
        O.follow(store, "alpha", rev, "negotiate", EPOCH, T)
    with pytest.raises(Conflict, match="unknown operation"):
        O.follow(store, "alpha", rev, "transfer", EPOCH, T)
    k = C.claim(store, "alpha", offer, "w", EPOCH, T)
    assert k.finish({"o": 1}, T, follow=False) is None
    assert O.due(store, "alpha", EPOCH, T) == []
    neg = O.follow(store, "alpha", rev, "negotiate", EPOCH, T)
    assert O.follow(store, "alpha", rev, "negotiate", EPOCH, T) == neg  # once
    assert observe(store, neg, "buyerNegotiationId", U1) is None
    tr = O.follow(store, "alpha", rev, "transfer", EPOCH, T)
    assert observe(store, tr, "transferId", U2) is None
    # The buyer began again under another agreement before it received anything.
    neg2 = O.retry(store, "alpha", neg, {"because": "observed"}, T)
    observe(store, neg2, "buyerNegotiationId", U3)
    tr2 = O.follow(store, "alpha", rev, "transfer", EPOCH, T)
    assert row(store, "alpha", tr2)["attempt"] == 1
    observe(store, tr2, "transferId", U4)
    rc = O.follow(store, "alpha", rev, "receive", EPOCH, T)
    assert row(store, "alpha", rc)["intent"]["prior"] == tr2


def test_nothing_follows_a_transfer_of_a_former_agreement(tmp_path):
    store, _, oid, pins = make(tmp_path)
    rev = pins["revision"]
    neg = neg_for(store, "alpha", oid)
    observe(store, neg, "buyerNegotiationId", U1)
    tr = O.follow(store, "alpha", rev, "transfer", EPOCH, T)
    observe(store, tr, "transferId", U2)
    neg2 = O.retry(store, "alpha", neg, {"because": "observed"}, T)
    for _ in range(2):  # while it is asked for, and once it is there
        with pytest.raises(Conflict, match="former agreement"):
            O.follow(store, "alpha", rev, "receive", EPOCH, T)
        if row(store, "alpha", neg2)["state"] == "requested":
            observe(store, neg2, "buyerNegotiationId", U3)


def test_nothing_follows_a_withdrawal_or_an_unknown_step(tmp_path):
    store, _, oid, pins = make(tmp_path)
    rev = pins["revision"]
    neg_for(store, "alpha", oid)
    for kind in ("store", "withdraw", "other"):
        with pytest.raises(Conflict):
            O.follow(store, "alpha", rev, kind, EPOCH, T)
    with store.tx() as c:
        O.enqueue(c, "alpha", rev, "withdraw", {"why": "x"}, EPOCH, T)
    with pytest.raises(Conflict, match="withdrawn"):
        O.follow(store, "alpha", rev, "negotiate", EPOCH, T)


def test_a_finished_exchange_is_not_followed_by_a_withdrawal(sent):
    store, rev, _, _, rc = sent
    local(store, "alpha", local(store, "alpha", rc, T), T)
    with pytest.raises(Conflict, match="invalid kind"):
        O.follow(store, "alpha", rev, "withdraw", EPOCH, T)


@pytest.mark.parametrize("because", ["repeated", "x"])
def test_a_forged_repetition_is_not_read(sent, because):
    """Written past `retry` and `enqueue`, with a reason that they never give."""
    store, rev, _, tr, _ = sent
    O.retry(store, "alpha", tr, WHY, T)
    with store.tx() as c:
        text = canonical({"prior": "other"})
        why = {"because": because}
        new = O._insert(c, "alpha", rev, "receive", text, EPOCH, 1, why, T)
        if because == "repeated":  # so the refusal below has only one cause
            assert O.current(c, "alpha", new)
            return
        with pytest.raises(Conflict, match="without an ended request"):
            O.current(c, "alpha", new)


# --- the buyer's decision, before it has the file ------------------------------


def want(tmp_path, case="one-json", store=None, replaces=None, shell="urn:s", **more):
    root = tmp_path.resolve()
    store, blobs = store or Store(root), Blobs(root)
    order, product, pins = parts(case)
    decision = approve(pins, replaces, shell=shell, **more)
    seen = pins["revision"], pins["productSha256"]
    oid = O.obtain(store, blobs, "alpha", order, *seen, decision, EPOCH, T)
    return store, blobs, oid, pins, product


def test_a_buyer_decides_to_obtain_what_it_has_not_got(tmp_path):
    store, blobs, oid, pins, _ = want(tmp_path)
    short = {k: pins[k] for k in ("orderSha256", "productSha256", "revision")}
    assert O.revision(store, "alpha", pins["revision"]) == short
    assert blobs.get("alpha", pins["orderSha256"]) == parts()[0]
    with pytest.raises(Conflict):
        blobs.get("alpha", pins["productSha256"])
    assert row(store, "alpha", oid)["kind"] == "store"
    assert want(tmp_path, store=store)[2] == oid  # the same decision again


def test_the_buyer_names_what_it_replaces_as_a_supplier_does(tmp_path):
    store, _, _, pins, _ = want(tmp_path)
    with pytest.raises(Conflict, match="name the revision it replaces"):
        want(tmp_path, "five-json", store)
    want(tmp_path, "five-json", store, replaces=pins["revision"])


@pytest.mark.parametrize("wrong", ["revision", "product", "order", "approval"])
def test_a_buyers_decision_must_be_whole(tmp_path, wrong):
    root = tmp_path.resolve()
    store, blobs = Store(root), Blobs(root)
    order, _, pins = parts()
    rev, prod, decision = pins["revision"], pins["productSha256"], approve(pins)
    if wrong == "revision":
        rev = "x"
    if wrong == "product":
        prod = "x"
    if wrong == "order":
        order = "text"
    if wrong == "approval":
        decision = approve(pins | {"revision": sha(b"other")})
    with pytest.raises(Conflict):
        O.obtain(store, blobs, "alpha", order, rev, prod, decision, EPOCH, T)
    assert O.due(store, "alpha", EPOCH, T) == []


def test_one_revision_has_one_product(tmp_path):
    store, blobs, _, pins, _ = want(tmp_path)
    order = parts()[0]
    with pytest.raises(Conflict, match="revision differs"):
        args = order, pins["revision"], sha(b"other"), approve(pins, shell="urn:s")
        O.obtain(store, blobs, "alpha", *args, EPOCH, T)


# --- backups of it -------------------------------------------------------------


def to_receive(store, oid):
    neg = neg_for(store, "alpha", oid)
    tr = remote(store, "alpha", neg, T, "buyerNegotiationId", U1)
    return remote(store, "alpha", tr, T, "transferId", U2)


def test_a_backup_may_lack_the_file_until_it_was_received(tmp_path):
    root = tmp_path.resolve() / "live"
    root.mkdir(mode=0o700)
    store, blobs, oid, pins, product = want(root)
    assert backup.save(root, tmp_path / "before")["files"] == 1
    new = tmp_path.resolve() / "new"
    new.mkdir(mode=0o700)
    backup.restore(tmp_path / "before", new)
    assert O.revision(Store(new), "alpha", pins["revision"]) == O.revision(
        store, "alpha", pins["revision"]
    )
    rc = to_receive(store, oid)
    local(store, "alpha", rc, T)
    with pytest.raises(backup.BackupError, match="record without its files"):
        backup.save(root, tmp_path / "without")
    blobs.put("alpha", product)
    assert backup.save(root, tmp_path / "after")["files"] == 2


def test_a_supplier_without_its_file_is_still_refused(tmp_path):
    root = tmp_path.resolve() / "live"
    root.mkdir(mode=0o700)
    _, _, _, pins = make(root)
    (root / "material/alpha" / pins["productSha256"]).unlink()
    with pytest.raises(backup.BackupError, match="record without its files"):
        backup.save(root, tmp_path / "b")
