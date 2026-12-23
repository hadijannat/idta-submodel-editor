# SPDX-License-Identifier: MPL-2.0
"""Controller tests for agreements.negotiate/reject_known with a fake management API."""

import pathlib
import sys
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import agreements as A  # noqa: E402
from offers import OfferError  # noqa: E402
from transport import TransportError  # noqa: E402
from test_agreements import wire  # noqa: E402


class Clock:
    def __init__(s):
        s.now = 0.0

    def monotonic(s):
        return s.now

    def sleep(s, d):
        s.now += d


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(A, "time", c)
    return c


@pytest.fixture
def j(tmp_path):
    return str(tmp_path / "neg.json")


class T:
    """mode: ok | lost (created, reply lost) | nothing (no remote) | bad (bad ack)."""

    def __init__(s, created=False):
        s.w, s.created, s.mode = wire(), created, "ok"
        s.w["denied"]["errorDetail"] = (
            "code=400 Contract offer is not valid: Pre-validator failed: lab"
        )
        s.posts, s.extra, s.calls = 0, [], []

    def management(s, role, method, path, data=None, expected=(200,)):
        w = s.w
        s.calls.append((role, method, path))
        if method == "POST" and path == A._NEG:
            s.posts += 1
            neg = w["denied"] if role == "denied" else w["buyer"]
            s.created |= s.mode in ("ok", "lost")
            if s.mode in ("lost", "nothing"):
                raise TransportError("reply lost")
            if s.mode == "bad":
                return {"@type": "Error"}
            return {"@type": "IdResponse", "@id": neg["@id"]}
        if path == A._AGR + "/request":
            return []
        if path == A._NEG + "/request":
            base = {
                "buyer": [w["buyer"]] if s.created else [],
                "supplier": [w["supplier"]],
            }.get(role, [])
            return base + s.extra
        if path.startswith(A._AGR):
            return w[role + "ById"]
        if path.endswith("/agreement"):
            return w[role + "ByNeg"]
        return {x["@id"]: x for x in (w["buyer"], w["supplier"], w["denied"])}[
            path.split("/")[3]
        ]


def run(t, j, **kw):
    return A.negotiate(t, t.w["offer"], journal=j, **kw)


def test_normal_ack(j):
    t = T()
    r = run(t, j)
    assert r["agreementId"] == "3a73e36a-e6cf-4b45-a700-2fb030d08f8c"
    assert r["buyerNegotiationId"] == t.w["buyer"]["@id"] and t.posts == 1


def test_lost_reply_after_commit_reconciles(j):
    t = T()
    t.mode = "lost"
    with pytest.raises(OfferError, match="reconcile_only"):
        run(t, j)
    t.mode = "ok"
    assert (
        run(t, j, reconcile_only=True)["supplierNegotiationId"]
        == t.w["supplier"]["@id"]
    )
    assert t.posts == 1


def test_pending_no_remote_refuses_reissue(j):
    t = T()
    t.mode = "nothing"
    with pytest.raises(OfferError):
        run(t, j)
    for kw in ({}, {"reconcile_only": True}):
        with pytest.raises(OfferError, match="refusing to reissue"):
            run(t, j, **kw)
    assert t.posts == 1


def test_foreign_negotiation_on_asset_refused(j):
    t = T()
    t.extra = [
        {
            "@id": "0b9f1c52-6d1e-4c43-9a57-3f1f5e2a9d10",
            "assetId": t.w["offer"]["assetId"],
            "type": "PROVIDER",
            "protocol": A.PROTO,
        }
    ]
    with pytest.raises(OfferError, match="foreign negotiation"):
        run(t, j)
    assert t.posts == 0


def test_unowned_existing_negotiation_refused(j):
    t = T(created=True)
    with pytest.raises(OfferError, match="unowned existing"):
        run(t, j)
    assert t.posts == 0


def test_duplicate_consumer_negotiations(j):
    t = T(created=True)
    t.extra = [dict(t.w["buyer"], **{"@id": "5c2d8e11-7a3b-4f6e-8d21-1e9b0c4a7f33"})]
    with pytest.raises(OfferError, match="duplicate consumer"):
        run(t, j)
    assert t.posts == 0


