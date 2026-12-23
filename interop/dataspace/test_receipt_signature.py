# SPDX-License-Identifier: MPL-2.0
"""Offline tests for signed inspection receipts (no network, no services)."""

import base64
import copy
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parent))

from inspection import claims  # noqa: E402
from inspection import signature as S  # noqa: E402
from inspection.claims import Refused  # noqa: E402
from test_receipt import binding, NOW  # noqa: E402

KEY = Ed25519PrivateKey.generate()
OTHER = Ed25519PrivateKey.generate()
PEM, OPEM = S.public(KEY), S.public(OTHER)
FP, OFP = claims.sha(PEM), claims.sha(OPEM)


@pytest.fixture(scope="module")
def b():
    return binding()


def sign(b, key=KEY, now=NOW):
    return S.sign(key, b, b["pins"], now=now)


def verify(raw, b, pem=PEM, trusted=FP, forbidden=(), now=NOW):
    return S.verify(raw, b, pem, trusted=trusted, forbidden=set(forbidden), now=now)


def refused(reason, fn, *a, **k):
    with pytest.raises(Refused, match=reason):
        fn(*a, **k)


def resign(raw, mutate, key=KEY):
    env = claims.parse(raw)
    mutate(env["body"])
    env["signature"] = key.sign(S.DOMAIN + claims.canonical(env["body"])).hex()
    return claims.canonical(env)


def rebuild(b, a=None, tr=None, policy=None):
    return claims.evidence(
        b["pins"], a or b["agreement"], tr or b["transfer"], policy or b["policy"]
    )


def test_roundtrip(b):
    body = verify(sign(b), b)
    assert body["signerSha256"] == FP and body["issuedAt"] == NOW
    assert body["expiresAt"] == NOW + S.MAX_AGE


def test_wrong_expected_binding(b):
    other = copy.deepcopy(b)
    other["agreementSha256"] = "0" * 64
    refused("wrong-binding", verify, sign(b), other)


@pytest.mark.parametrize(
    "delta,ok", [(-30, True), (-31, False), (599, True), (600, False)]
)
def test_time_window(b, delta, ok):
    raw = sign(b)
    if ok:
        verify(raw, b, now=NOW + delta)
    else:
        refused("future" if delta < 0 else "stale", verify, raw, b, now=NOW + delta)


def test_a_receipt_is_not_signed_before_its_contract(b):
    for ahead in (0, S.MAX_SKEW):  # the date comes from the supplier's clock
        nb = rebuild(b, a=dict(b["agreement"], contractSigningDate=NOW + ahead))
        verify(S.sign(KEY, nb, nb["pins"], now=NOW), nb, now=NOW)
    fb = rebuild(b, a=dict(b["agreement"], contractSigningDate=NOW + S.MAX_SKEW + 1))
    refused("precedes-evidence", S.sign, KEY, fb, fb["pins"], now=NOW)


def test_wrong_order_pins(b):
    obs = dict(b["pins"], orderSha256="0" * 64)
    refused("pins-mismatch", S.sign, KEY, b, obs, now=NOW)


def test_wrong_party(b):
    nb = copy.deepcopy(b)
    nb["parties"] = {"buyer": "supplier", "supplier": "buyer"}
    refused("wrong-recipient", sign, nb)


def test_policy_tamper(b):
    nb = copy.deepcopy(b)
    nb["policyVersion"] = "tampered"
    with pytest.raises(Refused):
        sign(nb)


@pytest.mark.parametrize(
    "pem,trusted,forbidden,reason",
    [
        (OPEM, FP, (), "signer-pin"),
        (OPEM, OFP, (), "signer-pin"),
        (PEM, OFP, (), "signer-pin"),
        (PEM, FP, (FP,), "forbidden-signer"),
        (PEM, "XYZ", (), "input-type"),
    ],
)
def test_verification_key(b, pem, trusted, forbidden, reason):
    refused(reason, verify, sign(b), b, pem=pem, trusted=trusted, forbidden=forbidden)


def test_noncanonical_pem(b):
    pem = PEM.replace(b"\n", b"\r\n")
    refused(
        "key-noncanonical|signer-pin",
        verify,
        sign(b),
        b,
        pem=pem,
        trusted=claims.sha(pem),
    )


