# SPDX-License-Identifier: MPL-2.0
"""Verify a finalized buyer/supplier contract negotiation and its agreements."""

import uuid
import time
from journal import action
from transport import TransportError
import offers
from offers import OfferError, _need
from preflight import CTX, DSP, QUERY

PROTO = "dataspace-protocol-http:2025-1"
PAIR = "buyer", "supplier"
BUYER_DSP = "http://buyer:8184/protocol/2025-1"
_NEG_KEYS = {
    "@type",
    "@id",
    "type",
    "protocol",
    "profile",
    "state",
    "counterPartyId",
    "counterPartyAddress",
    "callbackAddresses",
    "createdAt",
    "assetId",
    "contractAgreementId",
    "correlationId",
}
_AGR_KEYS = {
    "@type",
    "@id",
    "assetId",
    "agreementId",
    "policy",
    "contractSigningDate",
    "consumerId",
    "providerId",
    "claims",
}


def _uuid(s, msg, v4=False):
    try:
        u = uuid.UUID(s)
        ok = str(u) == s and (not v4 or u.version == 4)
    except (ValueError, TypeError, AttributeError):
        ok = False
    _need(ok, msg)
    return s


def _int(v, lo, hi, msg):
    _need(type(v) is int and lo <= v < hi, msg)
    return v


def _until(policy):
    """The end of access an offer names, if any. The offer is compared as a whole later."""
    try:
        (rule,) = policy["permission"]
        end = [x["rightOperand"] for x in rule["constraint"][1:]]
    except (TypeError, KeyError, ValueError):
        raise OfferError("offer policy") from None
    return end[0] if end else None


def _offer(offer):
    _need(
        isinstance(offer, dict)
        and set(offer) == {"offerId", "assetId", "policy", "participantId", "endpoint"},
        "offer keys",
    )
    a, p, oid = offer["assetId"], offer["policy"], offer["offerId"]
    _need(
        offer["participantId"] == "supplier" and offer["endpoint"] == DSP,
        "counterparty",
    )
    _need(
        isinstance(a, str)
        and a.startswith("studio-")
        and offers._HEX.fullmatch(a[7:]) is not None,
        "assetId",
    )
    offers._offer_id(oid, "offer-" + a[7:], a)
    until = _until(p)
    rule = offers.offered(until)
    _need(p == {"@id": oid, "@type": "Offer", "permission": rule}, "offer policy")
    return a, oid, until


def _neg(d, side, asset):
    d = offers._context(d, "resource")
    _need(set(d) == _NEG_KEYS, f"{side} negotiation keys")
    consumer = side == "consumer"
    _need(d["@type"] == "edc:ContractNegotiation", f"{side} @type")
    _need(d["type"] == ("CONSUMER" if consumer else "PROVIDER"), f"{side} type")
    _need(d["protocol"] == PROTO and d["profile"] == PROTO, f"{side} protocol/profile")
    _need(d["state"] == "FINALIZED", f"{side} state")
    _need(
        d["counterPartyId"] == ("supplier" if consumer else "buyer")
        and d["counterPartyAddress"] == (DSP if consumer else BUYER_DSP),
        f"{side} counterparty",
    )
    _need(d["callbackAddresses"] == [], f"{side} callbacks")
    _int(d["createdAt"], 10**12, 10**14, f"{side} createdAt (ms)")
    _need(d["assetId"] == asset, f"{side} assetId")
    for k in ("@id", "contractAgreementId", "correlationId"):
        _uuid(d[k], f"{side} {k}", True)
    return d


