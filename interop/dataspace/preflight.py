# SPDX-License-Identifier: MPL-2.0
"""Preflight checks for the EDC lab. Never prints or returns key material."""

import json
import time
from transport import Transport, TransportError

ROLES = ("supplier", "buyer", "denied")
DSP = "http://supplier:8184/protocol/2025-1"
CTX = {
    "@vocab": "https://w3id.org/edc/v0.0.1/ns/",
    "odrl": "http://www.w3.org/ns/odrl/2/",
}
QUERY = {"@context": CTX, "@type": "QuerySpec"}
CAT_REQ = {
    "@context": CTX,
    "@type": "CatalogRequest",
    "counterPartyId": "supplier",
    "counterPartyAddress": DSP,
    "protocol": "dataspace-protocol-http:2025-1",
}


class PreflightError(RuntimeError):
    pass


def _need(cond, msg):
    if not cond:
        raise PreflightError(msg)


def _healthy(t, role):
    try:
        s, _, raw = t.request("GET", f"http://{role}:8181/api/check/health")
        return s == 200 and json.loads(raw).get("isSystemHealthy") is True
    except (TransportError, ValueError, AttributeError):
        return False


def _first(d, *keys):
    for k in keys:
        if k in d:
            return d[k]
    return None


def verify(t: Transport, fresh=True) -> dict:
    """Whether the connectors answer, and only those who may ask.

    `fresh` also demands that nothing was made on them yet.
    """
    summary = {}
    deadline = time.monotonic() + 70
    pending = set(ROLES)
    while pending and time.monotonic() < deadline:
        pending = {r for r in pending if not _healthy(t, r)}
        if pending:
            time.sleep(2)
    _need(not pending, f"not ready: {sorted(pending)}")
    summary["health"] = {r: True for r in ROLES}

    body = json.dumps(QUERY).encode()
    auth = {}
    for i, role in enumerate(ROLES):
        url = f"http://{role}:8188/management/v3/assets/request"
        base = {"Content-Type": "application/json"}
        s, _, _ = t.request("POST", url, body, base)
        _need(s in (401, 403), f"{role}: unauthenticated management -> {s}")
        other = ROLES[(i + 1) % len(ROLES)]
        wrong = dict(base, **{"X-Api-Key": t._key(other)})
        s, _, _ = t.request("POST", url, body, wrong)
        del wrong
        _need(s in (401, 403), f"{role}: foreign key accepted -> {s}")
        assets = t.management(role, "POST", "/v3/assets/request", QUERY)
        _need(isinstance(assets, list), f"{role}: assets")
        _need(not (fresh and assets), f"{role}: asset store not fresh")
        auth[role] = {"unauth": "rejected", "wrong_key": "rejected"}
        auth[role]["assets"] = len(assets)
    summary["management_auth"] = auth

    cats = {}
    for buyer in ("buyer", "denied"):
        cat = t.management(
            buyer, "POST", "/v3/catalog/request", CAT_REQ, expected=(200,)
        )
        _need(isinstance(cat, dict), f"{buyer}: catalog not an object")
        typ = cat.get("@type")
        _need(typ in ("Catalog", "dcat:Catalog"), f"{buyer}: not a genuine catalog")
        pid = _first(cat, "participantId", "dspace:participantId")
        _need(pid == "supplier", f"{buyer}: wrong participantId")
        ds = _first(cat, "dataset", "dcat:dataset")
        ds = [ds] if isinstance(ds, dict) and ds else ds or []
        _need(not (fresh and ds), f"{buyer}: catalog not empty")
        cats[buyer] = {"status": 200, "participantId": "supplier"}
        cats[buyer]["datasets"] = len(ds)
    summary["catalog"] = cats

    dsp = json.dumps(
        {
            "@context": ["https://w3id.org/dspace/2025/1/context.jsonld"],
            "@type": "CatalogRequest",
        }
    ).encode()
    s, _, _ = t.request(
        "POST", f"{DSP}/catalog/request", dsp, {"Content-Type": "application/json"}
    )
    _need(s in (401, 403), f"unauthenticated DSP catalog -> {s}")
    summary["dsp_unauth"] = s

    s, _, _ = t.request("GET", "http://supplier:8185/public")
    _need(s == 401, f"public without bearer -> {s}")
    summary["public_unauth"] = s

    summary["ok"] = True
    return summary
