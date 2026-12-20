# SPDX-License-Identifier: MPL-2.0
import hashlib
import hmac

import delivery
from agreements import _uuid
from offers import OfferError, _context, _need

HTTP = "https://w3id.org/idsa/v4.1/HTTP"
_TP = {
    "@id",
    "@type",
    "state",
    "stateTimestamp",
    "type",
    "callbackAddresses",
    "correlationId",
    "assetId",
    "contractId",
    "transferType",
    "dataDestination",
    "dataplaneMetadata",
}
_DA = {"@type", "type", "endpoint", "authType", "endpointType", "authorization"}
_EN = {
    "@id",
    "@type",
    "providerId",
    "assetId",
    "agreementId",
    "transferProcessId",
    "createdAt",
    "contractNegotiationId",
}


class Secret:
    __slots__ = ("_v",)

    def __init__(self, v):
        self._v = v

    def __repr__(self):
        return "<redacted EDR>"

    __str__ = __repr__

    def reveal(self):
        return self._v


def _ms(v, floor):
    _need(type(v) is int and 10**12 <= v < 10**14 and v >= floor, "timestamp")
    return v


def _addr(d):
    _need(isinstance(d, dict) and set(d) == _DA, "address keys")
    _need(
        d["@type"] == "edc:DataAddress"
        and d["type"] == HTTP
        and d["endpointType"] == HTTP
        and d["authType"] == "bearer"
        and d["endpoint"] == delivery.AUD,
        "address",
    )
    tok = d["authorization"]
    _need(
        isinstance(tok, str)
        and 16 <= len(tok) <= 8192
        and delivery._JWT.fullmatch(tok) is not None,
        "token shape",
    )
    return tok


def _proc(p, kind, cid, a, floor):
    _need(isinstance(p, dict), "process")
    p = _context(p, "resource")
    _need(set(p) == _TP, "process keys")
    _uuid(p["@id"], "process id", True)
    _uuid(p["correlationId"], "correlation id", True)
    _need(
        p["@type"] == "edc:TransferProcess"
        and p["type"] == kind
        and p["state"] == "STARTED"
        and p["callbackAddresses"] == []
        and p["transferType"] == "HttpData-PULL"
        and p["dataplaneMetadata"] == {"@type": "DataplaneMetadata"},
        "process",
    )
    _need(p["contractId"] == cid and p["assetId"] == a["assetId"], "agreement link")
    _ms(p["stateTimestamp"], floor)
    return p, _addr(p["dataDestination"])


def check(agreement, consumer, provider, entry, edr):
    a = agreement
    _need(isinstance(a, dict), "agreement")
    for k in (
        "agreementId",
        "buyerAgreementId",
        "supplierAgreementId",
        "buyerNegotiationId",
        "supplierNegotiationId",
    ):
        _uuid(a.get(k), "agreement ids", True)
    _need(
        isinstance(a.get("assetId"), str)
        and type(a.get("contractSigningDate")) is int
        and a["contractSigningDate"] > 0,
        "agreement",
    )
    floor = a["contractSigningDate"] * 1000
    c, ct = _proc(consumer, "CONSUMER", a["buyerAgreementId"], a, floor)
    p, pt = _proc(provider, "PROVIDER", a["supplierAgreementId"], a, floor)
    _need(
        c["correlationId"] == p["@id"]
        and p["correlationId"] == c["@id"]
        and c["@id"] != p["@id"],
        "process link",
    )
    _need(isinstance(entry, dict), "entry")
    e = _context(entry, "resource")
    _need(set(e) == _EN, "entry keys")
    _need(
        e["@type"] == "EndpointDataReferenceEntry"
        and e["providerId"] == "supplier"
        and e["@id"] == c["@id"]
        and e["transferProcessId"] == c["@id"]
        and e["assetId"] == a["assetId"]
        and e["agreementId"] == a["buyerAgreementId"]
        and e["contractNegotiationId"] == a["buyerNegotiationId"],
        "entry",
    )
    _ms(e["createdAt"], c["stateTimestamp"])
    _need(isinstance(edr, dict), "edr")
    tok = _addr(_context(edr, "resource"))
    _need(
        hmac.compare_digest(tok.encode(), ct.encode())
        and hmac.compare_digest(tok.encode(), pt.encode()),
        "token mismatch",
    )
    summary = {
        "transferId": c["@id"],
        "supplierTransferId": p["@id"],
        "agreementId": a["agreementId"],
        "assetId": a["assetId"],
        "transferType": "HttpData-PULL",
        "startedAt": max(c["stateTimestamp"], p["stateTimestamp"]),
    }
    return summary, Secret(tok)


def _headers(h):
    items = h.items() if hasattr(h, "items") else h
    out = {}
    try:
        for k, v in items:
            _need(isinstance(k, str) and isinstance(v, str), "headers")
            k = k.lower()
            _need(k not in out, "duplicate header")
            out[k] = v
    except OfferError:
        raise
    except Exception:
        raise OfferError("headers") from None
    return out


def receive(t, keys, token, revision, product, size):
    _need(isinstance(token, Secret), "token")
    _need(type(size) is int and 0 < size <= delivery.MAX, "size")
    try:
        pr = delivery.proof(keys, token.reveal(), revision, product)
        status, h, body = delivery.fetch(t, token.reveal(), pr)
    except Exception:
        raise OfferError("delivery failed") from None
    _need(status == 200, "status")
    hd = _headers(h)
    _need(
        hd.get("content-type") == "application/octet-stream"
        and hd.get("cache-control") == "no-store"
        and hd.get("x-content-type-options") == "nosniff",
        "headers",
    )
    _need(
        "transfer-encoding" not in hd
        and "content-encoding" not in hd
        and "content-range" not in hd,
        "transfer-encoding",
    )
    cl = hd.get("content-length")
    _need(
        isinstance(cl, str) and cl.isascii() and cl.isdigit() and cl == str(size),
        "content-length",
    )
    _need(isinstance(body, bytes) and len(body) == size, "size")
    _need(hmac.compare_digest(hashlib.sha256(body).hexdigest(), product), "digest")
    return body, {"sha256": product, "size": size}