def _agr(d, side, want_id, asset, buyer_id, supplier_id, until):
    d = offers._context(d, "resource")
    _need(set(d) == _AGR_KEYS, f"{side} agreement keys")
    _need(
        d["@type"] == "ContractAgreement" and d["@id"] == want_id,
        f"{side} agreement @id",
    )
    _need(d["assetId"] == asset, f"{side} agreement assetId")
    _uuid(d["agreementId"], f"{side} agreementId", True)
    _int(d["contractSigningDate"], 10**9, 10**11, f"{side} contractSigningDate (s)")
    _need(
        d["consumerId"] == buyer_id
        and d["providerId"] == supplier_id
        and d["claims"] == {},
        f"{side} participants/claims",
    )
    p = d["policy"]
    _need(isinstance(p, dict) and "@id" in p, f"{side} policy")
    _uuid(p["@id"], f"{side} policy @id", v4=True)
    n = {k: v for k, v in p.items() if k != "@id"}
    _need(
        set(n)
        == {
            "@type",
            "odrl:permission",
            "odrl:prohibition",
            "odrl:obligation",
            "odrl:assignee",
            "odrl:assigner",
            "odrl:target",
        },
        f"{side} policy keys",
    )
    _need(
        offers._one(n["odrl:permission"], f"{side} permission")
        == offers.permission(until),
        f"{side} permission",
    )
    n["odrl:permission"] = offers._one(n["odrl:permission"], "permission")
    _need(
        n["@type"] == "odrl:Agreement"
        and n["odrl:prohibition"] == []
        and n["odrl:obligation"] == [],
        f"{side} policy type/duties",
    )
    _need(
        n["odrl:assignee"] == "buyer"
        and n["odrl:assigner"] == "supplier"
        and n["odrl:target"] == {"@id": asset},
        f"{side} assignee/target",
    )
    return dict(d, policy=n)


def _verify(
    offer,
    consumer,
    provider,
    buyer_by_id,
    supplier_by_id,
    buyer_by_neg,
    supplier_by_neg,
):
    asset, oid, until = _offer(offer)
    c = _neg(consumer, "consumer", asset)
    p = _neg(provider, "provider", asset)
    _need(
        c["correlationId"] == p["@id"] and p["correlationId"] == c["@id"],
        "reciprocal correlation",
    )
    _need(c["@id"] != p["@id"], "negotiation ids must differ")
    _need(
        c["contractAgreementId"] != p["contractAgreementId"],
        "local agreement ids must differ",
    )
    ba = _agr(
        buyer_by_id,
        "buyerById",
        c["contractAgreementId"],
        asset,
        "buyer",
        "supplier",
        until,
    )
    bn = _agr(
        buyer_by_neg,
        "buyerByNeg",
        c["contractAgreementId"],
        asset,
        "buyer",
        "supplier",
        until,
    )
    sa = _agr(
        supplier_by_id,
        "supplierById",
        p["contractAgreementId"],
        asset,
        "buyer",
        "supplier",
        until,
    )
    sn = _agr(
        supplier_by_neg,
        "supplierByNeg",
        p["contractAgreementId"],
        asset,
        "buyer",
        "supplier",
        until,
    )
    _need(ba == bn, "buyer agreement reads differ")
    _need(sa == sn, "supplier agreement reads differ")
    _need(ba["agreementId"] == sa["agreementId"], "shared agreementId")
    _need(ba["contractSigningDate"] == sa["contractSigningDate"], "signing date")
    _need(ba["policy"] == sa["policy"], "policy mismatch across sides")
    sig = ba["contractSigningDate"]
    first = min(c["createdAt"], p["createdAt"])
    _need(
        max(c["createdAt"], p["createdAt"]) // 1000 - 1 <= sig <= first // 1000 + 3600,
        "signing date vs createdAt",
    )
    return {
        "agreementId": ba["agreementId"],
        "buyerAgreementId": c["contractAgreementId"],
        "supplierAgreementId": p["contractAgreementId"],
        "buyerNegotiationId": c["@id"],
        "supplierNegotiationId": p["@id"],
        "assetId": asset,
        "offerId": oid,
        "contractSigningDate": sig,
        "policy": ba["policy"],
    }


def verify(
    offer,
    consumer,
    provider,
    buyer_by_id,
    supplier_by_id,
    buyer_by_neg,
    supplier_by_neg,
) -> dict:
    try:
        return _verify(
            offer,
            consumer,
            provider,
            buyer_by_id,
            supplier_by_id,
            buyer_by_neg,
            supplier_by_neg,
        )
    except OfferError:
        raise
    except (TypeError, KeyError, AttributeError, ValueError, RecursionError):
        raise OfferError("invalid negotiation or agreement") from None


