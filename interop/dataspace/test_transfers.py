# SPDX-License-Identifier: MPL-2.0
"""Fake-management tests for transfers.authorize using synthetic pull-wire.json data."""

import copy
import json
import pathlib
import sys
from contextlib import contextmanager
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import agreements as A  # noqa: E402
import transfers as T  # noqa: E402
from offers import OfferError  # noqa: E402
from transport import TransportError  # noqa: E402

TOK = "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJidXllciJ9.c2lnbmF0dXJlLWZha2U"
RAW = (pathlib.Path(__file__).resolve().parent / "pull-wire.json").read_text()
W = json.loads(RAW.replace("PLACEHOLDER", TOK))
AG, BUY, SUP = W["agreement"], W["buyer"], W["supplier"]
OTHER = "11111111-2222-4333-8444-555555555555"


class Clock:
    def __init__(s):
        s.now = 0.0

    def monotonic(s):
        return s.now

    def sleep(s, d):
        s.now += d


class Ticket:
    def __init__(s, existing=False, identity=None):
        s.existing, s.identity, s.prepared = existing, identity, False
        s.ended = frozenset()

    def prepare(s):
        s.prepared = True

    def bind(s, tid):
        s.identity = tid


@contextmanager
def _action(journal, op):
    yield journal


@pytest.fixture(autouse=True)
def env(monkeypatch):
    c = Clock()
    monkeypatch.setattr(A, "time", c)
    monkeypatch.setattr(T, "time", c)
    monkeypatch.setattr(T, "action", _action)


class Mgmt:
    def __init__(s):
        s.posted, s.posts, s.fail = False, 0, False
        s.buyers = None
        s.buyer = copy.deepcopy(BUY)
        s.supplier = copy.deepcopy(SUP)
        s.edrs = [copy.deepcopy(W["entry"])]
        s.ag = {
            "@id": AG["buyerAgreementId"],
            "assetId": AG["assetId"],
            "agreementId": AG["agreementId"],
            "contractSigningDate": AG["contractSigningDate"],
        }

    def management(s, role, method, path, data=None, expected=(200,)):
        if method == "POST" and path == "/v3/transferprocesses":
            s.posts += 1
            s.posted = True
            if s.fail:
                raise TransportError("lost ack")
            return {"@type": "IdResponse", "@id": BUY["@id"]}
        if path == "/v3/transferprocesses/request":
            if role == "supplier":
                return [copy.deepcopy(s.supplier)]
            if s.buyers is not None:
                return copy.deepcopy(s.buyers)
            return [copy.deepcopy(s.buyer)] if s.posted else []
        if path == "/v3/edrs/request":
            return copy.deepcopy(s.edrs)
        if path.endswith("/dataaddress"):
            return copy.deepcopy(W["edr"])
        if path.startswith("/v3/contractagreements/"):
            return copy.deepcopy(s.ag)
        if path == f"/v3/transferprocesses/{BUY['@id']}":
            return copy.deepcopy(s.buyer)
        if path == f"/v3/transferprocesses/{SUP['@id']}":
            return copy.deepcopy(s.supplier)
        raise TransportError(path)


def run(m, ticket, **kw):
    return T.authorize(m, copy.deepcopy(AG), journal=ticket, **kw)


def test_direct():
    m, tk = Mgmt(), Ticket()
    summary, secret = run(m, tk)
    assert m.posts == 1 and tk.prepared and tk.identity == BUY["@id"]
    assert summary["transferId"] == BUY["@id"]
    assert summary["supplierTransferId"] == SUP["@id"]
    assert secret.reveal() == TOK and TOK not in repr(secret)


def test_lost_ack_then_reconcile():
    m, tk = Mgmt(), Ticket()
    m.fail = True
    with pytest.raises(OfferError, match="reconcile_only"):
        run(m, tk)
    assert tk.identity is None
    tk2 = Ticket(existing=True)
    summary, _ = run(m, tk2, reconcile_only=True)
    assert m.posts == 1 and tk2.identity == BUY["@id"]
    assert summary["transferId"] == BUY["@id"]


