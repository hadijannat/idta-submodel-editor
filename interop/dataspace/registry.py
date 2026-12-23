# SPDX-License-Identifier: MPL-2.0
"""Lab profile: register an AASX studio revision in a Tractus-X DTR 0.10.0.

Lab conventions only. This module makes no claim of standard or Catena-X conformance.

Edc-Bpn values are lab test headers. An isolated verifier injects them, and the
DTR treats them as authentication. This code does not trust a header as
authentication. OWNER writes and reads back. BUYER looks up and reads. DENIED
must neither discover the shell nor read the descriptor (HTTP 404).
The DTR descriptor is an intentional discovery subset. It has no shell endpoints
and no administration, and only BUYER may read studioRevision. The full package
is delivered via EDC, so no data is lost.
"""

import base64
import json
import re
import urllib.parse

BASE = "http://dtr:8080/api/v3"
DSP = "http://supplier:8184/protocol/2025-1"
REV = "studioRevision"
_H = {"Content-Type": "application/json", "Accept": "application/json"}
OWNER = "BPNL000000000001"
BUYER = "BPNL000000000002"
DENIED = "BPNL000000000003"


def _hd(bpn):
    return dict(_H, **{"Edc-Bpn": bpn})


class RegistryError(RuntimeError):
    pass


def _bad(_):
    raise RegistryError("non-strict JSON")


def _load(raw):
    try:
        return json.loads(raw, parse_constant=_bad)
    except ValueError:
        raise RegistryError("invalid JSON") from None


def _dump(obj):
    return json.dumps(obj, allow_nan=False, separators=(",", ":")).encode()


def _b64(i):
    return base64.urlsafe_b64encode(i.encode()).decode().rstrip("=")


def _ep(iface, revision):
    return {
        "interface": iface,
        "protocolInformation": {
            "href": DSP,
            "endpointProtocol": "HTTP",
            "endpointProtocolVersion": ["1.1"],
            "subprotocol": "DSP",
            "subprotocolBody": f"assetId=studio-{revision}",
            "subprotocolBodyEncoding": "plain",
            "securityAttributes": [{"type": "NONE", "key": "NONE", "value": "NONE"}],
        },
    }


def descriptor(env, revision: str) -> dict:
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{64}", revision):
        raise RegistryError("revision must be 64 lowercase hex")
    shells = env.get("assetAdministrationShells") or []
    if len(shells) != 1:
        raise RegistryError("exactly one shell required")
    sh = shells[0]
    ai = sh.get("assetInformation") or {}
    if not sh.get("id") or not ai.get("globalAssetId"):
        raise RegistryError("shell id and globalAssetId required")
    raw_sms = env.get("submodels") or []
    if any(
        not isinstance(s, dict) or not isinstance(s.get("id"), str) or not s["id"]
        for s in raw_sms
    ):
        raise RegistryError("submodel id required")
    sms = {s["id"]: s for s in raw_sms}
    if len(sms) != len(raw_sms):
        raise RegistryError("duplicate source submodel id")
    refs = []
    for r in sh.get("submodels") or []:
        ks = r.get("keys") if isinstance(r, dict) else None
        if (
            not isinstance(ks, list)
            or len(ks) != 1
            or not isinstance(ks[0], dict)
            or ks[0].get("type") != "Submodel"
            or not isinstance(ks[0].get("value"), str)
        ):
            raise RegistryError("malformed submodel reference")
        refs.append(ks[0]["value"])
    if len(set(refs)) != len(refs):
        raise RegistryError("duplicate submodel reference")
    if set(refs) != set(sms):
        raise RegistryError("unmatched or unreferenced submodel")
    if any(
        not isinstance(x, dict) or x.get("externalSubjectId") is not None
        for x in ai.get("specificAssetIds") or []
    ):
        raise RegistryError("input specificAssetIds must not carry externalSubjectId")
    if any(x.get("name") == REV for x in ai.get("specificAssetIds") or []):
        raise RegistryError(f"reserved asset id name in input: {REV}")
    sids = [dict(x) for x in ai.get("specificAssetIds") or []]
    sids.append(
        {
            "name": REV,
            "value": revision,
            "externalSubjectId": {
                "type": "ExternalReference",
                "keys": [{"type": "GlobalReference", "value": BUYER}],
            },
        }
    )
    d = {
        "id": sh["id"],
        "globalAssetId": ai["globalAssetId"],
        "specificAssetIds": sids,
        "submodelDescriptors": [],
    }
    if sh.get("idShort") is not None:
        d["idShort"] = sh["idShort"]
    if ai.get("assetKind"):
        d["assetKind"] = ai["assetKind"]
    for sid in refs:
        sm = sms.get(sid)
        if sm is None:
            raise RegistryError(f"referenced submodel missing: {sid}")
        sd = {"id": sid, "endpoints": [_ep("SUBMODEL-3.0", revision)]}
        for k in ("idShort", "semanticId", "supplementalSemanticIds"):
            if sm.get(k) is not None:
                sd[
                    "supplementalSemanticId" if k == "supplementalSemanticIds" else k
                ] = sm[k]
        d["submodelDescriptors"].append(sd)
    return d


