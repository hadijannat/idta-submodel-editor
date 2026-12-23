# SPDX-License-Identifier: MPL-2.0
"""Offline tests for claims: canonical parsing, snapshots and evidence binding."""

import base64
import copy
import datetime
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from inspection import claims  # noqa: E402
import offers  # noqa: E402
import repository as R  # noqa: E402
from inspection.claims import Refused  # noqa: E402

FIX = Path(__file__).resolve().parents[2] / "backend/tests/fixtures/p402"
NOW = 1797805100
CASES = sorted(p.stem for p in FIX.glob("*-*.aasx"))
DS1D = {
    "revision": "d1bacde9189035758aa2b1138855f27d2aad7c68f2b405965ff6a8531044f0a7",
    "productSha256": "2ff987490f5787052135debddcaaeaf34c30e048fd4e6bfe882e9891039da0f4",
    "orderSha256": "4d827d550680123e790760121a218fd32f5e3536ffde3475f6746801595904da",
    "size": 7982,
}
IDS = {
    "agreementId": "065a5a33-3402-4f81-9b2a-ad96ec62bddd",
    "buyerAgreementId": "d8a8c19e-4f24-434c-94bc-bf7597e065cc",
    "supplierAgreementId": "2e874db7-4add-4daf-8974-ca971032d486",
    "buyerNegotiationId": "97137e7c-cd67-4e20-9aca-cafea71a5e51",
    "supplierNegotiationId": "11fa0caf-c53e-4980-9763-c88be478e905",
}
TIDS = {
    "transferId": "ddeb3075-0a93-4a51-a60c-5416c5146344",
    "supplierTransferId": "45d8d317-63f3-4157-a5ff-cb80d7e13a6e",
}


def _load(case):
    pr = (FIX / f"{case}.aasx").read_bytes()
    order = (FIX / f"{case.split('-')[1]}.request.json").read_bytes()
    return order, pr, R.readback.inspect_receipt(pr, "aasx", order)


def pins(case="one-json") -> dict:
    order, pr, report = _load(case)
    return claims.snapshot(order, pr, report)


def _records(case="one-json"):
    """Everything both sides know about one exchange, more than a receipt names."""
    p = pins(case)
    rev = p["revision"]
    spec = offers.specifications(rev, p["productSha256"])
    pd = {k: v for k, v in spec["policydefinitions"].items() if k != "@context"}
    perm = pd["policy"]["odrl:permission"][0]
    asset = spec["assets"]["@id"]
    b64 = lambda s: base64.b64encode(s.encode()).decode()  # noqa: E731
    offer = ":".join(
        [b64(f"offer-{rev}"), b64(asset), b64("8e6b1a2e-95b4-44da-aa49-fba09180eb22")]
    )
    a = dict(IDS, assetId=asset, offerId=offer, contractSigningDate=NOW - 12)
    a["policy"] = {
        "@type": "odrl:Agreement",
        "odrl:permission": copy.deepcopy(perm),
        "odrl:prohibition": [],
        "odrl:obligation": [],
        "odrl:assignee": "buyer",
        "odrl:assigner": "supplier",
        "odrl:target": {"@id": asset},
    }
    tr = dict(
        TIDS,
        agreementId=IDS["agreementId"],
        assetId=asset,
        startedAt=(NOW - 10) * 1000,
        transferType="HttpData-PULL",
    )
    return p, a, tr, pd


def _parts(case="one-json"):
    p, a, tr, pd = _records(case)
    return (p, *claims.shared(a, tr), pd)


def test_a_receipt_names_only_what_both_sides_can_check():
    _, a, tr, _ = _records()
    mine, moved = claims.shared(a, tr)
    assert set(a) - set(mine) == {
        "buyerAgreementId",
        "supplierAgreementId",
        "offerId",
    }
    assert set(tr) - set(moved) == {"startedAt"}
    for key in mine:
        with pytest.raises(Refused, match="evidence shape"):
            claims.shared({k: v for k, v in a.items() if k != key}, tr)
    for key in moved:
        with pytest.raises(Refused, match="evidence shape"):
            claims.shared(a, {k: v for k, v in tr.items() if k != key})


