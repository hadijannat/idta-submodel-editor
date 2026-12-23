# SPDX-License-Identifier: MPL-2.0
"""One product, several approved revisions: which one may take the shared places."""

import threading

import pytest

from app.services.exchange import claims as C
from app.services.exchange import operations as O
from app.services.exchange.material import Blobs
from app.services.exchange.store import Conflict, Store, canonical, sha
from .test_claims import U1, U2, local, remote, row
from .test_operations import EPOCH, approve, parts

T, NEXT = 1000, sha(b"next life")


def variant(n):
    """Another revision for the same order: other bytes, so another identity."""
    order, product, pins = parts()
    product += b"" if n == 0 else bytes([n])
    digest = sha(product)
    same = {"profile": "identity/1", "source": digest, "derived": digest}
    mapping = dict(pins["mapping"], sha256=sha(canonical(same).encode()))
    pins = dict(
        pins,
        productSha256=digest,
        size=len(product),
        revision=sha(order + product),
        mapping=mapping,
    )
    return order, product, pins


A, B, X = (variant(n)[2]["revision"] for n in range(3))


class Shop:
    def __init__(self, root):
        self.store, self.blobs = Store(root.resolve()), Blobs(root.resolve())
        self.epoch, self.at = EPOCH, T

    def submit(self, n, replaces=None, approval=None, **more):
        order, product, pins = variant(n)
        self.at += 1
        approval = approval or approve(pins, replaces, at=self.at, **more)
        args = order, product, pins, approval, self.epoch, self.at
        return O.submit(self.store, self.blobs, "alpha", *args)

    def done(self, oid):
        """Confirm a local step and return the one it schedules."""
        return local(self.store, "alpha", oid, self.at)

    def live(self, n):
        """Take a revision to its published offer; returns the negotiation."""
        return self.done(self.done(self.done(n)))

    def ops(self, rev):
        found = O.history(self.store, "alpha", rev)["operations"]
        return [(o["kind"], o["attempt"], o["state"]) for o in found]

    def withdraw(self, rev):
        self.at += 1
        with self.store.tx() as c:
            args = rev, "withdraw", {"why": "stop"}, self.epoch, self.at
            return O.enqueue(c, "alpha", *args)


@pytest.fixture
def shop(tmp_path):
    return Shop(tmp_path)


def test_a_new_revision_takes_over_and_the_old_contract_goes_on(shop):
    neg = shop.live(shop.submit(0))
    before = O.history(shop.store, "alpha", A)
    new = shop.submit(1, replaces=A)
    assert O.history(shop.store, "alpha", A) == before
    tr = remote(shop.store, "alpha", neg, shop.at, "buyerNegotiationId", U1)
    assert row(shop.store, "alpha", tr)["state"] == "requested"
    shop.live(new)
    assert [p["revision"] for p in O.relatives(shop.store, "alpha", B)] == [A]
    assert [p["revision"] for p in O.relatives(shop.store, "alpha", A)] == [B]


@pytest.mark.parametrize(
    "change",
    [
        {"by": ""},
        {"by": 7},
        {"at": "today"},
        {"at": 10**11},
        {"revision": sha(b"other")},
        {"replaces": "x"},
        {"replaces": B},
        {"shell": " "},
        {"shell": None},
        {"note": 1.5},
    ],
)
def test_an_approval_has_to_name_what_was_approved(shop, change):
    shop.submit(0)
    approval = approve(variant(1)[2], A, at=T) | change
    with pytest.raises(Conflict):
        shop.submit(1, approval=approval)
    for key in ("by", "at", "revision", "replaces", "shell"):
        part = approve(variant(1)[2], A, at=T)
        del part[key]
        with pytest.raises(Conflict, match="invalid approval"):
            shop.submit(1, approval=part)
    assert O.relatives(shop.store, "alpha", A) == []


def test_two_changes_to_the_same_revision_cannot_both_win(shop):
    shop.live(shop.submit(0))
    shop.live(shop.submit(1, replaces=A))
    with pytest.raises(Conflict, match="out of date"):
        shop.submit(2, replaces=A)  # reviewed before B was published
    with pytest.raises(Conflict, match="unknown revision"):
        shop.submit(2, replaces=sha(b"never seen"))
    shop.submit(2, replaces=B)
    assert {p["revision"] for p in O.relatives(shop.store, "alpha", X)} == {A, B}


