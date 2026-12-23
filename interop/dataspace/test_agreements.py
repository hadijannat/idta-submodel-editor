# SPDX-License-Identifier: MPL-2.0
"""Fail-closed tests for agreements.request and agreements.verify against a captured wire trace."""

import copy
import json
import pathlib
import sys
import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import agreements  # noqa: E402
from offers import OfferError  # noqa: E402

WIRE = json.loads(pathlib.Path(__file__).with_name("agreement-wire.json").read_text())
ARGS = (
    "offer",
    "buyer",
    "supplier",
    "buyerById",
    "supplierById",
    "buyerByNeg",
    "supplierByNeg",
)
AGRS = ARGS[3:]
FAKE = "00000000-0000-4000-8000-00000000dead"  # matches no record in the trace
DEL = object()


def wire():
    return copy.deepcopy(WIRE)


def call(w):
    return agreements.verify(*(w[k] for k in ARGS))


def put(doc, path, v):
    for k in path[:-1]:
        doc = doc[k]
    if v is DEL:
        del doc[path[-1]]
    else:
        doc[path[-1]] = v


def test_request_shape():
    w = wire()
    r = agreements.request(w["offer"])
    assert w == WIRE
    p = r["policy"]
    assert r["@type"] == "ContractRequest" and p["@id"] == WIRE["offer"]["offerId"]
    assert p["odrl:target"] == {"@id": WIRE["offer"]["assetId"]}
    assert p["odrl:assigner"] == {"@id": "supplier"}


@pytest.mark.parametrize(
    "path,v",
    [
        (("participantId",), "buyer"),
        (("endpoint",), "http://evil:8184/protocol/2025-1"),
        (("assetId",), "studio-" + "0" * 64),
        (("offerId",), FAKE),
        (("policy", "@id"), FAKE),
        (("policy", "@type"), "Set"),
        (("policy", "permission", 0, "action"), "transfer"),
        (("policy", "permission"), WIRE["offer"]["policy"]["permission"] * 2),
        (("extra",), 1),
        (("policy",), DEL),
        (("assetId",), DEL),
    ],
)
def test_request_rejects(path, v):
    w = wire()
    put(w["offer"], path, v)
    before = copy.deepcopy(w)
    with pytest.raises(OfferError):
        agreements.request(w["offer"])
    assert w == before


def test_verify_real_wire():
    w = wire()
    r = call(w)
    assert w == WIRE
    assert r["agreementId"] == "3a73e36a-e6cf-4b45-a700-2fb030d08f8c"
    assert r["buyerAgreementId"] == WIRE["buyer"]["contractAgreementId"]
    assert r["supplierAgreementId"] == WIRE["supplier"]["contractAgreementId"]
    assert r["buyerNegotiationId"] == WIRE["buyer"]["@id"]
    assert r["supplierNegotiationId"] == WIRE["supplier"]["@id"]
    assert r["contractSigningDate"] == 1797803274 and "@id" not in r["policy"]


PERM = WIRE["buyerById"]["policy"]["odrl:permission"]
HOSTILE = [
    "https://w3id.org/dspace/2025/1/context.jsonld",
    "https://w3id.org/edc/dspace/v0.0.1",
    {
        "@vocab": "https://evil.example/ns/",
        "edc": "https://evil.example/ns/",
        "odrl": "http://www.w3.org/ns/odrl/2/",
    },
]


@pytest.mark.parametrize(
    "arg,path,v",
    [
        ("buyer", ("state",), "TERMINATED"),
        ("supplier", ("type",), "CONSUMER"),
        ("buyer", ("counterPartyId",), "buyer"),
        ("supplier", ("counterPartyAddress",), "http://evil/"),
        ("buyer", ("protocol",), "dataspace-protocol-http"),
        ("buyer", ("callbackAddresses",), [{}]),
        ("buyer", ("createdAt",), "1797803274308"),
        ("buyer", ("createdAt",), 1797803274308.0),
        ("supplier", ("createdAt",), True),
        ("buyer", ("assetId",), "studio-" + "0" * 64),
        ("buyer", ("@id",), FAKE),
        ("supplier", ("correlationId",), FAKE),
        ("buyer", ("correlationId",), WIRE["buyer"]["@id"]),
        ("buyer", ("contractAgreementId",), FAKE),
        ("buyer", ("contractAgreementId",), DEL),
        ("supplier", ("contractAgreementId",), WIRE["buyer"]["contractAgreementId"]),
        ("buyer", ("@context",), HOSTILE),
        ("supplier", ("@context",), DEL),
        ("buyer", ("@id",), DEL),
        ("buyer", ("extra",), 1),
        ("buyerById", ("@id",), FAKE),
        ("supplierByNeg", ("@id",), WIRE["buyerById"]["@id"]),
        ("buyerById", ("agreementId",), FAKE),
        ("supplierByNeg", ("agreementId",), FAKE),
        ("buyerById", ("contractSigningDate",), "1797803274"),
        ("supplierById", ("contractSigningDate",), 1797803274.0),
        ("buyerByNeg", ("contractSigningDate",), 1797803275),
        ("buyerById", ("consumerId",), "supplier"),
        ("supplierById", ("providerId",), "buyer"),
        ("buyerById", ("claims",), {"x": 1}),
        ("buyerById", ("assetId",), "studio-" + "0" * 64),
        ("buyerById", ("@context",), HOSTILE),
        ("supplierByNeg", ("extra",), 1),
        ("buyerById", ("policy", "@id"), "not-a-uuid"),
        ("buyerById", ("policy", "@type"), "odrl:Offer"),
        ("buyerById", ("policy", "odrl:permission"), [PERM, PERM]),
        ("buyerById", ("policy", "odrl:permission"), []),
        (
            "buyerByNeg",
            ("policy", "odrl:permission", "odrl:action", "@id"),
            "odrl:read",
        ),
        (
            "supplierById",
            ("policy", "odrl:permission", "odrl:constraint", "odrl:rightOperand"),
            "denied",
        ),
        ("supplierByNeg", ("policy", "odrl:prohibition"), [PERM]),
        ("buyerById", ("policy", "odrl:obligation"), [PERM]),
        ("buyerById", ("policy", "odrl:assignee"), "denied"),
        ("supplierById", ("policy", "odrl:target", "@id"), "studio-" + "0" * 64),
        ("buyerById", ("policy",), DEL),
        ("buyerById", ("policy", "extra"), 1),
        ("offer", ("offerId",), FAKE),
        ("offer", ("participantId",), "buyer"),
    ],
)
def test_verify_rejects(arg, path, v):
    w = wire()
    put(w[arg], path, v)
    before = copy.deepcopy(w)
    with pytest.raises(OfferError):
        call(w)
    assert w == before