def binding(case="one-json") -> dict:
    return claims.evidence(*_parts(case))


@pytest.mark.parametrize(
    "raw,code",
    [
        (b'{"a":1,"a":2}', "duplicate key"),
        (b'{"a":1.5}', "float"),
        (b'{"a":1e3}', "float"),
        (b'{"a":NaN}', "constant"),
        (b'{"a":', "json"),
        (b"\xff", "utf8"),
        ("{}", "bytes required"),
    ],
)
def test_parse_refuses(raw, code):
    with pytest.raises(Refused, match=code):
        claims.parse(raw)


def test_parse_refuses_what_a_partner_could_send_to_stop_a_worker():
    for raw in (b"[" * 200_000, b"1" * 5000, b'{"a":' * 50_000):
        with pytest.raises(Refused, match="json"):
            claims.parse(raw)


def test_canonical_roundtrip_and_tamper():
    v = {"b": [1, None, True], "a": "é"}
    c = claims.canonical(v)
    assert c == '{"a":"é","b":[1,null,true]}'.encode()
    assert claims.parse(c) == v
    assert claims.digest(v) != claims.digest(dict(v, a="e"))
    for bad in ({"x": 1.0}, {1: 2}, {"x": {1, 2}}):
        with pytest.raises(Refused):
            claims.canonical(bad)


def test_four_fixtures():
    assert len(CASES) == 4 and "one-json" in CASES


@pytest.mark.parametrize("case", CASES)
def test_snapshot(case):
    order, pr, report = _load(case)
    p = claims.snapshot(order, pr, report)
    assert p["orderSha256"] == claims.sha(order)
    assert p["productSha256"] == claims.sha(pr)
    assert p["revision"] == claims.sha(order + pr) and p["size"] == len(pr)
    assert p["templates"] and p["format"] and p["target"]
    m = {
        "profile": "identity/1",
        "source": p["productSha256"],
        "derived": p["productSha256"],
    }
    assert p["mapping"] == {"profile": "identity/1", "sha256": claims.digest(m)}
    r2 = dict(report, checkedAt="1970-01-01T00:00:00Z")
    assert claims.snapshot(order, pr, r2) == p
    assert claims.snapshot(order, pr, copy.deepcopy(report)) == pins(case)


def test_snapshot_matches_ds1d():
    p = pins()
    for k, v in DS1D.items():
        assert p[k] == v


def _mut(r, path, value):
    d = r
    for k in path[:-1]:
        d = d[k]
    d[path[-1]] = value


@pytest.mark.parametrize(
    "path,value",
    [
        (("passed",), False),
        (("reader", "status"), "failed"),
        (("reader", "modelMatches"), False),
        (("reader", "firstDifference"), "/x"),
        (("original", "size"), 0),
        (("requestMatch",), "other"),
        (("sha256",), "0" * 64),
        (("input", "kind"), "order"),
        (("buyer", "format"), "zz"),
        (("templates",), []),
        (("omittedIssues",), 1),
        (("issues",), [{"severity": "error"}]),
        (("extra",), 1.5),
    ],
)
def test_snapshot_refuses_mutation(path, value):
    order, pr, report = _load("one-json")
    r = copy.deepcopy(report)
    _mut(r, path, value)
    with pytest.raises(Refused):
        claims.snapshot(order, pr, r)


def test_snapshot_refuses_other_bytes():
    order, pr, report = _load("one-json")
    with pytest.raises(Refused):
        claims.snapshot(order + b" ", pr, report)
    with pytest.raises(Refused):
        claims.snapshot(order, pr[:-1], report)


def test_binding_valid():
    b = binding()
    p, a, tr, pd = _parts()
    assert b["pins"] == p and b["policyVersion"] == claims.POLICY
    assert b["agreementSha256"] == claims.digest(a)
    assert b["policySha256"] == claims.digest(pd)
    assert pd["@id"] == f"recipient-{p['revision']}"
    assert tr["assetId"] == f"studio-{DS1D['revision']}"
    assert claims.parse(claims.canonical(b)) == b


