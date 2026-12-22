# SPDX-License-Identifier: MPL-2.0
"""Idempotent buyer PULL transfer for a verified agreement."""

import time
from journal import action
from offers import OfferError, _need
from agreements import _m, _uuid, _poll, _list, _live, _paired, PROTO, CTX, DSP
from pull_checks import check, mine

_TP = "/v3/transferprocesses"
_BAD = {
    "TERMINATING",
    "TERMINATED",
    "COMPLETING",
    "COMPLETED",
    "SUSPENDING",
    "SUSPENDED",
    "DEPROVISIONING",
    "DEPROVISIONED",
}


def _mine(t, a, ended=frozenset()):
    hits = [
        x
        for x in _list(t, "buyer", _TP)
        if (
            x.get("assetId") == a["assetId"]
            or x.get("contractId") == a["buyerAgreementId"]
        )
        and _live(x, ended)
    ]
    for x in hits:
        _need(
            x.get("contractId") == a["buyerAgreementId"]
            and x.get("assetId") == a["assetId"]
            and x.get("type") == "CONSUMER",
            "foreign transfer on asset",
        )
    _need(len(hits) <= 1, "duplicate buyer transfers")
    return _uuid(hits[0]["@id"], "listed transfer id", True) if hits else None


def _get(t, role, tid):
    r = _m(t, role, "GET", f"{_TP}/{tid}")
    _need(isinstance(r, dict) and r.get("@id") == tid, f"{role} transfer GET")
    s = r.get("state")
    _need(isinstance(s, str) and s not in _BAD, f"{role} transfer not live")
    return r if s == "STARTED" else None


def request(a):
    return {
        "@context": dict(CTX),
        "@type": "TransferRequest",
        "counterPartyAddress": DSP,
        "contractId": a["buyerAgreementId"],
        "protocol": PROTO,
        "transferType": "HttpData-PULL",
    }


def _start(t, a, ticket, reconcile_only):
    cur = _mine(t, a, ticket.ended)
    if ticket.existing:
        tid = ticket.identity
        if tid is None:  # pending barrier: POST outcome unknown, never replay
            _need(
                cur is not None, "POST outcome unknown, not listed; refusing to reissue"
            )
            tid = cur
            ticket.bind(tid)
        _need(cur == _uuid(tid, "journal id", True), "journal/listing mismatch")
        return tid
    _need(not reconcile_only, "reconcile_only: no prior record")
    _need(cur is None, "unowned existing transfer")
    ticket.prepare()
    try:
        ack = _m(t, "buyer", "POST", _TP, request(a), expected=(200, 201))
        _need(isinstance(ack, dict) and ack.get("@type") == "IdResponse", "ack shape")
        tid = _uuid(ack.get("@id"), "ack id", True)
    except OfferError:
        raise OfferError(
            "POST outcome unknown; rerun with reconcile_only=True"
        ) from None
    ticket.bind(tid)
    _need(_mine(t, a, ticket.ended) == tid, "listing mismatch after ack")
    return tid


def _run(t, a, journal, reconcile_only, timeout, alone):
    _need(isinstance(a, dict), "agreement")
    for k in (
        "agreementId",
        "buyerAgreementId",
        "buyerNegotiationId",
        "supplierNegotiationId",
        *(() if alone else ("supplierAgreementId",)),
    ):
        _uuid(a[k], f"agreement {k}", True)
    _need(
        isinstance(a["assetId"], str) and a["assetId"].startswith("studio-"), "assetId"
    )
    deadline = time.monotonic() + timeout
    with action(journal, {"operation": "transfer", "agreement": a}) as ticket:
        tid = _start(t, a, ticket, reconcile_only)
        con = _poll(deadline, lambda: _get(t, "buyer", tid))

        def _prov():
            hits = [
                x
                for x in _list(t, "supplier", _TP)
                if (x.get("correlationId") == tid or x.get("assetId") == a["assetId"])
                and _live(x, ticket.ended)
            ]
            if not hits:
                return None
            _need(
                all(x.get("correlationId") == tid for x in hits),
                "foreign supplier transfer on asset",
            )
            pid = _uuid(con.get("correlationId"), "supplier transfer id", True)
            _paired(hits, pid)
            return _get(t, "supplier", pid)

        prov = None if alone else _poll(deadline, _prov)
        if prov is not None:
            _need(
                con["correlationId"] == prov["@id"]
                and prov["correlationId"] == tid
                and prov["@id"] != tid,
                "reciprocal correlation",
            )
            _need(
                con["type"] == "CONSUMER" and prov["type"] == "PROVIDER",
                "transfer types",
            )
            _need(
                con["contractId"] == a["buyerAgreementId"]
                and prov["contractId"] == a["supplierAgreementId"],
                "transfer contractId",
            )
            _need(con["assetId"] == prov["assetId"] == a["assetId"], "transfer asset")
            _need(
                con["transferType"] == prov["transferType"] == "HttpData-PULL",
                "transferType",
            )
        last, con = con, _get(t, "buyer", tid)
        _need(
            con is not None and con["correlationId"] == last["correlationId"],
            "buyer left STARTED",
        )
        es = [
            x
            for x in _list(t, "buyer", "/v3/edrs")
            if isinstance(x, dict)
            and (x.get("assetId") == a["assetId"] or x.get("transferProcessId") == tid)
        ]
        _need(
            len(es) == 1
            and es[0].get("transferProcessId") == tid
            and es[0].get("@id") == tid,
            "edr entry not unique",
        )
        ag = _m(
            t,
            "buyer",
            "GET",
            f"/v3/contractagreements/{_uuid(a['buyerAgreementId'], 'agreement', True)}",
        )
        _need(
            isinstance(ag, dict)
            and ag.get("@id") == a["buyerAgreementId"]
            and ag.get("assetId") == a["assetId"],
            "pinned agreement",
        )
        _need(
            ag.get("contractSigningDate") == a["contractSigningDate"]
            and ag.get("agreementId") == a["agreementId"],
            "contract changed",
        )
        edr = _m(
            t,
            "buyer",
            "GET",
            f"/v3/edrs/{_uuid(tid, 'buyer transfer id', True)}/dataaddress",
        )
        if alone:
            return mine(a, con, es[0], edr)
        return check(a, con, prov, es[0], edr)