def _rev(d):
    sids = d.get("specificAssetIds") if isinstance(d, dict) else None
    if not isinstance(sids, list) or not all(isinstance(x, dict) for x in sids):
        return None
    s = [x for x in sids if x.get("name") == REV]
    if len(s) != 1:
        return None
    v = s[0].get("value")
    if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v):
        return None
    if _keys(s[0].get("externalSubjectId")) != (
        "ExternalReference",
        [("GlobalReference", BUYER)],
    ):
        return None
    return v


def _valid(w):
    r = _rev(w)
    sds = w.get("submodelDescriptors") if r else None
    if not isinstance(sds, list) or not all(isinstance(s, dict) for s in sds):
        return False
    ids = [s.get("id") for s in sds]
    if not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids):
        return False
    if not isinstance(w.get("id"), str) or not w["id"] or w.get("endpoints"):
        return False
    if any(
        x.get("name") != REV and x.get("externalSubjectId") is not None
        for x in w["specificAssetIds"]
    ):
        return False
    return all(s.get("endpoints") == [_ep("SUBMODEL-3.0", r)] for s in sds)


def _keys(ref):
    if ref is None:
        return None
    ks = ref.get("keys") if isinstance(ref, dict) else None
    if not isinstance(ks, list) or not all(isinstance(k, dict) for k in ks):
        return object()
    return (ref.get("type"), [(k.get("type"), k.get("value")) for k in ks])


def _skeys(refs):
    """Additional semantic ids. The registry returns them in an order of its own."""
    return sorted((_keys(r) for r in refs or []), key=repr)


def _sa(d):
    s = d.get("specificAssetIds")
    if not isinstance(s, list) or not all(isinstance(x, dict) for x in s):
        return None
    out = []
    for x in s:
        k = _keys(x.get("externalSubjectId"))
        if k is not None and not isinstance(k, tuple):
            return None
        if not isinstance(x.get("name"), str) or not isinstance(x.get("value"), str):
            return None
        out.append((x["name"], x["value"], json.dumps(k)))
    if len(set(out)) != len(out) or len({o[0] for o in out}) != len(out):
        return None
    return sorted(out)


def _refs_ok(r):
    return r is None or (
        isinstance(r, list) and all(isinstance(_keys(x), tuple) for x in r)
    )


def _match(got, wanted, owner=True):
    if not isinstance(got, dict) or not isinstance(wanted, dict):
        return False
    if not _valid(got) or not _valid(wanted):
        return False
    if got.get("endpoints", []) != [] or wanted.get("endpoints", []) != []:
        return False
    if got.get("id") != wanted["id"] or got.get("globalAssetId") != wanted.get(
        "globalAssetId"
    ):
        return False
    gsa, wsa = _sa(got), _sa(wanted)
    if gsa is None or wsa is None:
        return False
    if not owner:
        wsa = [w for w in wsa if w[0] == REV]
    elif got.get("idShort") != wanted.get("idShort") or got.get(
        "assetKind"
    ) != wanted.get("assetKind"):
        return False
    if gsa != wsa:
        return False
    if _rev(wanted) is None or _rev(got) != _rev(wanted):
        return False
    gsl, wsl = got["submodelDescriptors"], wanted["submodelDescriptors"]
    if len(gsl) != len(wsl):
        return False
    gs = {s["id"]: s for s in gsl}
    for ws in wsl:
        g = gs.get(ws["id"])
        if g is None:
            return False
        if any(
            s.get("administration") is not None or s.get(k) not in (None, [])
            for s in (g, ws)
            for k in ("description", "displayName")
        ):
            return False
        if owner and g.get("idShort") != ws.get("idShort"):
            return False
        for k in ("semanticId",):
            gk, wk = _keys(g.get(k)), _keys(ws.get(k))
            if (gk is not None and not isinstance(gk, tuple)) or gk != wk:
                return False
        gr, wr = g.get("supplementalSemanticId"), ws.get("supplementalSemanticId")
        if not _refs_ok(gr) or not _refs_ok(wr) or _skeys(gr) != _skeys(wr):
            return False
        if g.get("endpoints") != ws.get("endpoints") or not g.get("endpoints"):
            return False
    return set(gs) == {s["id"] for s in wsl}