@pytest.mark.parametrize(
    "sig",
    [
        lambda s: s.upper(),
        lambda s: base64.b64encode(bytes.fromhex(s)).decode(),
        lambda s: s[:-2],
        lambda s: s[:-1] + "g",
        lambda s: 7,
    ],
)
def test_malformed_signature(b, sig):
    env = claims.parse(sign(b))
    env["signature"] = sig(env["signature"])
    refused("signature-shape", verify, claims.canonical(env), b)


def test_flipped_signature(b):
    env = claims.parse(sign(b))
    s = env["signature"]
    env["signature"] = ("0" if s[0] != "0" else "1") + s[1:]
    refused("bad-signature", verify, claims.canonical(env), b)


def test_unsigned_body_mutation(b):
    env = claims.parse(sign(b))
    env["body"]["issuedAt"] += 1
    refused("bad-signature", verify, claims.canonical(env), b)


@pytest.mark.parametrize(
    "mutate,reason",
    [
        (
            lambda d: d.update(inspection=dict(d["inspection"], passed=False)),
            "inspection",
        ),
        (lambda d: d.update(operationId="0" * 64), "operation-id"),
        (lambda d: d.update(receiptId="0" * 64), "receipt-id"),
        (lambda d: d.update(expiresAt=d["expiresAt"] + 1), "time-shape"),
        (lambda d: d.update(issuedAt=True), "time-shape"),
        (lambda d: d.update(scope="partial"), "schema"),
        (lambda d: d.update(schema="studio-receipt/1"), "schema"),
        (lambda d: d.pop("scope"), "body-shape"),
        (lambda d: d.update(extra=1), "body-shape"),
    ],
)
def test_signed_body_mutation(b, mutate, reason):
    refused(reason, verify, resign(sign(b), mutate), b)


def test_malformed_envelope(b):
    raw = sign(b)
    env = claims.parse(raw)
    refused("envelope-shape", verify, claims.canonical(dict(env, x=1)), b)
    env2 = dict(env)
    env2.pop("alg")
    refused("envelope-shape", verify, claims.canonical(env2), b)
    refused("alg", verify, claims.canonical(dict(env, alg="EdDSA")), b)
    for bad in (b"", b"not json", b"[]", raw + b" ", b"\xff" + raw):
        with pytest.raises(Refused):
            verify(bad, b)
    refused("input-type", verify, raw.decode(), b)


def test_duplicate_members(b):
    raw = sign(b)
    assert raw.startswith(b'{"alg"')
    dup = raw.replace(b'{"alg":"Ed25519"', b'{"alg":"Ed25519","alg":"Ed25519"', 1)
    with pytest.raises(Refused):
        verify(dup, b)


def test_resend_is_stateless(b):
    raw = sign(b)
    assert verify(raw, b) == verify(raw, b, now=NOW + 5)


def test_a_receipt_of_the_former_format_is_refused(b):
    """Both the name and what is signed changed, so neither can pass for the other."""
    env = claims.parse(sign(b))
    env["body"]["schema"] = "studio-receipt/1"
    text = b"studio-receipt/1\x00signed-body\x00" + claims.canonical(env["body"])
    env["signature"] = KEY.sign(text).hex()
    refused("bad-signature", verify, claims.canonical(env), b)


def test_a_genuine_receipt_is_not_yet_a_right_one(b):
    raw, other = sign(b), copy.deepcopy(b)
    other["transfer"]["transferId"] = "ddeb3075-0a93-4a51-a60c-5416c5146345"
    trust = dict(trusted=FP, forbidden=set(), now=NOW)
    assert S.genuine(raw, PEM, **trust)["binding"] == b
    refused("wrong-binding", verify, raw, other)
    refused("signer-pin", S.genuine, raw, OPEM, **trust)
    refused("stale", S.genuine, raw, PEM, **dict(trust, now=NOW + S.MAX_AGE))


def test_sign_twice(b):
    r1, r2 = sign(b), sign(b)
    assert r1 == r2
    r3 = sign(b, now=NOW + 60)
    b1, b3 = verify(r1, b), verify(r3, b, now=NOW + 60)
    assert r1 != r3 and b1["receiptId"] == b3["receiptId"]
    assert b1["operationId"] == b3["operationId"]