def authorize(t, agreement, *, journal, reconcile_only=False, timeout=40, alone=False):
    """Ask for one transfer. `alone`, only the buyer's own connector is used."""
    try:
        return _run(t, agreement, journal, reconcile_only, timeout, alone)
    except OfferError:
        raise
    except Exception:
        raise OfferError("transfer authorization failed") from None


_END = {"STARTED", "TERMINATING", "TERMINATED"}


def _pin(t, role, tid, peer, kind, cid, a):
    r = _m(t, role, "GET", f"{_TP}/{_uuid(tid, f'{role} transfer id', True)}")
    _need(isinstance(r, dict) and r.get("@id") == tid, f"{role} transfer GET")
    _need(
        r.get("type") == kind
        and r.get("correlationId") == peer
        and r.get("assetId") == a["assetId"]
        and r.get("contractId") == cid
        and r.get("transferType") == "HttpData-PULL",
        f"{role} transfer binding",
    )
    s = r.get("state")
    _need(isinstance(s, str) and s in _END, f"{role} transfer state")
    return s


def _edrs(t, a, tid):
    es = [
        x
        for x in _list(t, "buyer", "/v3/edrs")
        if isinstance(x, dict)
        and (
            x.get("assetId") == a["assetId"]
            or x.get("transferProcessId") == tid
            or x.get("@id") == tid
        )
    ]
    for e in es:
        _need(
            e.get("@id") == tid
            and e.get("transferProcessId") == tid
            and e.get("assetId") == a["assetId"]
            and e.get("agreementId") == a["buyerAgreementId"]
            and e.get("contractNegotiationId") == a["buyerNegotiationId"]
            and e.get("providerId") == "supplier",
            "foreign edr entry",
        )
    _need(len(es) <= 1, "duplicate edr entries")
    return bool(es)


def _stop(t, a, tr, timeout):
    _need(isinstance(a, dict) and isinstance(tr, dict), "inputs")
    for k in (
        "agreementId",
        "buyerAgreementId",
        "supplierAgreementId",
        "buyerNegotiationId",
    ):
        _uuid(a.get(k), f"agreement {k}", True)
    _need(
        isinstance(a.get("assetId"), str) and a["assetId"].startswith("studio-"),
        "assetId",
    )
    tid = _uuid(tr.get("transferId"), "transfer id", True)
    sid = _uuid(tr.get("supplierTransferId"), "supplier transfer id", True)
    _need(tid != sid, "distinct transfer ids")
    _need(
        tr.get("agreementId") == a["agreementId"]
        and tr.get("assetId") == a["assetId"]
        and tr.get("transferType") == "HttpData-PULL",
        "transfer/agreement binding",
    )
    deadline = time.monotonic() + timeout

    def buyer():
        return _pin(t, "buyer", tid, sid, "CONSUMER", a["buyerAgreementId"], a)

    def supplier():
        return _pin(t, "supplier", sid, tid, "PROVIDER", a["supplierAgreementId"], a)

    # Verify both live sides before any management write.
    buyer()
    terminated_now = False
    if supplier() == "STARTED":
        body = {
            "@context": dict(CTX),
            "@type": "TerminateTransfer",
            "reason": "offer withdrawn",
        }
        try:
            _m(t, "supplier", "POST", f"{_TP}/{sid}/terminate", body, expected=(204,))
            terminated_now = True
        except OfferError:
            # Uncertain ack: accept only if the EDC already committed it.
            try:
                ss = supplier()
            except OfferError:
                raise OfferError("terminate outcome unknown; rerun") from None
            _need(ss in ("TERMINATING", "TERMINATED"), "terminate not accepted; rerun")

    def both():
        b, s = buyer(), supplier()
        return (b, s) if b == s == "TERMINATED" else None

    _poll(deadline, both)

    removed = False
    if _edrs(t, a, tid):
        try:
            _m(t, "buyer", "DELETE", f"/v3/edrs/{tid}", expected=(204,))
            removed = True
        except OfferError:
            pass  # re-checked below; absence is the only proof
    _need(not _edrs(t, a, tid), "edr entry still present")
    # Final confirmation strictly from EDC terminal states.
    _need(
        buyer() == "TERMINATED" and supplier() == "TERMINATED", "transfer not terminal"
    )
    return {
        "transferId": tid,
        "supplierTransferId": sid,
        "agreementId": a["agreementId"],
        "assetId": a["assetId"],
        "state": "TERMINATED",
        "terminatedNow": terminated_now,
        "edrRemoved": removed,
        "edrPresent": False,
    }


def stop(t, agreement, transfer, *, timeout=40):
    try:
        return _stop(t, agreement, transfer, timeout)
    except OfferError:
        raise
    except Exception:
        raise OfferError("transfer stop failed") from None