def _ev_mut(which, key, value):
    parts = list(copy.deepcopy(_parts()))
    i = {"pins": 0, "a": 1, "tr": 2, "pol": 3}[which]
    if value is KeyError:
        del parts[i][key]
    else:
        parts[i][key] = value
    with pytest.raises(Refused):
        claims.evidence(*parts)


@pytest.mark.parametrize(
    "which,key,value",
    [
        ("pins", "revision", "A" * 64),
        ("pins", "size", -1),
        ("pins", "templates", []),
        ("pins", "mapping", {"profile": "identity/1", "sha256": "0" * 64}),
        ("pins", "extra", 1),
        ("pins", "format", KeyError),
        ("a", "assetId", "studio-" + "0" * 64),
        ("a", "buyerAgreementId", IDS["agreementId"]),
        ("a", "agreementId", "not-a-uuid"),
        ("a", "offerId", ""),
        ("a", "contractSigningDate", (NOW - 12) * 1000),
        ("a", "contractSigningDate", True),
        ("tr", "startedAt", (NOW - 13) * 1000),
        ("tr", "startedAt", NOW),
        ("tr", "transferType", "HttpData-PUSH"),
        ("tr", "agreementId", IDS["buyerAgreementId"]),
        ("tr", "transferId", TIDS["supplierTransferId"]),
        ("tr", "supplierTransferId", IDS["agreementId"]),
        ("pol", "@type", "Policy"),
        ("pol", "@id", ""),
        ("pol", "@context", {}),
        ("pol", "policy", {"@type": "odrl:Set"}),
    ],
)
def test_evidence_mutations(which, key, value):
    _ev_mut(which, key, value)


# --- the end of access -------------------------------------------------------


def _until(seconds, case="one-json"):
    """The same exchange under terms that end this long after the transfer began."""
    p, a, tr, pd = _parts(case)
    at = datetime.datetime.fromtimestamp(NOW - 10 + seconds, datetime.timezone.utc)
    until = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    a["policy"]["odrl:permission"] = claims.permission(until)
    pd["policy"]["odrl:permission"] = [claims.permission(until)]
    return p, a, tr, pd


def test_both_sides_write_the_rule_the_same_way():
    for until in (None, "2027-01-31T12:00:00Z"):
        assert claims.permission(until) == offers.permission(until)


def test_a_receipt_names_the_terms_it_was_given_under():
    for left in (0, 3600):
        parts = _until(left)
        got = claims.evidence(*parts)
        assert got["policyVersion"] == claims.UNTIL
        assert got["policySha256"] == claims.digest(parts[3])
        assert got["agreementSha256"] == claims.digest(parts[1])


def test_no_receipt_for_a_contract_after_the_end():
    claims.evidence(*_until(-2))
    with pytest.raises(Refused, match="signed after the end"):
        claims.evidence(*_until(-3))


@pytest.mark.parametrize("which", [1, 3])
def test_agreement_and_offer_must_name_the_same_end(which):
    parts, plain = list(_until(3600)), _parts()
    parts[which] = plain[which]
    with pytest.raises(Refused):
        claims.evidence(*parts)
    parts[which] = _until(7200)[which]
    with pytest.raises(Refused):
        claims.evidence(*parts)


@pytest.mark.parametrize(
    "change",
    [
        lambda c: c.reverse(),
        lambda c: c.append(c[1]),
        lambda c: c.pop(),
        lambda c: c.__setitem__(1, "x"),
        lambda c: c[1].update({"odrl:operator": {"@id": "odrl:gteq"}}),
        lambda c: c[1].update({"odrl:rightOperand": "2027-01-31"}),
        lambda c: c[1].update({"odrl:rightOperand": 1}),
        lambda c: c[0].update({"odrl:rightOperand": "denied"}),
    ],
)
def test_any_other_rule_gives_no_receipt(change):
    p, a, tr, pd = _until(3600)
    change(a["policy"]["odrl:permission"]["odrl:constraint"])
    pd["policy"]["odrl:permission"] = [copy.deepcopy(a["policy"]["odrl:permission"])]
    with pytest.raises(Refused):
        claims.evidence(p, a, tr, pd)
