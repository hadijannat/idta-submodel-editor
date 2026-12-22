# SPDX-License-Identifier: MPL-2.0
import threading
from pathlib import Path

import pytest

from app.services.exchange import operations as ops
from app.services.exchange.material import Blobs
from app.services.exchange.store import Conflict, Store, canonical, sha

FIX = Path(__file__).resolve().parents[1] / "fixtures/p402"
EPOCH = sha(b"epoch")


def parts(case="one-json"):
    order = (FIX / "json.request.json").read_bytes()
    product = (FIX / f"{case}.aasx").read_bytes()
    ps = sha(product)
    m = {"profile": "identity/1", "source": ps, "derived": ps}
    pins = {
        "orderSha256": sha(order),
        "productSha256": ps,
        "revision": sha(order + product),
        "size": len(product),
        "format": "aasx-json",
        "target": "3.1",
        "templates": [
            {
                "number": "02006",
                "version": "4.0",
                "sha256": sha(b"nameplate"),
                "submodel": 0,
            }
        ],
        "attachments": [],
        "exceptions": [],
        "reportSha256": sha(b"report"),
        "mapping": {
            "profile": "identity/1",
            "sha256": sha(canonical(m).encode("utf-8")),
        },
    }
    assert len(pins) == 11
    return order, product, pins


def approve(pins, replaces=None, by="qa", at=1000, shell="urn:shell:one-json", **more):
    return {
        "by": by,
        "at": at,
        "revision": pins["revision"],
        "replaces": replaces,
        "shell": shell,
        **more,
    }


def make(
    root,
    case="one-json",
    org="alpha",
    now=1000,
    parent=None,
    store=None,
    blobs=None,
    shell=None,
):
    store = store or Store(root.resolve())
    blobs = blobs or Blobs(root.resolve())
    order, product, full = parts(case)
    pins = full
    approval = approve(pins, parent, shell=shell or f"urn:shell:{case}")
    oid = ops.submit(store, blobs, org, order, product, pins, approval, EPOCH, now)
    return store, blobs, oid, pins


def test_submit_current_revision_history(tmp_path):
    store, _, oid, pins = make(tmp_path)
    assert ops.revision(store, "alpha", pins["revision"]) == pins
    h = ops.history(store, "alpha", pins["revision"])
    op = h["operations"][0]
    assert (op["id"], op["kind"], op["state"]) == (oid, "store", "requested")
    assert op["intent"] == {"approval": approve(pins)} and op["epoch"] == EPOCH
    assert [e["event"] for e in h["events"]] == ["requested"]
    assert oid == ops.opid("alpha", pins["revision"], "store", EPOCH)


def test_replay_idempotent_changed_fields_conflict(tmp_path):
    store, blobs, oid, pins = make(tmp_path)
    assert make(tmp_path, store=store, blobs=blobs, now=2000)[2] == oid
    order, product, _ = parts()
    with pytest.raises(Conflict):
        ops.submit(
            store,
            blobs,
            "alpha",
            order,
            product,
            pins,
            approve(pins, by="x"),
            EPOCH,
            1000,
        )
    with pytest.raises(Conflict, match="epoch is not current"):
        ops.submit(
            store, blobs, "alpha", order, product, pins, approve(pins), sha(b"e2"), 1000
        )
    with pytest.raises(Conflict, match="pins mismatch"):
        ops.submit(
            store,
            blobs,
            "alpha",
            order,
            product,
            dict(pins, size=1),
            approve(pins),
            EPOCH,
            1000,
        )
    assert len(ops.history(store, "alpha", pins["revision"])["events"]) == 1


def test_parent_and_wrong_org(tmp_path):
    store, blobs, _, p1 = make(tmp_path)
    same = dict(store=store, blobs=blobs, shell="urn:shell:one-json")
    with pytest.raises(Conflict, match="unknown revision"):
        make(tmp_path, "five-json", parent=sha(b"none"), **same)
    _, _, _, p2 = make(tmp_path, "five-json", parent=p1["revision"], **same)
    with pytest.raises(Conflict, match="out of date"):
        make(tmp_path, "five-json", **same)
    with pytest.raises(Conflict, match="unknown revision"):
        ops.revision(store, "beta", p2["revision"])
    assert ops.history(store, "beta", p1["revision"])["operations"] == []
    with pytest.raises(Conflict, match="unknown revision"):
        make(tmp_path, "five-json", org="beta", parent=p1["revision"], **same)


def test_immutable_bytes_and_fail_closed(tmp_path):
    store, blobs = Store(tmp_path.resolve()), Blobs(tmp_path.resolve())
    order, product, full = parts()
    pins = full
    bad = [
        (bytearray(order), product, pins, approve(pins, at=1), EPOCH, 1),
        (order, product, dict(full, extra=None), approve(pins, at=1), EPOCH, 1),
        (order, product + b"x", pins, approve(pins, at=1), EPOCH, 1),
        (order, product, pins, {}, EPOCH, 1),
        (order, product, pins, approve(pins, at=1), "nothex", 1),
        (order, product, pins, approve(pins, at=1), EPOCH, -1),
        (order, product, pins, approve(pins, at=1), EPOCH, True),
    ]
    for o, p, pn, ap, ep, now in bad:
        with pytest.raises(Conflict):
            ops.submit(store, blobs, "alpha", o, p, pn, ap, ep, now)
    with pytest.raises(Conflict):
        ops.revision(store, "alpha", pins["revision"])
    with pytest.raises(Conflict):
        ops.submit(
            store, blobs, "alpha", order, product, pins, approve(pins, "x"), EPOCH, 1
        )
    with pytest.raises(Conflict):
        ops.enqueue(None, "alpha", pins["revision"], "bogus", {}, EPOCH, 1)


def test_atomic_on_failed_insert(tmp_path):
    store = Store(tmp_path.resolve())
    with store.tx() as c:
        c.execute(
            "CREATE TRIGGER boom BEFORE INSERT ON outbox BEGIN SELECT RAISE(ABORT, 'x'); END"
        )
    with pytest.raises(Conflict, match="submit rejected"):
        make(tmp_path, store=store)
    _, _, full = parts()
    with pytest.raises(Conflict, match="unknown revision"):
        ops.revision(store, "alpha", full["revision"])
    with store.tx() as c:
        c.execute("DROP TRIGGER boom")
    assert make(tmp_path, store=store)[2]


def test_concurrent_same_submission(tmp_path):
    store, blobs = Store(tmp_path.resolve()), Blobs(tmp_path.resolve())
    out, errs = [], []

    def go():
        try:
            out.append(make(tmp_path, store=store, blobs=blobs)[2])
        except Exception as e:  # pragma: no cover
            errs.append(e)

    ts = [threading.Thread(target=go) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errs and len(set(out)) == 1
    _, _, full = parts()
    h = ops.history(store, "alpha", full["revision"])
    assert len(h["operations"]) == 1 and len(h["events"]) == 1