# How far the clocks of two companies may differ.
SKEW = 30


def own(side, asset, until, item, by_id, by_neg) -> dict:
    """What one company can prove about an agreement with its own connector alone.

    The signing date comes from the supplier's clock and `createdAt` from its own.
    The partner's id of the agreement stays unknown.
    """
    try:
        d = _neg(item, "consumer" if side == "buyer" else "provider", asset)
        one, two = (
            _agr(x, f"{side}{how}", d["contractAgreementId"], asset, *PAIR, until)
            for x, how in ((by_id, "ById"), (by_neg, "ByNeg"))
        )
        _need(one == two, f"{side} agreement reads differ")
        signed, made = one["contractSigningDate"], d["createdAt"] // 1000
        _need(made - SKEW <= signed <= made + 3600, "signing date vs createdAt")
        _need(d["@id"] != d["correlationId"], "negotiation ids must differ")
        ids = d["@id"], d["correlationId"]
        buyers, suppliers = ids if side == "buyer" else reversed(ids)
        return {
            "agreementId": one["agreementId"],
            f"{side}AgreementId": d["contractAgreementId"],
            "buyerNegotiationId": buyers,
            "supplierNegotiationId": suppliers,
            "assetId": asset,
            "contractSigningDate": signed,
            "policy": one["policy"],
        }
    except OfferError:
        raise
    except (TypeError, KeyError, AttributeError, ValueError, RecursionError):
        raise OfferError("invalid negotiation or agreement") from None


def request(offer):
    a, oid, until = _offer(offer)
    rule = offers.permission(until)
    limits = rule["odrl:constraint"]
    if until is None:
        rule["odrl:constraint"] = [limits]
    return {
        "@context": dict(CTX),
        "@type": "ContractRequest",
        "counterPartyAddress": DSP,
        "protocol": "dataspace-protocol-http:2025-1",
        "policy": {
            "@id": oid,
            "@type": "odrl:Offer",
            "odrl:assigner": {"@id": "supplier"},
            "odrl:target": {"@id": a},
            "odrl:permission": [rule],
            "odrl:prohibition": [],
            "odrl:obligation": [],
        },
    }


# ponytail: one query, so one consistent view. Filter by asset when a connector holds more.
_PAGE = 1000
_NEG = "/v3/contractnegotiations"
_AGR = "/v3/contractagreements"


def _m(t, role, method, path, data=None, expected=(200,)):
    try:
        return t.management(role, method, path, data, expected=expected)
    except TransportError:
        raise OfferError(f"{method} {role} {path.split('/')[2]} failed") from None


def _list(t, role, kind=_NEG):
    q = dict(QUERY, offset=0, limit=_PAGE)
    r = _m(t, role, "POST", f"{kind}/request", q)
    _need(isinstance(r, list) and len(r) < _PAGE, "query unbounded or not a list")
    _need(
        all(isinstance(x, dict) and isinstance(x.get("@id"), str) for x in r),
        "query items",
    )
    return r


def _get(t, role, nid):
    r = _m(t, role, "GET", f"{_NEG}/{nid}")
    _need(isinstance(r, dict) and r.get("@id") == nid, "negotiation GET")
    return r


def _poll(deadline, fn):
    while True:
        r = fn()
        if r is not None:
            return r
        _need(time.monotonic() < deadline, "timeout")
        time.sleep(1)


_STATES = frozenset(
    {
        "INITIAL",
        "REQUESTING",
        "REQUESTED",
        "OFFERING",
        "OFFERED",
        "ACCEPTING",
        "ACCEPTED",
        "AGREEING",
        "AGREED",
        "VERIFYING",
        "VERIFIED",
        "FINALIZING",
        "FINALIZED",
        "TERMINATING",
        "TERMINATED",
    }
)
_DENIED_KEYS = {
    "@type",
    "@id",
    "type",
    "protocol",
    "profile",
    "state",
    "counterPartyId",
    "counterPartyAddress",
    "callbackAddresses",
    "createdAt",
    "assetId",
}