def test_racing_changes_leave_one_winner(shop):
    shop.live(shop.submit(0))
    out, gate = [], threading.Barrier(2)

    def go(n):
        order, product, pins = variant(n)
        args = order, product, pins, approve(pins, A, at=T), EPOCH, T + 9
        gate.wait()
        try:
            out.append(O.submit(shop.store, shop.blobs, "alpha", *args))
        except Conflict as exc:
            out.append(str(exc))

    pair = [threading.Thread(target=go, args=(n,)) for n in (1, 2)]
    [t.start() for t in pair]
    [t.join() for t in pair]
    assert sum(x == "approval is out of date" for x in out) == 1


def test_an_earlier_revision_returns_only_by_a_new_decision(shop):
    first = approve(variant(0)[2], at=T)
    neg = shop.live(shop.submit(0, approval=first))
    second = approve(variant(1)[2], A, at=T)
    shop.live(shop.submit(1, approval=second))
    with pytest.raises(Conflict, match="out of date"):
        shop.submit(0, approval=first)  # an old approval is not a rollback
    back = shop.submit(0, replaces=B, reason="B has a wrong rating")
    assert shop.ops(A)[-1] == ("store", 1, "requested")
    found = shop.done(back)
    assert row(shop.store, "alpha", found)["attempt"] == 1
    assert shop.done(found) is None  # its offer was made before and still stands
    assert row(shop.store, "alpha", neg)["state"] == "requested"
    with pytest.raises(Conflict, match="used before"):
        shop.submit(1, approval=second)  # B's approval names A, which is back


def test_a_replaced_revision_stops_writing(shop):
    a = shop.submit(0)
    k = C.claim(shop.store, "alpha", a, "w", EPOCH, shop.at, 10)
    with pytest.raises(Conflict, match="still leased"):
        shop.submit(1, replaces=A)
    assert shop.ops(A) == [("store", 0, "requested")]
    k.release(shop.at, 0)
    shop.submit(1, replaces=A)
    assert shop.ops(A) == [("store", 0, "superseded")]
    with pytest.raises(Conflict):
        C.claim(shop.store, "alpha", a, "w", EPOCH, shop.at)


def test_a_withdrawn_revision_does_not_come_back(shop):
    shop.live(shop.submit(0))
    shop.live(shop.submit(1, replaces=A))
    shop.withdraw(A)
    with pytest.raises(Conflict, match="withdrawn"):
        shop.submit(0, replaces=B)
    assert shop.ops(B)[0] == ("store", 0, "confirmed")  # the refusal changed nothing
    order, product, pins = variant(0)
    assert shop.blobs.get("alpha", pins["productSha256"]) == product


def test_withdrawing_one_revision_waits_while_another_registers(shop):
    shop.live(shop.submit(0))
    found = shop.done(shop.submit(1, replaces=A))
    gone = shop.withdraw(A)
    k = C.claim(shop.store, "alpha", found, "w", EPOCH, shop.at, 100)
    with pytest.raises(Conflict, match="in use"):
        C.claim(shop.store, "alpha", gone, "v", EPOCH, shop.at)
    k.release(shop.at, 0)
    k = C.claim(shop.store, "alpha", gone, "v", EPOCH, shop.at, 100)
    with pytest.raises(Conflict, match="in use"):
        C.claim(shop.store, "alpha", found, "w", EPOCH, shop.at)
    # A worker that died does not keep the place.
    late = shop.at + 100 + O.SKEW
    assert C.claim(shop.store, "alpha", found, "w", EPOCH, late)


def test_after_a_restart_only_the_present_revision_goes_on_by_itself(shop):
    first = approve(variant(0)[2], at=T)
    second = approve(variant(1)[2], A, at=T)
    shop.live(shop.submit(0, approval=first))
    shop.live(shop.submit(1, approval=second))
    O.open_epoch(shop.store, "alpha", NEXT, {"observed": "restart"}, shop.at)
    shop.epoch = NEXT
    with pytest.raises(Conflict, match="out of date"):
        shop.submit(0, approval=first)
    oid = shop.submit(1, approval=second)
    assert row(shop.store, "alpha", oid)["epoch"] == NEXT