def test_wrong_transfer():
    m = Mgmt()
    bad = copy.deepcopy(BUY)
    bad["contractId"] = OTHER
    m.buyers = [bad]
    with pytest.raises(OfferError, match="foreign"):
        run(m, Ticket())
    assert m.posts == 0


def test_repeated_transfers():
    m = Mgmt()
    dup = copy.deepcopy(BUY)
    dup["@id"] = OTHER
    m.buyers = [copy.deepcopy(BUY), dup]
    with pytest.raises(OfferError, match="duplicate"):
        run(m, Ticket())
    assert m.posts == 0


def test_pending_not_listed_no_reissue():
    m = Mgmt()
    with pytest.raises(OfferError, match="refusing to reissue"):
        run(m, Ticket(existing=True), reconcile_only=True)
    assert m.posts == 0


def test_no_record_reconcile_only():
    m = Mgmt()
    with pytest.raises(OfferError, match="no prior record"):
        run(m, Ticket(), reconcile_only=True)
    assert m.posts == 0


def test_edr_entry_count():
    m = Mgmt()
    m.edrs = m.edrs * 2
    with pytest.raises(OfferError, match="edr entry"):
        run(m, Ticket())
    m.edrs = []
    with pytest.raises(OfferError):
        run(m, Ticket(existing=True, identity=BUY["@id"]))


def test_rejected_terminal():
    m = Mgmt()
    m.buyer["state"] = "TERMINATED"
    with pytest.raises(OfferError, match="not live"):
        run(m, Ticket())


def test_corrupted_identity():
    m = Mgmt()
    m.posted = True
    with pytest.raises(OfferError):
        run(m, Ticket(existing=True, identity=OTHER))
    with pytest.raises(OfferError):
        run(m, Ticket(existing=True, identity="not-a-uuid"))
    assert m.posts == 0


def test_changed_agreement():
    m = Mgmt()
    m.ag["agreementId"] = OTHER
    with pytest.raises(OfferError, match="contract changed"):
        run(m, Ticket())


TR = {
    "transferId": BUY["@id"],
    "supplierTransferId": SUP["@id"],
    "agreementId": AG["agreementId"],
    "assetId": AG["assetId"],
    "transferType": "HttpData-PULL",
}
TERM = ("supplier", "POST", f"/v3/transferprocesses/{SUP['@id']}/terminate")


class Stop(Mgmt):
    """term: ok | lost (committed, ack lost) | refuse; dele: ok | lost | keep."""

    def __init__(s, term="ok", dele="ok", lag=False):
        super().__init__()
        s.posted, s.term, s.dele, s.lag, s.calls = True, term, dele, lag, []

    def management(s, role, method, path, data=None, expected=(200,)):
        s.calls.append((role, method, path))
        if path.endswith("/terminate"):
            if s.term != "refuse":
                s.supplier["state"] = "TERMINATED"
                if not s.lag:
                    s.buyer["state"] = "TERMINATED"
            if s.term != "ok":
                raise TransportError("lost ack")
            return None
        if method == "DELETE" and path == f"/v3/edrs/{BUY['@id']}":
            if s.dele != "keep":
                s.edrs = []
            if s.dele != "ok":
                raise TransportError("lost ack")
            return None
        return super().management(role, method, path, data, expected)

    def writes(s):
        return [
            c
            for c in s.calls
            if c[1] in ("POST", "DELETE") and not c[2].endswith("/request")
        ]


def stop(m, tr=TR, **kw):
    try:
        return T.stop(m, copy.deepcopy(AG), copy.deepcopy(tr), **kw)
    finally:
        assert not any(
            "contractagreements" in p and mt != "GET" for _, mt, p in m.calls
        )