# No connector accepts a request to end these. An agreement that only one side finished
# stays FINALIZED there and is not used.
OVER = ("TERMINATED", "FINALIZED", "COMPLETED")


def _live(x, ended):
    """False for an earlier attempt that is known to have ended, and has."""
    if x.get("@id") not in ended and x.get("correlationId") not in ended:
        return True
    _need(x.get("state") in OVER, "ended attempt is live again")
    return False


def _paired(hits, pid):
    """The one supplier item the buyer names, among all that answer its request.

    The buyer's connector sends a request again when it gets no answer, and the
    supplier's can start one item for each copy. The others must have ended.
    """
    pair = [x for x in hits if x["@id"] == pid]
    _need(len(pair) == 1, "supplier item not correlated")
    _need(
        all(x is pair[0] or x.get("state") in OVER for x in hits),
        "duplicate supplier item still open",
    )


def end(t, role, path, items):
    """Ask one connector to end these. Only a later read can prove it."""
    kind = "TerminateNegotiation" if path == _NEG else "TerminateTransfer"
    for x in items:
        if str(x.get("state")).startswith("TERMINATING"):
            continue
        body = {"@context": dict(CTX), "@type": kind, "@id": x["@id"]}
        body["reason"] = "ended"
        ident = _uuid(x["@id"], "item id", True)
        try:
            _m(t, role, "POST", f"{path}/{ident}/terminate", body, (204,))
        except OfferError:
            pass  # a lost reply, or it ended by itself


def _consumer(t, role, asset, ended=frozenset()):
    hits = []
    for x in _list(t, role):
        if x.get("assetId") != asset or not _live(x, ended):
            continue
        _need(
            x.get("type") == "CONSUMER" and x.get("protocol") == PROTO,
            "foreign negotiation on asset",
        )
        hits.append(x)
    _need(len(hits) <= 1, "duplicate consumer negotiations")
    if not hits:
        return None
    return _get(t, role, _uuid(hits[0]["@id"], "listed negotiation id", True))


def _settle(t, role, nid, deadline):
    def f():
        n = _get(t, role, _uuid(nid, "negotiation id", True))
        s = n.get("state")
        _need(isinstance(s, str) and s in _STATES, "unknown negotiation state")
        return n if s in ("FINALIZED", "TERMINATED") else None

    return _poll(deadline, f)


def _start(t, role, offer, ticket, reconcile_only):
    a = offer["assetId"]
    cur = _consumer(t, role, a, ticket.ended)
    if ticket.existing:
        nid = ticket.identity
        if nid is None:  # prepared, ack unknown: reconcile via query only
            _need(
                cur is not None, "POST outcome unknown, not listed; refusing to reissue"
            )
            nid = cur["@id"]
            ticket.bind(nid)
        _need(
            cur is not None and cur["@id"] == _uuid(nid, "journal id", True),
            "journal/listing mismatch",
        )
        return nid
    _need(not reconcile_only, "reconcile_only: no prior record")
    _need(cur is None, "unowned existing negotiation")
    body = request(offer)
    _need(isinstance(body, dict), "request body")
    ticket.prepare()
    try:
        ack = _m(t, role, "POST", _NEG, body)
        _need(isinstance(ack, dict) and ack.get("@type") == "IdResponse", "ack shape")
        nid = _uuid(ack.get("@id"), "ack id", True)
    except OfferError:
        raise OfferError(
            "POST outcome unknown; rerun with reconcile_only=True"
        ) from None
    ticket.bind(nid)
    cur = _consumer(t, role, a, ticket.ended)
    _need(cur is not None and cur["@id"] == nid, "listing mismatch after ack")
    return nid