def test_the_present_revision_can_be_published_again(shop):
    """For a repository that lost it. This needs a new approval, too."""
    shop.live(shop.submit(0))
    with pytest.raises(Conflict):
        shop.submit(1, replaces=B)
    again = shop.submit(0, reason="repository was restored from an old backup")
    assert row(shop.store, "alpha", again)["attempt"] == 1
    with pytest.raises(Conflict, match="differs"):
        shop.submit(0, reason="and once more")  # one at a time


def test_products_do_not_affect_each_other(shop):
    shop.live(shop.submit(0))
    other = shop.submit(1, shell="urn:shell:2")
    k = C.claim(shop.store, "alpha", other, "w", EPOCH, shop.at)
    k.finish({"ok": True}, shop.at)
    assert O.relatives(shop.store, "alpha", A) == []


def test_a_product_is_not_approved_as_new_twice(shop):
    first = shop.submit(0)
    with pytest.raises(Conflict, match="product is known"):
        shop.submit(1)
    shop.live(first)
    with pytest.raises(Conflict, match="product is known"):
        shop.submit(1)
    with pytest.raises(Conflict, match="another product"):
        shop.submit(1, replaces=A, shell="urn:shell:2")
    shop.live(shop.submit(1, replaces=A))


def test_a_withdrawn_revision_is_not_stored_any_more(shop):
    shop.live(shop.submit(0))
    shop.live(shop.submit(1, replaces=A))
    back = shop.submit(0, replaces=B)
    shop.withdraw(A)
    assert row(shop.store, "alpha", back)["state"] == "superseded"
    with pytest.raises(Conflict):
        C.claim(shop.store, "alpha", back, "w", EPOCH, shop.at)


def test_the_store_knows_what_the_repository_should_hold(shop):
    def standing():
        found = [O.standing(shop.store, "alpha", r) for r in (A, B)]
        assert found[0] == found[1]
        return found[0]

    def begin(oid):
        k = C.claim(shop.store, "alpha", oid, "w", EPOCH, shop.at)
        k.start(shop.at)
        return k

    with pytest.raises(Conflict, match="cannot start"):
        C.claim(
            shop.store, "alpha", shop.done(shop.submit(0)), "w", EPOCH, shop.at, 10
        ).start(shop.at)
    shop.at += 20
    second = shop.submit(1, replaces=A)
    assert standing() == (A, [])
    k = begin(second)
    assert standing() == (A, [B])
    k.release(shop.at)
    assert standing() == (A, [B])  # given up halfway
    begin(second).block(shop.at, "conflict")
    assert standing() == (A, [])  # given back
    third = shop.submit(0, replaces=B)
    begin(third).finish({"ok": True}, shop.at)
    assert standing() == (A, [])


def test_an_attempt_that_wrote_nothing_puts_nothing_back(shop):
    shop.done(shop.submit(0))
    second = shop.submit(1, replaces=A)
    k = C.claim(shop.store, "alpha", second, "w", EPOCH, shop.at)
    k.start(shop.at)
    k.release(shop.at)
    # The next attempt is refused before it touches the repository.
    k = C.claim(shop.store, "alpha", second, "w", EPOCH, shop.at)
    k.block(shop.at, "conflict")
    assert O.standing(shop.store, "alpha", A) == (A, [B])


def forge(shop, kind, change=None, why=None, state=None):
    """Write a second attempt that no function would, with a matching event."""
    found = O.history(shop.store, "alpha", A)["operations"]
    d = next(o for o in found if o["kind"] == kind)
    text = canonical(change or d["intent"])
    with shop.store.tx() as c:
        args = "alpha", A, kind, text, d["epoch"], 1, why or {"because": "restored"}
        return O._insert(c, *args, shop.at)


@pytest.mark.parametrize(
    "kind, change, why",
    [
        ("offer", None, None),
        ("offer", {"prior": "other"}, None),
        ("store", None, None),
        ("discover", {"prior": "other"}, {"because": "forged"}),
        ("negotiate", None, None),  # its file was already received
        ("transfer", None, None),
        ("transfer", {"operation": "transfer", "agreement": {"other": 1}}, None),
        ("receive", {"prior": "other"}, {"because": "repeated"}),
    ],
)
def test_a_second_attempt_needs_a_reason_to_exist(shop, kind, change, why):
    neg = shop.live(shop.submit(0))
    if kind in ("negotiate", "transfer", "receive"):
        tr = remote(shop.store, "alpha", neg, shop.at, "buyerNegotiationId", U1)
        rc = remote(shop.store, "alpha", tr, shop.at, "transferId", U2)
        local(shop.store, "alpha", rc, shop.at)
    oid = forge(shop, kind, change, why)
    with pytest.raises(Conflict, match="without an ended request"):
        row(shop.store, "alpha", oid)