@pytest.mark.parametrize("arg", AGRS)
@pytest.mark.parametrize("v", [None, {}, [], "", 0])
def test_missing_agreement(arg, v):
    w = wire()
    w[arg] = v
    with pytest.raises(OfferError):
        call(w)


def test_denied_negotiation_rejected():
    w = wire()
    w["buyer"] = w["denied"]
    with pytest.raises(OfferError):
        call(w)


def _sign(w, s):
    for k in AGRS:
        w[k]["contractSigningDate"] = s


@pytest.mark.parametrize(
    "s,ok",
    [
        (1797803273, True),
        (1797803272, False),
        (1797803274 + 3600, True),
        (1797803274 + 3602, False),
    ],
)
def test_signing_window(s, ok):
    w = wire()
    _sign(w, s)
    if ok:
        assert call(w)["contractSigningDate"] == s
    else:
        with pytest.raises(OfferError):
            call(w)


def test_signing_earlier_than_later_negotiation_by_over_1s():
    w = wire()
    w["supplier"]["createdAt"] = w["buyer"]["createdAt"]
    w["buyer"]["createdAt"] = 1797803276000
    with pytest.raises(OfferError):
        call(w)


# --- the end of access -------------------------------------------------------

UNTIL = "2027-01-31T12:00:00Z"
LIMIT = {
    "odrl:leftOperand": {"@id": "odrl:dateTime"},
    "odrl:operator": {"@id": "odrl:lteq"},
    "odrl:rightOperand": UNTIL,
}


def limited(*agreed):
    """The trace with an end of access: in the offer, and in these agreements."""
    w = wire()
    w["offer"]["policy"]["permission"] = agreements.offers.offered(UNTIL)
    for name in agreed:
        rule = w[name]["policy"]["odrl:permission"]
        rule["odrl:constraint"] = [rule["odrl:constraint"], dict(LIMIT)]
    return w


def test_the_end_goes_from_the_offer_into_the_request_and_the_agreement():
    w = limited(*AGRS)
    rule = agreements.request(w["offer"])["policy"]["odrl:permission"][0]
    assert rule["odrl:constraint"][1] == LIMIT
    assert call(w)["policy"]["odrl:permission"] == agreements.offers.permission(UNTIL)


@pytest.mark.parametrize("missing", AGRS)
def test_an_agreement_that_lost_the_end_is_refused(missing):
    with pytest.raises(OfferError):
        call(limited(*(a for a in AGRS if a != missing)))


def test_an_agreement_with_another_end_or_an_unasked_one_is_refused():
    w = limited(*AGRS)
    for a in AGRS:
        rule = w[a]["policy"]["odrl:permission"]
        rule["odrl:constraint"][1]["odrl:rightOperand"] = "2028-01-31T12:00:00Z"
    with pytest.raises(OfferError):
        call(w)
    w = limited(*AGRS)
    w["offer"] = wire()["offer"]
    with pytest.raises(OfferError):
        call(w)


@pytest.mark.parametrize(
    "path,v",
    [
        ((1, "rightOperand"), "tomorrow"),
        ((1, "rightOperand"), None),
        ((1, "rightOperand"), {"@value": UNTIL}),
        ((1, "operator"), "gteq"),
        ((1, "leftOperand"), "odrl:purpose"),
        ((1,), "x"),
        ((0, "rightOperand"), "denied"),
    ],
)
def test_a_request_repeats_no_other_rule(path, v):
    w = limited()
    put(w["offer"]["policy"]["permission"][0]["constraint"], path, v)
    with pytest.raises(OfferError):
        agreements.request(w["offer"])
    w = limited()
    w["offer"]["policy"]["permission"][0]["constraint"] *= 2
    with pytest.raises(OfferError):
        agreements.request(w["offer"])