def _get(t, sid, bpn):
    st, _, raw = t.request(
        "GET", f"{BASE}/shell-descriptors/{_b64(sid)}", b"", _hd(bpn)
    )
    if st == 404:
        return None
    if st != 200:
        raise RegistryError(f"GET descriptor -> HTTP {st}")
    return _load(raw)


def register(t, wanted, former=(), by=BUYER):
    """Create our entry, or replace the one of a `former` revision of this product.

    The registry has one entry per shell. It replaces it in one step, so a buyer sees
    either the old entry or the new one. The last look is made `by` a participant: a
    supplier alone can only look as itself.
    """
    if not _valid(wanted) or not _match(wanted, wanted):
        raise RegistryError("invalid revision binding")
    cur = _get(t, wanted["id"], OWNER)
    if not _match(cur, wanted):  # unless an earlier attempt did it
        if cur is not None:
            if not any(_match(cur, f) for f in former):
                raise RegistryError(
                    "conflicting descriptor exists; refusing to replace"
                )
            url = f"{BASE}/shell-descriptors/{_b64(wanted['id'])}"
            st, _, _ = t.request("PUT", url, _dump(wanted), _hd(OWNER))
            if st != 204:
                raise RegistryError(f"PUT descriptor -> HTTP {st}")
        else:
            url = f"{BASE}/shell-descriptors"
            st, _, _ = t.request("POST", url, _dump(wanted), _hd(OWNER))
            if st != 201:
                raise RegistryError(f"POST descriptor -> HTTP {st}")
        cur = _get(t, wanted["id"], OWNER)
        if not _match(cur, wanted):
            raise RegistryError("read-back verification failed")
    if any(_lookup(t, _rev(f), by) for f in former):
        raise RegistryError("lookup still returns the replaced revision")
    return cur


def _lookup(t, rev, bpn):
    if rev is None:
        raise RegistryError("invalid revision binding")
    ids, cur = [], None
    for _ in range(100):
        q = "" if cur is None else "?cursor=" + urllib.parse.quote(cur, safe="")
        st, _, raw = t.request(
            "POST",
            f"{BASE}/lookup/shellsByAssetLink{q}",
            _dump([{"name": REV, "value": rev}]),
            _hd(bpn),
        )
        if st != 200:
            raise RegistryError(f"lookup -> HTTP {st}")
        res = _load(raw)
        page = res.get("result") if isinstance(res, dict) else None
        if not isinstance(page, list) or not all(isinstance(i, str) for i in page):
            raise RegistryError("lookup returned malformed result")
        ids += page
        pm = res.get("paging_metadata") or {}
        if not isinstance(pm, dict):
            raise RegistryError("lookup returned malformed paging")
        cur = pm.get("cursor")
        if cur is None:
            return ids
        if not isinstance(cur, str) or not cur:
            raise RegistryError("lookup returned malformed cursor")
    raise RegistryError("lookup pagination did not terminate")


def discover(t, wanted):
    ids = _lookup(t, _rev(wanted), BUYER)
    if ids != [wanted["id"]]:
        raise RegistryError("lookup did not return exactly the expected shell")
    got = _get(t, wanted["id"], BUYER)
    if not _match(got, wanted, owner=False):
        raise RegistryError("discovered descriptor mismatch")
    return got


def seen(t, shell):
    """The entry of a shell as the buyer sees it, and the revision it names."""
    got = _get(t, shell, BUYER)
    if got is None:
        return None, None
    if not _valid(got) or got["id"] != shell:
        raise RegistryError("malformed entry")
    if _lookup(t, _rev(got), BUYER) != [shell]:
        raise RegistryError("lookup did not return exactly the expected shell")
    return got, _rev(got)


def verify_denied(t, wanted):
    ids = _lookup(t, _rev(wanted), DENIED)
    if ids:
        raise RegistryError("DENIED lookup returned shells")
    if _get(t, wanted["id"], DENIED) is not None:
        raise RegistryError("DENIED could read descriptor")
    return True


def withdraw(t, wanted, by=BUYER):
    cur = _get(t, wanted["id"], OWNER)
    if cur is None:
        return False
    if not _match(cur, wanted):
        raise RegistryError("identity mismatch; refusing to delete")
    st, _, _ = t.request(
        "DELETE", f"{BASE}/shell-descriptors/{_b64(wanted['id'])}", b"", _hd(OWNER)
    )
    if st != 204:
        raise RegistryError(f"DELETE -> HTTP {st}")
    if _get(t, wanted["id"], OWNER) is not None:
        raise RegistryError("descriptor still present after delete")
    if _lookup(t, _rev(wanted), by):
        raise RegistryError("lookup still returns shells after delete")
    return True