def test_a_finished_step_is_not_asked_again_with_other_words(shop):
    offered = shop.done(shop.done(shop.submit(0)))
    shop.done(offered)
    with shop.store.tx() as c, pytest.raises(Conflict, match="operation differs"):
        O.enqueue(c, "alpha", A, "offer", {"prior": "other"}, EPOCH, shop.at)


def test_only_a_store_step_can_be_started(shop):
    twin = shop.done(shop.submit(0))
    k = C.claim(shop.store, "alpha", twin, "w", EPOCH, shop.at)
    with shop.store.tx() as c:
        O.record(c, "alpha", twin, shop.at, "started", {"fence": k.fence})
    with pytest.raises(Conflict, match="evidence mismatch"):
        row(shop.store, "alpha", twin)


def test_a_second_attempt_never_runs_beside_the_first(shop):
    shop.submit(0)
    with pytest.raises(Conflict, match="without an ended request"):
        row(shop.store, "alpha", forge(shop, "store", {"approval": {"by": "x"}}))


def test_only_steps_a_withdrawal_stops_can_be_superseded(shop):
    shop.live(shop.submit(0))
    oid = shop.withdraw(A)
    with shop.store.tx() as c:
        assert O._close(c, "alpha", oid, shop.at, "superseded", "superseded", {})
    with pytest.raises(Conflict, match="evidence mismatch"):
        row(shop.store, "alpha", oid)


def test_the_later_of_two_decisions_in_one_second_counts(shop):
    order = [shop.submit(0)]
    for n, old in ((1, A), (2, B)):
        shop.at -= 1  # submit adds it again
        order.append(shop.submit(n, replaces=old))
    states = [row(shop.store, "alpha", o)["state"] for o in order]
    assert states == ["superseded", "superseded", "requested"]
    with pytest.raises(Conflict, match="out of date"):
        shop.submit(0, replaces=B)


def test_a_new_decision_ends_an_open_registration(shop):
    twin = shop.done(shop.submit(0))
    shop.submit(1, replaces=A)
    assert row(shop.store, "alpha", twin)["state"] == "superseded"


def legacy(shop):
    """A product from before revisions. Approvals had a free form then."""
    order, product, pins = variant(0)
    shop.blobs.put("alpha", order), shop.blobs.put("alpha", product)
    with shop.store.tx() as c:
        c.execute(
            "INSERT INTO revisions (org, revision, product, request, parent, pins,"
            " created) VALUES (?,?,?,?,NULL,?,?)",
            ("alpha", A, *(pins[k] for k in ("productSha256", "orderSha256")))
            + (canonical(pins), T),
        )
        return O.enqueue(c, "alpha", A, "store", {"approval": {"by": "lab"}}, EPOCH, T)


def test_a_store_from_before_revisions_can_go_on(shop):
    oid = legacy(shop)
    shop.live(oid)
    O.open_epoch(shop.store, "alpha", NEXT, {"observed": "restart"}, shop.at)
    shop.epoch = NEXT
    # Nobody knows its shell yet, so nothing can be called new.
    with pytest.raises(Conflict, match="approve older products"):
        shop.submit(2, shell="urn:other")
    k = C.claim(shop.store, "alpha", shop.submit(0), "w", NEXT, shop.at)
    k.finish({"ok": True}, shop.at)
    shop.submit(2, shell="urn:other")
    assert O.standing(shop.store, "alpha", A) == (A, [])
    shop.submit(1, replaces=A)


