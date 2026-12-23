# SPDX-License-Identifier: MPL-2.0
"""Canonical receipt and inspection validation (pure stdlib, no I/O)."""

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

WHEEL = "c26133b5070757665ef211902a3341c8f7f068f96181bd877157b8005bb20228"
POLICY = "recipient-equality/1"
UNTIL = "recipient-until/1"  # the same, and access ends at a fixed time
_TIME = re.compile(r"[0-9]{4}(-[0-9]{2}){2}T[0-9]{2}(:[0-9]{2}){2}Z", re.ASCII)
_HEX = re.compile(r"[0-9a-f]{64}")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class Refused(ValueError):
    pass


class Unfit(Refused):
    """The inspection ran, and the product did not pass. Trying again changes nothing."""


def require(cond, code):
    if not cond:
        raise Refused(code)


def instant(text) -> int:
    """The seconds of an exact UTC time such as 2027-01-31T12:00:00Z."""
    require(isinstance(text, str) and _TIME.fullmatch(text), "time")
    try:
        at = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise Refused("time") from None
    return int(at.replace(tzinfo=timezone.utc).timestamp())


def permission(until: str | None = None) -> dict:
    """The only two rules an exchange can have."""
    who = {
        "odrl:leftOperand": {"@id": "urn:studio:recipient"},
        "odrl:operator": {"@id": "odrl:eq"},
        "odrl:rightOperand": "buyer",
    }
    if until is None:
        return {"odrl:action": {"@id": "odrl:use"}, "odrl:constraint": who}
    instant(until)
    end = {
        "odrl:leftOperand": {"@id": "odrl:dateTime"},
        "odrl:operator": {"@id": "odrl:lteq"},
        "odrl:rightOperand": until,
    }
    return {"odrl:action": {"@id": "odrl:use"}, "odrl:constraint": [who, end]}


def _end(rule) -> str | None:
    """The end of access a rule names. The rule itself is compared as a whole later."""
    limits = rule.get("odrl:constraint") if isinstance(rule, dict) else None
    if not isinstance(limits, list):
        return None
    require(len(limits) == 2 and isinstance(limits[1], dict), "permission")
    until = limits[1].get("odrl:rightOperand")
    instant(until)
    return until


def _walk(v):
    if v is None or isinstance(v, (bool, str)):
        return
    if isinstance(v, int):
        return
    if isinstance(v, (list, tuple)):
        for x in v:
            _walk(x)
        return
    if isinstance(v, dict):
        for k, x in v.items():
            require(isinstance(k, str), "non-string key")
            _walk(x)
        return
    raise Refused(f"unsupported type {type(v).__name__}")