def test_timeout_while_pending(j, clock):
    t = T()
    t.w["buyer"] = dict(t.w["buyer"], state="REQUESTED")
    with pytest.raises(OfferError, match="timeout"):
        run(t, j, timeout=5)
    assert t.posts == 1 and clock.now >= 5


def test_terminated_not_reissued(j):
    t = T()
    t.w["buyer"] = dict(t.w["buyer"], state="TERMINATED")
    with pytest.raises(OfferError, match="not reissuing"):
        run(t, j)
    with pytest.raises(OfferError):
        run(t, j, reconcile_only=True)
    assert t.posts == 1


def test_bad_ack_shape(j):
    t = T()
    t.mode = "bad"
    with pytest.raises(OfferError, match="reconcile_only"):
        run(t, j)
    assert t.posts == 1


def test_malformed_ack_id(j):
    t = T()
    t.w["buyer"] = dict(t.w["buyer"], **{"@id": "not-a-uuid"})
    with pytest.raises(OfferError, match="reconcile_only"):
        run(t, j)
    assert t.posts == 1


def test_malformed_provider_role(j):
    t = T()
    t.w["supplier"] = dict(t.w["supplier"], type="CONSUMER")
    with pytest.raises(OfferError, match="provider negotiation shape"):
        run(t, j)


def test_unknown_state(j):
    t = T()
    t.w["buyer"] = dict(t.w["buyer"], state="WEIRD")
    with pytest.raises(OfferError, match="unknown negotiation state"):
        run(t, j)


def test_denied_probe_ok():
    t = T()
    r = A.reject_known(t, t.w["offer"])
    assert r["state"] == "TERMINATED" and r["agreements"] == 0
    assert r["negotiationId"] == t.w["denied"]["@id"] and t.posts == 1
    assert all(c[0] != "buyer" or c[2] == A._AGR + "/request" for c in t.calls)


@pytest.mark.parametrize(
    "patch,msg",
    [
        ({"state": "FINALIZED"}, "expected TERMINATED"),
        ({"errorDetail": "code=500 boom"}, "errorDetail"),
        ({"contractAgreementId": "x"}, "unexpected denied fields|agreement"),
        ({"type": "PROVIDER"}, "denied role"),
    ],
)
def test_denied_probe_rejects_bad_outcome(patch, msg):
    t = T()
    t.w["denied"] = dict(t.w["denied"], **patch)
    with pytest.raises(OfferError, match=msg):
        A.reject_known(t, t.w["offer"])


def test_changed_offer_reuse_refused(j):
    t = T()
    run(t, j)
    changed = dict(t.w["offer"], endpoint="http://evil:8184/protocol/2025-1")
    with pytest.raises(OfferError):
        A.negotiate(t, changed, journal=j)
    with pytest.raises(OfferError):
        A.negotiate(t, changed, journal=j, reconcile_only=True)
    assert t.posts == 1


@pytest.mark.parametrize("state", ["TERMINATED", "REQUESTED"])
def test_only_an_ended_attempt_is_passed_over(state):
    t, a = T(created=True), wire()["offer"]["assetId"]
    old = "22222222-2222-4333-8444-555555555555"
    real = t.management

    def management(role, method, path, data=None, expected=(200,)):
        out = real(role, method, path, data, expected)
        if path == A._NEG + "/request":
            out = [*out, dict(t.w["buyer"], **{"@id": old, "state": state})]
        return out

    t.management = management
    with pytest.raises(OfferError, match="duplicate"):
        A._consumer(t, "buyer", a)
    if state == "TERMINATED":
        found = A._consumer(t, "buyer", a, frozenset({old}))
        assert found["@id"] == t.w["buyer"]["@id"]
    else:
        with pytest.raises(OfferError, match="live again"):
            A._consumer(t, "buyer", a, frozenset({old}))


def test_the_supplier_item_is_the_one_the_buyer_names():
    one, two = ({"@id": i, "state": "FINALIZED"} for i in "ab")
    A._paired([one], "a")
    A._paired([one, two], "a")  # over, although it cannot be ended
    for hits in ([two], [one, one]):
        with pytest.raises(OfferError, match="not correlated"):
            A._paired(hits, "a")
    with pytest.raises(OfferError, match="still open"):
        A._paired([one, dict(two, state="AGREED")], "a")
