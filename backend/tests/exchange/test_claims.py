# SPDX-License-Identifier: MPL-2.0

import threading
import pytest

from app.services.exchange import claims as C
from app.services.exchange.operations import current, due, enqueue, history
from app.services.exchange.store import Conflict
from .test_operations import make, EPOCH

NOW = 1000
U1 = "12345678-1234-4123-8123-123456789abc"
U2 = "87654321-4321-4321-9321-cba987654321"


def setup(tmp_path):
    store, blobs, oid, pins = make(tmp_path)
    with store.tx(False) as c:
        org = c.execute("SELECT org FROM operations WHERE id=?", (oid,)).fetchone()[0]
    return store, org, oid, pins


def row(store, org, oid):
    with store.tx(False) as c:
        return current(c, org, oid)


def outbox(store, org, oid):
    with store.tx(False) as c:
        return c.execute(
            "SELECT due FROM outbox WHERE org=? AND id=?", (org, oid)
        ).fetchone()


def local(store, org, oid, t, res=None):
    k = C.claim(store, org, oid, "w1", EPOCH, t)
    return k.finish(res or {"ok": True}, t)


def remote(store, org, oid, t, key, ident):
    k = C.claim(store, org, oid, "w1", EPOCH, t)
    k.prepare(row(store, org, oid)["intent"], t)
    k.bind(ident, t)
    return k.finish({key: ident}, t)


def to_offer(store, org, oid):
    d = local(store, org, oid, NOW)
    return local(store, org, d, NOW)


def test_chain_to_inspect_then_explicit_withdraw(tmp_path):
    store, org, oid, pins = setup(tmp_path)
    off = to_offer(store, org, oid)
    assert row(store, org, off)["kind"] == "offer"
    neg = local(store, org, off, NOW, {"o": 1})
    assert row(store, org, neg)["intent"] == {
        "operation": "negotiate",
        "offer": {"o": 1},
    }
    tr = remote(store, org, neg, NOW, "buyerNegotiationId", U1)
    assert row(store, org, tr)["intent"] == {
        "operation": "transfer",
        "agreement": {"buyerNegotiationId": U1},
    }
    rc = remote(store, org, tr, NOW, "transferId", U2)
    assert row(store, org, rc)["intent"]["prior"] == tr
    ins = local(store, org, rc, NOW)
    assert row(store, org, ins)["kind"] == "inspect"
    assert row(store, org, ins)["intent"]["prior"] == rc
    assert local(store, org, ins, NOW) is None
    assert outbox(store, org, ins) is None
    with store.tx() as c:
        w = enqueue(c, org, pins["revision"], "withdraw", {"why": "x"}, EPOCH, NOW)
    assert row(store, org, w)["state"] == "requested"
    assert local(store, org, w, NOW) is None