def test_what_other_products_may_hold(shop):
    def others(rev):
        return [p["revision"] for p in O.neighbours(shop.store, "alpha", rev)]

    first = shop.submit(0)
    assert others(X) == []
    C.claim(shop.store, "alpha", first, "w", EPOCH, shop.at, 10).start(shop.at)
    shop.submit(2, shell="urn:other")
    assert others(X) == [A] and others(A) == []  # begun is enough
    shop.at += 20
    shop.done(first)
    k = C.claim(
        shop.store, "alpha", shop.submit(1, replaces=A), "w", EPOCH, shop.at, 10
    )
    k.start(shop.at)
    assert others(X) == sorted([A, B])  # either may be there
    k.finish({"ok": True}, shop.at)
    assert others(X) == [B]


def test_one_package_is_written_at_a_time(shop):
    one, two = shop.submit(0), shop.submit(2, shell="urn:other")
    k = C.claim(shop.store, "alpha", one, "w", EPOCH, shop.at, 100)
    k2 = C.claim(shop.store, "alpha", two, "v", EPOCH, shop.at, 500)
    k.start(shop.at)
    k.start(shop.at)  # its own write is no obstacle
    with pytest.raises(Conflict, match="another package"):
        k2.start(shop.at)
    shop.at += 100  # that worker is gone
    k2.start(shop.at)
    k2.release(shop.at)
    # Its next claim has not started anything yet.
    C.claim(shop.store, "alpha", two, "v", EPOCH, shop.at, 500)
    C.claim(shop.store, "alpha", one, "w", EPOCH, shop.at, 100).start(shop.at)


def test_a_claimed_store_step_does_not_start_after_a_withdrawal(shop):
    shop.live(shop.submit(0))
    shop.live(shop.submit(1, replaces=A))
    k = C.claim(shop.store, "alpha", shop.submit(0, replaces=B), "w", EPOCH, shop.at)
    shop.withdraw(A)
    with pytest.raises(Conflict, match="withdrawal requested"):
        k.start(shop.at)
    assert O.standing(shop.store, "alpha", A) == (B, [])


def test_forged_events_do_not_say_what_the_repository_holds(shop):
    shop.done(shop.submit(0))
    shop.submit(2, shell="urn:other")
    with shop.store.tx() as c:
        c.execute("DROP TRIGGER IF EXISTS events_no_update")
        c.execute("UPDATE events SET event='started' WHERE event='confirmed'")
    with pytest.raises(Conflict):
        O.standing(shop.store, "alpha", A)
    with pytest.raises(Conflict):
        O.neighbours(shop.store, "alpha", X)


def test_a_wrong_shell_can_be_corrected_until_it_was_stored(shop):
    k = C.claim(
        shop.store, "alpha", shop.submit(0, shell="urn:typo"), "w", EPOCH, shop.at
    )
    with pytest.raises(Conflict, match="another product"):
        shop.submit(0)  # the worker has not refused it yet
    k.block(shop.at, "conflict")
    shop.submit(2, shell="urn:taken")
    with pytest.raises(Conflict, match="product is known"):
        shop.submit(0, shell="urn:taken")
    shop.done(shop.submit(0))
    with pytest.raises(Conflict, match="another product"):
        shop.submit(0, shell="urn:third")
    k = C.claim(shop.store, "alpha", shop.submit(1, replaces=A), "w", EPOCH, shop.at)
    k.block(shop.at, "conflict")
    with pytest.raises(Conflict, match="another product"):
        shop.submit(1, replaces=A, shell="urn:third")


def test_a_slip_does_not_take_the_shell_of_another_product(shop):
    k = C.claim(shop.store, "alpha", shop.submit(0, shell="urn:b"), "w", EPOCH, shop.at)
    with pytest.raises(Conflict, match="product is known"):
        shop.submit(1, shell="urn:b")  # the worker has not looked yet
    k.block(shop.at, "conflict")
    shop.done(shop.submit(0, shell="urn:a"))
    shop.done(shop.submit(1, shell="urn:b"))
    # Neither product can take the shell of the other one now.
    for n, old, shell in ((0, None, "urn:b"), (1, None, "urn:a"), (2, A, "urn:b")):
        with pytest.raises(Conflict, match="another product"):
            shop.submit(n, old, shell=shell)


def test_two_slips_cannot_end_in_one_shell(shop):
    for n in (0, 1):
        oid = shop.submit(n, shell=f"urn:slip:{n}")
        k = C.claim(shop.store, "alpha", oid, "w", EPOCH, shop.at)
        k.block(shop.at, "conflict")
    shop.submit(0, shell="urn:a")
    with pytest.raises(Conflict, match="product is known"):
        shop.submit(1, shell="urn:a")