def reads(t, role, neg):
    """The agreement of one item, read in both ways the connector offers."""
    aid = _uuid(neg.get("contractAgreementId"), f"{role} agreement id", True)
    by_id = _m(t, role, "GET", f"{_AGR}/{aid}")
    by_neg = _m(t, role, "GET", f"{_NEG}/{neg['@id']}/agreement")
    _need(isinstance(by_id, dict) and by_id.get("@id") == aid, "agreement by id")
    _need(
        isinstance(by_neg, dict) and by_neg.get("@id") == aid,
        "agreement by negotiation",
    )
    return by_id, by_neg


def negotiate(t, offer, *, journal, timeout=40, reconcile_only=False, alone=False):
    """Ask for this offer once. `alone`, only the buyer's own connector is used.

    Otherwise both sides are compared, which only the lab can do.
    """
    asset, oid, until = _offer(offer)
    deadline = time.monotonic() + timeout
    with action(journal, {"operation": "negotiate", "offer": offer}) as ticket:
        nid = _start(t, "buyer", offer, ticket, reconcile_only)
        con = _settle(t, "buyer", nid, deadline)
        _need(con["state"] == "FINALIZED", "negotiation TERMINATED; not reissuing")
        if alone:
            mine = own("buyer", asset, until, con, *reads(t, "buyer", con))
            return dict(mine, offerId=oid)

        def _prov():
            hits = [x for x in _list(t, "supplier") if x.get("correlationId") == nid]
            if not hits:
                return None
            pid = _uuid(con.get("correlationId"), "correlation", True)
            _paired(hits, pid)
            p = _get(t, "supplier", pid)
            _need(
                p.get("type") == "PROVIDER"
                and p.get("protocol") == PROTO
                and p.get("correlationId") == nid,
                "provider negotiation shape",
            )
            return pid

        pid = _poll(deadline, _prov)
        prov = _settle(t, "supplier", pid, deadline)
        _need(prov["state"] == "FINALIZED", "provider negotiation not FINALIZED")
        con = _settle(t, "buyer", nid, deadline)

        b_id, b_neg = reads(t, "buyer", con)
        s_id, s_neg = reads(t, "supplier", prov)
        return verify(
            offer,
            con,
            prov,
            buyer_by_id=b_id,
            supplier_by_id=s_id,
            buyer_by_neg=b_neg,
            supplier_by_neg=s_neg,
        )


def reject_known(t, offer, *, timeout=40):
    deadline = time.monotonic() + timeout
    before = {
        r: {x["@id"] for x in _list(t, r, _AGR)}
        for r in ("denied", "supplier", "buyer")
    }
    body = request(offer)
    _need(isinstance(body, dict), "request body")
    ack = _m(t, "denied", "POST", _NEG, body)
    _need(isinstance(ack, dict) and ack.get("@type") == "IdResponse", "ack shape")
    nid = _uuid(ack.get("@id"), "ack id", True)
    n = _settle(t, "denied", nid, deadline)
    _need(
        n.get("type") == "CONSUMER" and n.get("protocol") == PROTO,
        "denied role/protocol",
    )
    _need(n.get("assetId") == offer["assetId"], "denied asset")
    _need(
        n.get("counterPartyAddress") == offer["endpoint"]
        and n.get("counterPartyId") == offer["participantId"],
        "denied endpoint",
    )
    _need(n["state"] == "TERMINATED", "expected TERMINATED")
    err = n.get("errorDetail")
    _need(
        isinstance(err, str)
        and "code=400" in err
        and "Contract offer is not valid: Pre-validator failed:" in err,
        "errorDetail",
    )
    _need(
        set(offers._context(n, "resource")) == _DENIED_KEYS | {"errorDetail"},
        "unexpected denied fields",
    )
    _need(
        n["profile"] == PROTO and n["callbackAddresses"] == [],
        "denied profile/callbacks",
    )
    after = {
        r: {x["@id"] for x in _list(t, r, _AGR)}
        for r in ("denied", "supplier", "buyer")
    }
    _need(after == before, "agreement records created by denied negotiation")
    _need(not after["denied"], "denied has agreements")
    return {"state": n["state"], "negotiationId": nid, "agreements": 0}