def test_takeover_fence_and_stale_mutations(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    a = C.claim(store, org, oid, "w1", EPOCH, NOW, ttl=10)
    with pytest.raises(Conflict):
        C.claim(store, org, oid, "w2", EPOCH, NOW + 9)
    with pytest.raises(Conflict):
        C.claim(store, org, oid, "w1", EPOCH, NOW + 9)
    with pytest.raises(Conflict):
        a.read(NOW + 10)
    b = C.claim(store, org, oid, "w2", EPOCH, NOW + 10)
    assert b.fence == a.fence + 1
    for f in (
        lambda: a.renew(NOW + 11),
        lambda: a.release(NOW + 11),
        lambda: a.block(NOW + 11, "conflict"),
        lambda: a.finish({"x": 1}, NOW + 11),
    ):
        with pytest.raises(Conflict):
            f()
    assert row(store, org, oid)["owner"] == "w2"
    c2 = C.claim(store, org, oid, "w1", EPOCH, NOW + 400)
    assert c2.fence == b.fence + 1


def test_release_delay_and_block(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    C.claim(store, org, oid, "w1", EPOCH, NOW).release(NOW + 1, delay=50)
    assert outbox(store, org, oid)[0] == NOW + 51
    with pytest.raises(Conflict):
        C.claim(store, org, oid, "w1", EPOCH, NOW + 50)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW + 51)
    for d in (-1, 86401, True, "1"):
        with pytest.raises(Conflict):
            k.release(NOW + 52, delay=d)
    with pytest.raises(Conflict):
        k.block(NOW + 52, "confirmed")
    k.block(NOW + 52, "conflict")
    assert row(store, org, oid)["state"] == "conflict"
    assert outbox(store, org, oid) is None
    with pytest.raises(Conflict):
        C.claim(store, org, oid, "w1", EPOCH, NOW + 999)


def test_wrong_epoch_ttl_owner_clock(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    with pytest.raises(Conflict):
        C.claim(store, org, oid, "w1", "0" * 64, NOW)
    for t in (0, 1801, -5, True, 1.5, "60"):
        with pytest.raises(Conflict):
            C.claim(store, org, oid, "w1", EPOCH, NOW, ttl=t)
    for o in ("", "-x", "a" * 129, None, "a b"):
        with pytest.raises(Conflict):
            C.claim(store, org, oid, o, EPOCH, NOW)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW, ttl=1800)
    with pytest.raises(Conflict):
        k.renew(NOW, ttl=0)
    with pytest.raises(Conflict):
        k.renew(NOW - 1)
    with pytest.raises(Conflict):
        k.finish({"x": 1}, NOW - 1)
    assert row(store, org, oid)["state"] == "requested"


def test_prepared_or_bound_never_reprepares_and_recovers(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    neg = local(store, org, to_offer(store, org, oid), NOW, {"o": 1})
    intent = row(store, org, neg)["intent"]
    k = C.claim(store, org, neg, "w1", EPOCH, NOW, ttl=10)
    with pytest.raises(Conflict):
        k.prepare({"operation": "negotiate", "offer": {"o": 2}}, NOW)
    k.prepare(intent, NOW)
    with pytest.raises(Conflict):
        k.prepare(intent, NOW)
    with pytest.raises(Conflict):
        k.bind("not-a-uuid", NOW)
    k.bind(U1, NOW)
    with pytest.raises(Conflict):
        k.bind(U2, NOW)
    k2 = C.claim(store, org, neg, "w2", EPOCH, NOW + 10)
    with pytest.raises(Conflict):
        k2.prepare(intent, NOW + 10)
    with pytest.raises(Conflict):
        k2.bind(U1, NOW + 10)
    with pytest.raises(Conflict):
        k2.finish({"buyerNegotiationId": U2}, NOW + 10)
    with pytest.raises(Conflict):
        k.finish({"buyerNegotiationId": U1}, NOW + 10)
    assert k2.finish({"buyerNegotiationId": U1}, NOW + 10)
    assert row(store, org, neg)["state"] == "confirmed"


def test_concurrent_contention_single_winner(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    n = 8
    gate = threading.Barrier(n)
    wins, errs = [], []

    def go(i):
        gate.wait()
        try:
            wins.append(C.claim(store, org, oid, f"w{i}", EPOCH, NOW))
        except Conflict:
            errs.append(i)

    ts = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(wins) == 1 and len(errs) == n - 1
    assert row(store, org, oid)["owner"] == wins[0].owner


def test_successor_insert_error_rolls_back(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW)
    with store.tx() as c:
        c.execute(
            "CREATE TRIGGER boom BEFORE INSERT ON operations "
            "BEGIN SELECT RAISE(ABORT, 'boom'); END"
        )
    with pytest.raises(Conflict):
        k.finish({"ok": True}, NOW)
    r = row(store, org, oid)
    assert r["state"] == "requested" and r["owner"] == "w1"
    assert outbox(store, org, oid) is not None
    with store.tx() as c:
        c.execute("DROP TRIGGER boom")
    nxt = k.finish({"ok": True}, NOW)
    assert row(store, org, nxt)["state"] == "requested"
    assert row(store, org, oid)["state"] == "confirmed"


def test_outbox_evidence_missing_blocks_finish(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW)
    with store.tx() as c:
        c.execute("DELETE FROM outbox WHERE org=? AND id=?", (org, oid))
    with pytest.raises(Conflict):
        k.finish({"ok": True}, NOW)
    with pytest.raises(Conflict, match="missing outbox"):
        row(store, org, oid)


def test_wrong_prepare_and_bind(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW)
    with pytest.raises(Conflict):
        k.prepare(row(store, org, oid)["intent"], NOW)
    with pytest.raises(Conflict):
        k.bind(U1, NOW)
    k.release(NOW)
    neg = local(store, org, to_offer(store, org, oid), NOW, {"o": 1})
    k2 = C.claim(store, org, neg, "w1", EPOCH, NOW)
    with pytest.raises(Conflict):
        k2.bind(U1, NOW)
    with pytest.raises(Conflict):
        k2.finish({"buyerNegotiationId": U1}, NOW)
    assert row(store, org, neg)["state"] == "requested"


def test_stale_retry_after_release(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW)
    k.release(NOW + 1)
    for f in (
        lambda: k.finish({"ok": True}, NOW + 2),
        lambda: k.renew(NOW + 2),
        lambda: k.release(NOW + 2),
        lambda: k.block(NOW + 2, "conflict"),
    ):
        with pytest.raises(Conflict):
            f()
    r = row(store, org, oid)
    assert r["state"] == "requested" and r["owner"] is None
    k2 = C.claim(store, org, oid, "w2", EPOCH, NOW + 2)
    assert k2.fence == k.fence + 1


def cols(store):
    with store.tx(False) as c:
        return {r[1] for r in c.execute("PRAGMA table_info(operations)")}


def tamper(store, org, oid, col, val):
    assert col in cols(store)
    with store.tx() as c:
        c.execute(
            f"UPDATE operations SET {col}=? WHERE org=? AND id=?", (val, org, oid)
        )


@pytest.mark.parametrize(
    "col,val",
    [
        ("state", "confirmed"),
        ("result", '{"ok":true}'),
        ("remote", U2),
        ("epoch", "0" * 64),
        ("intent", '{"x":1}'),
        ("fence", 999),
        ("owner", "w9"),
        ("until_at", NOW + 5000),
        ("updated", NOW + 7),
    ],
)
def test_current_read_detects_operation_drift(tmp_path, col, val):
    store, org, oid, _ = setup(tmp_path)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW)
    tamper(store, org, oid, col, val)
    with pytest.raises(Conflict):
        k.read(NOW)
    with pytest.raises(Conflict):
        k.finish({"ok": True}, NOW)


def test_bound_remote_drift_detected(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    neg = local(store, org, to_offer(store, org, oid), NOW, {"o": 1})
    k = C.claim(store, org, neg, "w1", EPOCH, NOW)
    k.prepare(row(store, org, neg)["intent"], NOW)
    k.bind(U1, NOW)
    tamper(store, org, neg, "remote", U2)
    with pytest.raises(Conflict):
        k.read(NOW)
    with pytest.raises(Conflict):
        k.finish({"buyerNegotiationId": U2}, NOW)


def test_missing_outbox_read_and_row_conflict(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW)
    with store.tx() as c:
        c.execute("DELETE FROM outbox WHERE org=? AND id=?", (org, oid))
    with pytest.raises(Conflict):
        k.read(NOW)
    with pytest.raises(Conflict):
        row(store, org, oid)


def neg_for(store, org, oid):
    return local(store, org, to_offer(store, org, oid), NOW, {"o": 1})


def bind(store, org, neg, ident):
    k = C.claim(store, org, neg, "w1", EPOCH, NOW)
    k.prepare(row(store, org, neg)["intent"], NOW)
    k.bind(ident, NOW)
    return k


def test_remote_id_not_reused_across_revisions_same_org(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    _, _, oid2, pins2 = make(
        tmp_path,
        case="five-json",
        org=org,
        store=store,
        blobs=None,
    )
    a = neg_for(store, org, oid)
    b = neg_for(store, org, oid2)
    bind(store, org, a, U1)
    k = C.claim(store, org, b, "w1", EPOCH, NOW)
    k.prepare(row(store, org, b)["intent"], NOW)
    with pytest.raises(Conflict):
        k.bind(U1, NOW)
    assert row(store, org, b)["state"] == "prepared"
    k.bind(U2, NOW)


def test_an_observed_request_is_recorded_whole_or_not_at_all(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    _, _, oid2, _ = make(
        tmp_path,
        case="five-json",
        org=org,
        store=store,
        blobs=None,
    )
    a, b = neg_for(store, org, oid), neg_for(store, org, oid2)
    k = C.claim(store, org, a, "w1", EPOCH, NOW)
    with pytest.raises(Conflict):
        k.observe("not-a-uuid", NOW)
    k.observe(U1, NOW)
    events = [
        e["event"]
        for e in history(store, org, row(store, org, a)["revision"])["events"]
        if e["id"] == a
    ]
    assert events == ["requested", "claimed", "prepared", "bound"]
    with pytest.raises(Conflict):
        k.observe(U1, NOW)
    k2 = C.claim(store, org, b, "w1", EPOCH, NOW)
    with pytest.raises(Conflict, match="duplicate remote"):
        k2.observe(U1, NOW)  # already recorded for another step
    assert row(store, org, b)["state"] == "requested"
    k2.observe(U2, NOW)
    assert k.finish({"buyerNegotiationId": U1}, NOW)


def test_a_withdrawn_revision_records_no_new_request(tmp_path):
    store, org, oid, pins = setup(tmp_path)
    k = C.claim(store, org, neg_for(store, org, oid), "w1", EPOCH, NOW)
    with store.tx() as c:
        rev = pins["revision"], "withdraw", {"why": "qa"}, EPOCH
        enqueue(c, org, *rev, NOW)
    with pytest.raises(Conflict, match="withdrawal requested"):
        k.observe(U1, NOW)


def test_same_remote_id_valid_in_other_org(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    _, _, oid2, _ = make(tmp_path, org="beta", store=store)
    a = neg_for(store, org, oid)
    b = neg_for(store, "beta", oid2)
    ka = bind(store, org, a, U1)
    kb = bind(store, "beta", b, U1)
    assert ka.finish({"buyerNegotiationId": U1}, NOW)
    assert kb.finish({"buyerNegotiationId": U1}, NOW)
    assert row(store, "beta", b)["state"] == "confirmed"


def test_renew_must_not_shorten(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW, ttl=100)
    before = row(store, org, oid)["until_at"]
    with pytest.raises(Conflict):
        k.renew(NOW + 1, ttl=10)
    assert row(store, org, oid)["until_at"] == before
    assert k.renew(NOW + 1, ttl=200) == NOW + 201


@pytest.mark.parametrize("due", ["x", NOW - 5, -1, 1.5])
def test_due_time_corruption(tmp_path, due):
    store, org, oid, _ = setup(tmp_path)
    with store.tx() as c:
        c.execute("UPDATE outbox SET due=? WHERE org=? AND id=?", (due, org, oid))
    with pytest.raises(Conflict):
        C.claim(store, org, oid, "w1", EPOCH, NOW)


def test_clock_regression_inside_lease(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW, ttl=100)
    k.renew(NOW + 10, ttl=100)
    for f in (
        lambda: k.read(NOW + 5),
        lambda: k.renew(NOW + 5, ttl=200),
        lambda: k.release(NOW + 5),
        lambda: k.finish({"ok": True}, NOW + 5),
    ):
        with pytest.raises(Conflict):
            f()
    assert row(store, org, oid)["owner"] == "w1"


def test_result_drift_after_confirmed(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    local(store, org, oid, NOW, {"ok": True})
    assert row(store, org, oid)["state"] == "confirmed"
    tamper(store, org, oid, "result", '{"ok":false}')
    with pytest.raises(Conflict):
        row(store, org, oid)


def test_prepare_and_bind_exact_replay_rejected(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    neg = local(store, org, to_offer(store, org, oid), NOW, {"o": 1})
    k = C.claim(store, org, neg, "w1", EPOCH, NOW)
    intent = row(store, org, neg)["intent"]
    k.prepare(intent, NOW)
    with pytest.raises(Conflict):
        k.prepare(intent, NOW)
    k.bind(U1, NOW)
    with pytest.raises(Conflict):
        k.bind(U1, NOW)
    r = row(store, org, neg)
    assert r["remote"] == U1 and r["fence"] == k.fence


def test_failed_claim_keeps_fence(tmp_path):
    store, org, oid, _ = setup(tmp_path)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW, ttl=10)
    for who, ep in (("w2", EPOCH), ("w1", EPOCH), ("w2", "0" * 64)):
        with pytest.raises(Conflict):
            C.claim(store, org, oid, who, ep, NOW + 5)
    r = row(store, org, oid)
    assert r["fence"] == k.fence and r["owner"] == "w1"
    assert k.read(NOW + 6)["fence"] == k.fence


@pytest.mark.parametrize(
    "col,val",
    [("state", "requested"), ("owner", "w9"), ("until_at", NOW + 50), ("fence", 999)],
)
def test_check_terminal_tamper(tmp_path, col, val):
    store, org, oid, _ = setup(tmp_path)
    local(store, org, oid, NOW)
    tamper(store, org, oid, col, val)
    with pytest.raises(Conflict):
        row(store, org, oid)
    with pytest.raises(Conflict):
        C.claim(store, org, oid, "w2", EPOCH, NOW + 1)


def test_release_records_a_fixed_reason_and_never_free_text(tmp_path):
    store, org, oid, pins = setup(tmp_path)
    k = C.claim(store, org, oid, "w1", EPOCH, NOW)
    for bad in ("", "Bearer abc", "https://x", "a" * 41, 7, "Upper"):
        with pytest.raises(Conflict):
            k.release(NOW, reason=bad)
    k.release(NOW, delay=5, reason="outcome-unknown")
    last = history(store, org, pins["revision"])["events"][-1]
    assert last["event"] == "released"
    assert last["details"] == {"fence": 1, "due": NOW + 5, "reason": "outcome-unknown"}


def test_due_lists_only_open_unheld_work(tmp_path):
    store, org, oid, pins = setup(tmp_path)
    want = {
        "id": oid,
        "revision": pins["revision"],
        "kind": "store",
        "epoch": EPOCH,
    }
    assert due(store, org, EPOCH, row(store, org, oid)["created"] - 1) == []
    assert due(store, org, EPOCH, NOW) == [want]
    assert due(store, "beta", EPOCH, NOW) == []
    k = C.claim(store, org, oid, "w1", EPOCH, NOW, ttl=10)
    assert due(store, org, EPOCH, NOW + 9) == []
    assert due(store, org, EPOCH, NOW + 10) == [want]  # the lease ran out
    k.release(NOW + 1, delay=50)
    assert due(store, org, EPOCH, NOW + 50) == [] and due(
        store, org, EPOCH, NOW + 51
    ) == [want]
    following = local(store, org, oid, NOW + 51)
    assert [d["id"] for d in due(store, org, EPOCH, NOW + 51)] == [following]
    for bad in (True, "1", -1):
        with pytest.raises(Conflict):
            due(store, org, EPOCH, bad)