def canonical(v) -> bytes:
    _walk(v)
    return json.dumps(
        v, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _pairs(ps):
    d = {}
    for k, x in ps:
        require(k not in d, "duplicate key")
        d[k] = x
    return d


def _nofloat(s):
    raise Refused("float")


def _noconst(s):
    raise Refused("constant")


def parse(b: bytes):
    require(isinstance(b, (bytes, bytearray)), "bytes required")
    try:
        t = bytes(b).decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("utf8")
    try:
        return json.loads(
            t, object_pairs_hook=_pairs, parse_float=_nofloat, parse_constant=_noconst
        )
    except Refused:
        raise
    except (ValueError, RecursionError):  # also a number too long, or too deep
        raise Refused("json") from None


def sha(b: bytes) -> str:
    return hashlib.sha256(bytes(b)).hexdigest()


def digest(v) -> str:
    return sha(canonical(v))


def _hex(x):
    return isinstance(x, str) and _HEX.fullmatch(x) is not None


def _int(x):
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def snapshot(order: bytes, product: bytes, report: dict) -> dict:
    require(isinstance(order, bytes) and isinstance(product, bytes), "bytes")
    require(isinstance(report, dict), "report")
    _walk(report)
    require(report.get("passed") is True, "passed")
    r: Any = report.get("reader")
    require(isinstance(r, dict), "reader")
    require(r.get("status") == "passed", "reader status")
    require(r.get("modelMatches") is True, "reader model")
    require(r.get("identifiersMatch") is True, "reader ids")
    require(r.get("attachmentsMatch") is True, "reader files")
    require(r.get("firstDifference") is None, "reader difference")
    o: Any = report.get("original")
    require(isinstance(o, dict), "original")
    require(o.get("sha256") == sha(order) and o.get("size") == len(order), "original")
    require(report.get("requestMatch") == "bare", "requestMatch")
    ps = sha(product)
    require(
        report.get("sha256") == ps and report.get("size") == len(product), "product"
    )
    i = report.get("input")
    require(
        isinstance(i, dict)
        and i.get("kind") == "product"
        and i.get("sha256") == ps
        and i.get("size") == len(product),
        "input",
    )
    fmt, tgt = report.get("format"), report.get("target")
    require(isinstance(fmt, str) and fmt and isinstance(tgt, str) and tgt, "format")
    by = report.get("buyer")
    require(
        isinstance(by, dict) and by.get("format") == fmt and by.get("target") == tgt,
        "expected format/target",
    )
    ts: Any = report.get("templateSources")
    require(isinstance(ts, list) and ts, "templates")
    nums: Any = report.get("templates")
    require(isinstance(nums, list) and len(nums) == len(ts), "template list")
    for n, t in zip(nums, ts):
        require(isinstance(t, dict) and t.get("number") == n, "template number")
        require(isinstance(t.get("version"), str) and t["version"], "template version")
        require(_hex(t.get("sha256")), "template sha")
        require(_int(t.get("submodel")), "template index")
    parts: Any = report.get("parts")
    require(isinstance(parts, list), "parts")
    seen = set()
    for p in parts:
        require(isinstance(p, dict), "part")
        path = p.get("path")
        require(isinstance(path, str) and path.startswith("/"), "part path")
        require(path not in seen, "duplicate part")
        seen.add(path)
        require(isinstance(p.get("media"), str) and "/" in p["media"], "part media")
        require(_int(p.get("size")), "part size")
        require(_hex(p.get("sha256")), "part sha")
    require(r.get("attachments") == len(parts), "reader attachments")
    iss: Any = report.get("issues")
    require(isinstance(iss, list), "issues")
    for x in iss:
        require(isinstance(x, dict) and x.get("severity") == "warning", "issue")
    require(report.get("omittedIssues") == 0, "omitted")
    stable = {k: v for k, v in report.items() if k != "checkedAt"}
    m = {"profile": "identity/1", "source": ps, "derived": ps}
    return {
        "orderSha256": sha(order),
        "productSha256": ps,
        "revision": sha(order + product),
        "size": len(product),
        "format": fmt,
        "target": tgt,
        "templates": ts,
        "attachments": parts,
        "exceptions": iss,
        "reportSha256": digest(stable),
        "mapping": {"profile": "identity/1", "sha256": digest(m)},
    }


# What each company can read from its own connector. The local ids of the agreement, the
# offer id and the time a transfer started are known to one side only.
_AKEYS = {
    "agreementId",
    "buyerNegotiationId",
    "supplierNegotiationId",
    "assetId",
    "contractSigningDate",
    "policy",
}
_TKEYS = {
    "agreementId",
    "assetId",
    "supplierTransferId",
    "transferId",
    "transferType",
}
_PKEYS = {
    "@type",
    "odrl:permission",
    "odrl:prohibition",
    "odrl:obligation",
    "odrl:assignee",
    "odrl:assigner",
    "odrl:target",
}


def _uuid(x, code):
    require(isinstance(x, str) and _UUID.fullmatch(x) is not None, code)


def shared(agreement: dict, transfer: dict) -> tuple[dict, dict]:
    """The part of one side's records that the other side can check."""
    for v, keys in ((agreement, _AKEYS), (transfer, _TKEYS)):
        require(isinstance(v, dict) and keys <= set(v), "evidence shape")
    return (
        {k: v for k, v in agreement.items() if k in _AKEYS},
        {k: v for k, v in transfer.items() if k in _TKEYS},
    )


def evidence(pins: dict, a: dict, tr: dict, policy: dict) -> dict:
    for v in (pins, a, tr, policy):
        require(isinstance(v, dict), "evidence shape")
        _walk(v)
    require(
        set(pins)
        == {
            "orderSha256",
            "productSha256",
            "revision",
            "size",
            "format",
            "target",
            "templates",
            "attachments",
            "exceptions",
            "reportSha256",
            "mapping",
        },
        "pins keys",
    )
    rev, ps = pins["revision"], pins["productSha256"]
    require(_hex(rev) and _hex(ps), "pins")
    require(_hex(pins["orderSha256"]) and _hex(pins["reportSha256"]), "pins hashes")
    require(_int(pins["size"]), "pins size")
    require(isinstance(pins["format"], str) and pins["format"], "pins format")
    require(isinstance(pins["target"], str) and pins["target"], "pins target")
    for k in ("templates", "attachments", "exceptions"):
        require(isinstance(pins[k], list), f"pins {k}")
    require(pins["templates"], "pins templates")
    m = {"profile": "identity/1", "source": ps, "derived": ps}
    require(
        pins["mapping"] == {"profile": "identity/1", "sha256": digest(m)},
        "identity mapping",
    )
    asset = f"studio-{rev}"
    require(set(a) == _AKEYS, "agreement keys")
    names = ("agreementId", "buyerNegotiationId", "supplierNegotiationId")
    ids = [a[k] for k in names]
    for k, x in zip(names, ids):
        _uuid(x, f"{k[:-2]} id")
    require(len(set(ids)) == len(ids), "ids must differ")
    require(a["assetId"] == asset, "agreement asset")
    sig = a["contractSigningDate"]
    require(_int(sig) and 10**9 <= sig < 10**11, "signing seconds")
    p = a["policy"]
    require(isinstance(p, dict) and set(p) == _PKEYS, "policy keys")
    require(
        p["@type"] == "odrl:Agreement"
        and p["odrl:prohibition"] == []
        and p["odrl:obligation"] == [],
        "policy type/duties",
    )
    until = _end(p["odrl:permission"])
    perm = permission(until)
    require(p["odrl:permission"] == perm, "permission")
    require(
        p["odrl:assignee"] == "buyer"
        and p["odrl:assigner"] == "supplier"
        and p["odrl:target"] == {"@id": asset},
        "assignee/target",
    )
    require(set(policy) == {"@type", "@id", "policy"}, "policy definition keys")
    require(policy["@type"] == "PolicyDefinition", "policy definition type")
    require(policy["@id"] == f"recipient-{rev}", "policy definition id")
    require(
        policy["policy"] == {"@type": "odrl:Set", "odrl:permission": [perm]},
        "policy definition body",
    )
    require(set(tr) == _TKEYS, "transfer keys")
    require(tr["agreementId"] == a["agreementId"], "transfer agreement")
    require(tr["assetId"] == asset, "transfer asset")
    _uuid(tr["transferId"], "transfer id")
    _uuid(tr["supplierTransferId"], "supplier transfer id")
    tids = {tr["transferId"], tr["supplierTransferId"]}
    require(len(tids) == 2 and not (tids & set(ids)), "transfer ids must differ")
    require(tr["transferType"] == "HttpData-PULL", "transfer type")
    require(until is None or sig <= instant(until), "signed after the end")
    return {
        "pins": pins,
        "parties": {"buyer": "buyer", "supplier": "supplier"},
        "agreement": a,
        "transfer": tr,
        "agreementSha256": digest(a),
        "policy": policy,
        "policyVersion": POLICY if until is None else UNTIL,
        "policySha256": digest(policy),
    }