def test_stop_then_idempotent():
    m = Stop()
    r = stop(m)
    assert r["state"] == "TERMINATED" and r["terminatedNow"] and r["edrRemoved"]
    assert r["edrPresent"] is False and m.writes()[0] == TERM
    n = len(m.writes())
    r2 = stop(m)
    assert not r2["terminatedNow"] and not r2["edrRemoved"]
    assert len(m.writes()) == n


def test_stop_uncertain_ack_committed():
    m = Stop(term="lost")
    r = stop(m)
    assert r["terminatedNow"] is False and r["state"] == "TERMINATED"
    assert m.writes().count(TERM) == 1


def test_stop_refused():
    m = Stop(term="refuse")
    with pytest.raises(OfferError, match="not accepted"):
        stop(m)
    assert not any(c[1] == "DELETE" for c in m.calls)


def test_stop_edr_delete_lost_ack_but_gone():
    r = stop(Stop(dele="lost"))
    assert r["edrRemoved"] is False and r["edrPresent"] is False


def test_stop_edr_retained():
    with pytest.raises(OfferError, match="edr entry still present"):
        stop(Stop(dele="keep"))


def test_stop_foreign_edr_not_deleted():
    m = Stop()
    m.edrs[0]["agreementId"] = OTHER
    with pytest.raises(OfferError, match="foreign edr"):
        stop(m)
    assert not any(c[1] == "DELETE" for c in m.calls)


def test_stop_foreign_transfer_no_writes():
    m = Stop()
    with pytest.raises(OfferError):
        stop(m, dict(TR, supplierTransferId=OTHER))
    with pytest.raises(OfferError, match="binding"):
        stop(m, dict(TR, agreementId=OTHER))
    assert m.writes() == []


def test_stop_wrong_correlation_no_writes():
    m = Stop()
    m.supplier["correlationId"] = OTHER
    with pytest.raises(OfferError, match="supplier transfer binding"):
        stop(m)
    m2 = Stop()
    m2.buyer["type"] = "PROVIDER"
    with pytest.raises(OfferError, match="buyer transfer binding"):
        stop(m2)
    assert m.writes() == m2.writes() == []


def test_stop_wrong_recipient_never_targets_buyer():
    m = Stop()
    stop(m)
    assert [c for c in m.writes() if c[2].endswith("/terminate")] == [TERM]


def test_stop_buyer_still_pending():
    m = Stop(lag=True)
    with pytest.raises(OfferError):
        stop(m, timeout=1)
    assert not any(c[1] == "DELETE" for c in m.calls)


ENDED, PEER = (
    "22222222-2222-4333-8444-555555555555",
    "33333333-2222-4333-8444-555555555555",
)


def earlier(m, state="TERMINATED"):
    """An earlier attempt that both connectors still list."""
    mine = dict(copy.deepcopy(BUY), **{"@id": ENDED, "correlationId": PEER})
    theirs = dict(copy.deepcopy(SUP), **{"@id": PEER, "correlationId": ENDED})
    real = m.management

    def management(role, method, path, data=None, expected=(200,)):
        out = real(role, method, path, data, expected)
        if path == "/v3/transferprocesses/request":
            out.append(dict(mine if role == "buyer" else theirs, state=state))
        return out

    m.management = management


def test_an_ended_attempt_does_not_block_the_next():
    m, tk = Mgmt(), Ticket()
    earlier(m)
    with pytest.raises(OfferError, match="unowned"):
        run(m, tk)  # not recorded as ours: refused
    assert m.posts == 0
    tk.ended = frozenset({ENDED})
    assert run(m, tk)[0]["transferId"] == BUY["@id"] and m.posts == 1


def test_an_attempt_recorded_as_ended_must_have_ended():
    m, tk = Mgmt(), Ticket()
    earlier(m, state="STARTED")
    tk.ended = frozenset({ENDED})
    with pytest.raises(OfferError, match="live again"):
        run(m, tk)
    assert m.posts == 0