def test_a_package_that_was_written_keeps_its_shell(shop):
    k = C.claim(shop.store, "alpha", shop.submit(0), "w", EPOCH, shop.at)
    k.start(shop.at)
    k.block(shop.at, "conflict")  # it had this shell, but could not be held
    with pytest.raises(Conflict, match="product is known"):
        shop.submit(1)


def test_an_older_product_that_failed_is_still_unnamed(shop):
    k = C.claim(shop.store, "alpha", legacy(shop), "w", EPOCH, shop.at)
    k.block(shop.at, "conflict")
    with pytest.raises(Conflict, match="older products"):
        shop.submit(1, shell="urn:other")


def test_a_slip_in_two_revisions_can_be_corrected(shop):
    shop.submit(0, shell="urn:b")
    oid = shop.submit(1, A, shell="urn:b")  # closes the first one before it is tried
    assert shop.ops(A) == [("store", 0, "superseded")]
    C.claim(shop.store, "alpha", oid, "w", EPOCH, shop.at).block(shop.at, "conflict")
    shop.done(shop.submit(2, shell="urn:b"))  # the product it really belongs to
    shop.done(shop.submit(1, A, shell="urn:a"))


def restart(shop):
    shop.epoch, shop.at = NEXT, shop.at + 1
    O.open_epoch(shop.store, "alpha", NEXT, {"seen": "restart"}, shop.at)


def test_a_slip_can_be_corrected_after_a_restart(shop):
    shop.submit(0, shell="urn:b")
    restart(shop)
    assert shop.ops(A) == [("store", 0, "remote_lost")]
    shop.submit(1, shell="urn:b")
    with pytest.raises(Conflict, match="product is known"):
        shop.submit(0, shell="urn:b")
    shop.submit(0, shell="urn:a")


def test_an_approval_from_before_a_restart_cannot_share_a_shell(shop):
    first = approve(variant(0)[2], None, at=T)
    shop.submit(0, approval=first)
    restart(shop)
    shop.submit(1)  # approved as a new product with the same shell
    with pytest.raises(Conflict, match="product is known"):
        shop.submit(0, approval=first)
    assert shop.ops(A) == [("store", 0, "remote_lost")]


def test_a_slip_does_not_name_an_older_product(shop):
    shop.done(legacy(shop))
    oid = shop.submit(0, shell="urn:slip")
    C.claim(shop.store, "alpha", oid, "w", EPOCH, shop.at).block(shop.at, "conflict")
    with pytest.raises(Conflict, match="older products"):
        shop.submit(2, shell="urn:other")
    shop.done(shop.submit(0))
    shop.submit(2, shell="urn:other")


def test_a_step_that_wrote_nothing_does_not_end_an_unfinished_write(shop):
    shop.done(shop.submit(0))
    k = C.claim(shop.store, "alpha", shop.submit(1, A), "w", EPOCH, shop.at, 60)
    k.start(shop.at)
    k.release(shop.at, 0, "transport")
    k = C.claim(shop.store, "alpha", shop.submit(2, B), "w", EPOCH, shop.at)
    k.block(shop.at, "conflict")
    assert O.standing(shop.store, "alpha", A) == (A, [B])
    k = C.claim(shop.store, "alpha", shop.submit(0, X), "w", EPOCH, shop.at)
    k.start(shop.at)
    k.block(shop.at, "conflict")
    assert O.standing(shop.store, "alpha", A) == (A, [])


def test_one_organisation_does_not_wait_for_another(shop):
    order, product, pins = variant(1)
    first = C.claim(shop.store, "alpha", shop.submit(0), "w", EPOCH, shop.at)
    first.start(shop.at)
    args = order, product, pins, approve(pins, None, at=shop.at), EPOCH, shop.at
    oid = O.submit(shop.store, shop.blobs, "beta", *args)
    C.claim(shop.store, "beta", oid, "w", EPOCH, shop.at).start(shop.at)


def test_a_new_revision_names_the_shell_of_an_older_product(shop):
    """One approval with a shell is enough for all revisions of a product."""
    legacy(shop)
    shop.submit(1, replaces=A)
    shop.submit(2, shell="urn:other")
