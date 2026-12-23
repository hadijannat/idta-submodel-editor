# SPDX-License-Identifier: MPL-2.0
"""Reconcile and verify one buyer-restricted EDC 0.18.2 offer among others."""

import re
import base64
import binascii
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from preflight import CTX, DSP, CAT_REQ
from transport import TransportError, strict_loads

_HEX = re.compile(r"[0-9a-f]{64}")
_TIME = re.compile(r"[0-9]{4}(-[0-9]{2}){2}T[0-9]{2}(:[0-9]{2}){2}Z", re.ASCII)
# Without a limit the connector lists 50 offers and does not say that there are more.
_PAGE = 1000


class OfferError(ValueError):
    pass


def _need(cond, msg):
    if not cond:
        raise OfferError(msg)


def ends(until) -> int:
    """The seconds of an exact UTC time such as 2027-01-31T12:00:00Z."""
    _need(isinstance(until, str) and _TIME.fullmatch(until), "end of access")
    try:
        at = datetime.strptime(until, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise OfferError("end of access") from None
    return int(at.replace(tzinfo=timezone.utc).timestamp())


def specifications(revision: str, product: str, until: str | None = None) -> dict:
    """The offer of one revision to the buyer, for good or `until` a time.

    The connector evaluates both conditions for each request. The address of the file
    names the end too, so access that was granted before also ends then.
    """
    _need(
        isinstance(revision, str) and _HEX.fullmatch(revision),
        "revision must be 64 lowercase hex",
    )
    _need(
        isinstance(product, str) and _HEX.fullmatch(product),
        "product must be 64 lowercase hex",
    )
    asset, pol, cdef = (
        f"studio-{revision}",
        f"recipient-{revision}",
        f"offer-{revision}",
    )
    end = "" if until is None else f"/{ends(until)}"
    return {
        "assets": {
            "@context": dict(CTX),
            "@type": "Asset",
            "@id": asset,
            "properties": {"name": asset, "revision": revision, "sha256": product},
            "dataAddress": {
                "@type": "DataAddress",
                "type": "HttpData",
                "baseUrl": f"http://repository/revisions/{revision}/{product}{end}",
            },
        },
        "policydefinitions": {
            "@context": dict(CTX),
            "@type": "PolicyDefinition",
            "@id": pol,
            "policy": {
                "@type": "odrl:Set",
                "odrl:permission": [permission(until)],
            },
        },
        "contractdefinitions": {
            "@context": dict(CTX),
            "@type": "ContractDefinition",
            "@id": cdef,
            "accessPolicyId": pol,
            "contractPolicyId": pol,
            "assetsSelector": [
                {
                    "@type": "Criterion",
                    "operandLeft": "https://w3id.org/edc/v0.0.1/ns/id",
                    "operator": "=",
                    "operandRight": asset,
                }
            ],
        },
    }


_ADDR = ("DataAddress", "edc:DataAddress")


def permission(until: str | None = None) -> dict:
    who = {
        "odrl:leftOperand": {"@id": "urn:studio:recipient"},
        "odrl:operator": {"@id": "odrl:eq"},
        "odrl:rightOperand": "buyer",
    }
    end = {
        "odrl:leftOperand": {"@id": "odrl:dateTime"},
        "odrl:operator": {"@id": "odrl:lteq"},
        "odrl:rightOperand": until,
    }
    limits = who if until is None else [who, end]
    return {"odrl:action": {"@id": "odrl:use"}, "odrl:constraint": limits}


def offered(until: str | None = None) -> list:
    """The same rule in the words of a catalogue."""
    limits = [("urn:studio:recipient", "eq", "buyer")]
    if until is not None:
        ends(until)
        limits.append(("odrl:dateTime", "lteq", until))
    keys = "leftOperand", "operator", "rightOperand"
    return [{"action": "use", "constraint": [dict(zip(keys, x)) for x in limits]}]


def _one(v, msg):
    v = [v] if isinstance(v, dict) else v
    _need(isinstance(v, list) and len(v) == 1 and isinstance(v[0], dict), msg)
    return v[0]


_CTX = [
    "https://w3id.org/dspace/2025/1/context.jsonld",
    "https://w3id.org/edc/dspace/v0.0.1",
]
_CTX = {
    "catalog": _CTX,
    "resource": _CTX
    + [
        {
            "@vocab": "https://w3id.org/edc/v0.0.1/ns/",
            "edc": "https://w3id.org/edc/v0.0.1/ns/",
            "odrl": "http://www.w3.org/ns/odrl/2/",
        }
    ],
}


def _free(v):
    if isinstance(v, dict):
        return "@context" not in v and all(map(_free, v.values()))
    return all(map(_free, v)) if isinstance(v, list) else True


def _context(d, kind):
    _need(isinstance(d, dict) and d.get("@context") == _CTX[kind], f"{kind} @context")
    r = {k: v for k, v in d.items() if k != "@context"}
    _need(_free(r), "nested @context")
    return r


def _keys(d, req, msg):
    _need(isinstance(d, dict) and set(d) == set(req), msg)


def match(kind, want, got) -> bool:
    _need(isinstance(got, dict), f"{kind}: not object")
    got = _context(got, "resource")
    if got.get("@id") != want["@id"]:
        return False
    _need(got.get("@type") == want["@type"], f"{kind}: @type")
    if kind == "assets":
        _keys(got, ("@id", "@type", "properties", "dataAddress"), "asset keys")
        _need(
            got["properties"] == {**want["properties"], "id": want["@id"]},
            "asset properties",
        )
        da, wd = got["dataAddress"], want["dataAddress"]
        _keys(da, ("@type", "type", "baseUrl"), "dataAddress keys")
        _need(
            da["@type"] in _ADDR
            and da["type"] == wd["type"]
            and da["baseUrl"] == wd["baseUrl"],
            "dataAddress",
        )
    elif kind == "policydefinitions":
        _keys(got, ("@id", "@type", "createdAt", "policy"), "policydef keys")
        c = got["createdAt"]
        _need(isinstance(c, int) and not isinstance(c, bool) and c > 0, "createdAt")
        p, wp = got["policy"], want["policy"]
        _keys(
            p,
            ("@id", "@type", "odrl:permission", "odrl:prohibition", "odrl:obligation"),
            "policy keys",
        )
        _need(isinstance(p["@id"], str) and p["@id"].strip(), "policy @id")
        _need(p["@type"] == wp["@type"], "policy @type")
        _need(
            _one(p["odrl:permission"], "permission") == wp["odrl:permission"][0],
            "permission",
        )
        _need(
            p["odrl:prohibition"] == [] and p["odrl:obligation"] == [],
            "prohibition/obligation",
        )
    elif kind == "contractdefinitions":
        _keys(
            got,
            ("@id", "@type", "accessPolicyId", "contractPolicyId", "assetsSelector"),
            "cdef keys",
        )
        _need(
            got["accessPolicyId"] == want["accessPolicyId"]
            and got["contractPolicyId"] == want["contractPolicyId"],
            "cdef policy ids",
        )
        _need(
            _one(got["assetsSelector"], "selector") == want["assetsSelector"][0],
            "selector",
        )
    else:
        raise OfferError(f"unknown kind {kind!r}")
    return True


def _b64(s):
    try:
        raw = base64.b64decode(s, validate=True)
        _need(base64.b64encode(raw).decode() == s, "non-canonical base64")
        return raw.decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise OfferError("bad base64 offer id part")


def _offer_id(oid, cdef, asset):
    _need(isinstance(oid, str), "offer id type")
    parts = oid.split(":")
    _need(len(parts) == 3, "offer id parts")
    c, a, u = (_b64(x) for x in parts)
    _need(c == cdef and a == asset, "offer id definition/asset")
    try:
        _need(str(uuid.UUID(u)) == u, "offer id uuid")
    except ValueError:
        raise OfferError("offer id uuid")


def _dist(d):
    # Lab is pull-only: exactly one HttpData-PULL distribution; anything else refused.
    x = _one(d, "distribution") if isinstance(d, list) else None
    _need(x is not None, "distribution")
    _keys(x, ("@type", "format", "accessService"), "distribution keys")
    _need(
        x["@type"] == "Distribution" and x["format"] == "HttpData-PULL",
        "distribution format",
    )
    s = x["accessService"]
    _keys(
        s, ("@id", "@type", "endpointDescription", "endpointURL"), "accessService keys"
    )
    try:
        ok = isinstance(s["@id"], str) and str(uuid.UUID(s["@id"])) == s["@id"]
    except ValueError:
        ok = False
    _need(
        ok
        and s["@type"] == "DataService"
        and s["endpointDescription"] == "dspace:connector"
        and s["endpointURL"] == DSP,
        "accessService",
    )


def _one_of(ours, d):
    """Whether an entry names this revision anywhere. A contradiction is refused later."""
    return any(a == b for a, b in zip(ours, map(d.get, ("@id", "id", "edc:revision"))))


def described(cat, revision) -> tuple[str, str | None] | None:
    """The product digest and the end of access that a catalogue names, unchecked.

    A buyer learns them here. `catalog_offer` then compares the whole entry with them.
    """
    ds = cat.get("dataset", []) if isinstance(cat, dict) else None
    ds = [ds] if isinstance(ds, dict) else ds
    _need(isinstance(ds, list) and all(isinstance(d, dict) for d in ds), "dataset")
    ds = [d for d in ds if d.get("@id") == f"studio-{revision}"]
    if not ds:
        return None
    d = _one(ds, "exactly one dataset")
    try:
        (rule,) = _one(d["hasPolicy"], "exactly one hasPolicy")["permission"]
        end = [x["rightOperand"] for x in rule["constraint"][1:]]
        return d["edc:sha256"], end[0] if end else None
    except (TypeError, KeyError, ValueError):
        raise OfferError("dataset") from None


def catalog_offer(cat, revision, product, until=None):
    spec = specifications(revision, product, until)
    asset, cdef = spec["assets"]["@id"], spec["contractdefinitions"]["@id"]
    props = spec["assets"]["properties"]
    cat = _context(cat, "catalog")
    _keys(
        cat,
        ("@id", "@type", "service", "participantId")
        + (("dataset",) if "dataset" in cat else ()),
        "catalog keys",
    )
    _need(cat["@type"] == "Catalog" and isinstance(cat["@id"], str), "catalog id/type")
    _need(cat["participantId"] == "supplier", "participantId")
    svc = _one(cat["service"], "service")
    _keys(svc, ("@id", "@type", "endpointDescription", "endpointURL"), "service keys")
    _need(
        svc["@type"] == "DataService"
        and svc["endpointURL"] == DSP
        and svc["endpointDescription"] == "dspace:connector"
        and isinstance(svc["@id"], str),
        "service",
    )
    ds = cat.get("dataset", [])
    ds = [ds] if isinstance(ds, dict) else ds
    _need(isinstance(ds, list) and len(ds) < _PAGE, "dataset")
    _need(all(isinstance(d, dict) and isinstance(d.get("@id"), str) for d in ds), "id")
    # The supplier offers other products and revisions as well.
    ours = asset, asset, revision
    ds = [d for d in ds if _one_of(ours, d)]
    if not ds:
        return None
    d = _one(ds, "exactly one dataset")
    _keys(
        d,
        (
            "@id",
            "@type",
            "hasPolicy",
            "distribution",
            "id",
            "edc:sha256",
            "edc:revision",
            "edc:name",
        ),
        "dataset keys",
    )
    _need(d["@id"] == d["id"] == asset and d["@type"] == "Dataset", "dataset id")
    _need(
        d["edc:sha256"] == product
        and d["edc:revision"] == revision
        and d["edc:name"] == props["name"],
        "dataset digest/revision",
    )
    _dist(d["distribution"])
    off = _one(d["hasPolicy"], "exactly one hasPolicy")
    _keys(off, ("@id", "@type", "permission"), "offer keys")
    _need(off["@type"] == "Offer", "offer type")
    _offer_id(off["@id"], cdef, asset)
    _need(off["permission"] == offered(until), "offer permission")
    return {
        "offerId": off["@id"],
        "assetId": asset,
        "policy": off,
        "participantId": "supplier",
        "endpoint": DSP,
    }


_KINDS = ("assets", "policydefinitions", "contractdefinitions")


def read(t, kind, want) -> bool:
    _need(kind in _KINDS, f"unknown kind {kind!r}")
    hdrs = {"X-Api-Key": t._key("supplier"), "Accept": "application/json"}
    try:
        s, _, raw = t.request(
            "GET", f"http://supplier:8188/management/v3/{kind}/{want['@id']}", b"", hdrs
        )
    finally:
        del hdrs
    if s == 404:
        return False
    _need(s == 200, f"{kind} GET -> HTTP {s}")
    try:
        got = strict_loads(raw)
    except (ValueError, RecursionError):
        raise OfferError(f"{kind}: invalid JSON") from None
    _need(isinstance(got, dict), f"{kind}: null/non-object body")
    _need(match(kind, want, got), f"{kind}: @id mismatch")
    return True


def _catalog(t, role, revision, product, until=None):
    req = dict(CAT_REQ, querySpec={"@type": "QuerySpec", "limit": _PAGE})
    cat = t.management(role, "POST", "/v3/catalog/request", req, expected=(200,))
    _need(isinstance(cat, dict), f"{role}: catalog")
    if role == "denied":
        c = dict(cat)
        c.setdefault("dataset", [])
        # Not only this offer: this participant may see none at all.
        _need(c["dataset"] == [], "denied sees offer")
        catalog_offer(c, revision, product, until)
        return None
    return catalog_offer(cat, revision, product, until)


def _retire(t, spec) -> bool:
    cd = spec["contractdefinitions"]
    was = read(t, "contractdefinitions", cd)  # raises unless provably ours
    if was:
        t.management(
            "supplier",
            "DELETE",
            f"/v3/contractdefinitions/{cd['@id']}",
            expected=(200, 204, 404),
        )
    for _ in range(2):
        _need(
            not read(t, "contractdefinitions", cd),
            "definition still present after withdrawal",
        )
    return was


def publish(t, revision, product, until=None, seen=lambda: None) -> dict:
    """Offer a revision, using the supplier's own connector only.

    The lab passes `seen` to check in between that a third participant sees nothing.
    """
    spec = specifications(revision, product, until)
    have = [read(t, k, spec[k]) for k in _KINDS]
    _need(
        have in ([False] * 3, [True, False, False], [True, True, False], [True] * 3),
        f"inconsistent offer state {dict(zip(_KINDS, have))}; refusing",
    )
    with _or_retire(t, spec):
        seen()
        for k, h in zip(_KINDS, have):
            if not h:
                # Single attempt; an ambiguous outcome propagates and the
                # next call reconciles via GET.
                t.management(
                    "supplier", "POST", f"/v3/{k}", spec[k], expected=(200, 201)
                )
                _need(read(t, k, spec[k]), f"{k}: missing after POST")
                seen()
        for k in _KINDS:
            _need(read(t, k, spec[k]), f"{k}: missing on final readback")
    return spec


@contextmanager
def _or_retire(t, spec):
    """Take an offer back that could not be completed or verified."""
    try:
        yield
    except (OfferError, TransportError, OSError) as e:
        try:
            _retire(t, spec)
        except (OfferError, TransportError, OSError) as c:
            raise OfferError(
                f"offer failed ({e!r}); cleanup unavailable ({c!r}); "
                "contract definition may still be live - manual withdrawal "
                "required"
            ) from c
        raise


def offer(t, revision, product, until=None) -> dict:
    """Publish, and compare what all three participants see. Only the lab can do that."""

    def denied():
        _catalog(t, "denied", revision, product, until)

    spec = publish(t, revision, product, until, denied)
    with _or_retire(t, spec):
        got = _catalog(t, "buyer", revision, product, until)
        _need(got is not None, "buyer sees no offer")
        denied()
        for k in _KINDS:
            _need(read(t, k, spec[k]), f"{k}: missing on final readback")
        return got


def retire(t, revision, product, until=None) -> bool:
    """Take the offer away, using the supplier's own connector only."""
    return _retire(t, specifications(revision, product, until))


def withdraw(t, revision, product, until=None) -> bool:
    spec = specifications(revision, product, until)
    was = _retire(t, spec)
    _catalog(t, "denied", revision, product, until)
    _need(
        _catalog(t, "buyer", revision, product, until) is None, "buyer still sees offer"
    )
    return was
