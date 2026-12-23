# SPDX-License-Identifier: MPL-2.0
"""Signed inspection receipts (Ed25519). No I/O, no replay state."""

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .claims import canonical, parse, sha, digest, require, Refused, WHEEL, evidence
from .attest import fingerprint

SCHEMA = "studio-receipt/2"
ALG = "Ed25519"
DOMAIN = b"studio-receipt/2\x00signed-body\x00"
MAX_AGE = 600
MAX_SKEW = 30
PARTIES = {"buyer": "buyer", "supplier": "supplier"}
INSPECTION = {
    "passed": True,
    "version": "idta-smt==1.0.0",
    "wheelSha256": WHEEL,
    "isolated": True,
    "probeSha256": fingerprint(),
}
ENV_KEYS = {"body", "signerSha256", "alg", "signature"}
BODY_KEYS = {
    "schema",
    "scope",
    "receiptId",
    "operationId",
    "binding",
    "inspection",
    "issuedAt",
    "expiresAt",
    "signerSha256",
}
BIND_KEYS = {
    "pins",
    "parties",
    "agreement",
    "transfer",
    "agreementSha256",
    "policy",
    "policyVersion",
    "policySha256",
}


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _hex64(v):
    return (
        isinstance(v, str) and len(v) == 64 and all(c in "0123456789abcdef" for c in v)
    )


def _same(a, b):
    try:
        return canonical(a) == canonical(b)
    except Exception:
        return False


def public(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def _check_binding(binding):
    require(isinstance(binding, dict) and set(binding) == BIND_KEYS, "binding-shape")
    require(_same(binding["parties"], PARTIES), "wrong-recipient")
    try:
        rebuilt = evidence(
            binding["pins"],
            binding["agreement"],
            binding["transfer"],
            binding["policy"],
        )
    except Refused:
        raise
    except Exception:
        raise Refused("binding-rebuild") from None
    require(_same(rebuilt, binding), "binding-mismatch")


def _check_time(binding, issued):
    a = binding["agreement"]
    require(isinstance(a, dict), "binding-shape")
    signed = a.get("contractSigningDate")
    require(_int(signed), "binding-time")
    # The supplier's clock gave the date of the contract, the buyer's signs this.
    require(signed <= issued + MAX_SKEW, "precedes-evidence")


def sign(key: Ed25519PrivateKey, binding: dict, observed: dict, *, now: int) -> bytes:
    require(isinstance(key, Ed25519PrivateKey), "key-type")
    require(_int(now), "time-type")
    require(isinstance(binding, dict) and "pins" in binding, "binding-shape")
    require(_same(observed, binding["pins"]), "pins-mismatch")
    _check_binding(binding)
    _check_time(binding, now)
    signer = sha(public(key))
    op = digest(binding)
    body = {
        "schema": SCHEMA,
        "scope": "full-product",
        "receiptId": digest({"operationId": op, "signerSha256": signer}),
        "operationId": op,
        "binding": binding,
        "inspection": dict(INSPECTION),
        "issuedAt": now,
        "expiresAt": now + MAX_AGE,
        "signerSha256": signer,
    }
    sig = key.sign(DOMAIN + canonical(body))
    return canonical(
        {"body": body, "signerSha256": signer, "alg": ALG, "signature": sig.hex()}
    )


def verify(
    raw: bytes,
    expected: dict,
    public_pem: bytes,
    *,
    trusted: str,
    forbidden: set,
    now: int,
) -> dict:
    """The body of a genuine and fresh receipt for exactly the `expected` exchange."""
    body = genuine(raw, public_pem, trusted=trusted, forbidden=forbidden, now=now)
    same = isinstance(expected, dict) and _same(body["binding"], expected)
    require(same, "wrong-binding")
    return body


def genuine(
    raw: bytes, public_pem: bytes, *, trusted: str, forbidden: set, now: int
) -> dict:
    """The body of a receipt that the pinned key signed just now, about any exchange.

    Only for keeping one that arrived. It proves nothing before `verify` has compared
    it with one's own records.
    """
    require(isinstance(raw, bytes) and isinstance(public_pem, bytes), "input-type")
    require(_int(now) and _hex64(trusted), "input-type")
    require(
        isinstance(forbidden, (set, frozenset))
        and all(_hex64(x) for x in forbidden)
        and trusted not in forbidden,
        "forbidden-signer",
    )
    try:
        env = parse(raw)  # rejects duplicate keys
    except Refused:
        raise
    except Exception:
        raise Refused("malformed") from None
    require(isinstance(env, dict) and set(env) == ENV_KEYS, "envelope-shape")
    require(_same(env, None) is False and canonical(env) == raw, "noncanonical")
    require(env["alg"] == ALG, "alg")
    s = env["signature"]
    require(
        isinstance(s, str)
        and len(s) == 128
        and all(c in "0123456789abcdef" for c in s),
        "signature-shape",
    )

    fp = sha(public_pem)
    require(fp == trusted and env["signerSha256"] == fp, "signer-pin")
    require(fp not in forbidden, "forbidden-signer")
    try:
        pub = serialization.load_pem_public_key(public_pem)
    except Exception:
        raise Refused("key-load") from None
    require(isinstance(pub, Ed25519PublicKey), "key-type")
    require(
        public_pem
        == pub.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ),
        "key-noncanonical",
    )

    body = env["body"]
    require(isinstance(body, dict) and set(body) == BODY_KEYS, "body-shape")
    try:
        pub.verify(bytes.fromhex(s), DOMAIN + canonical(body))
    except (InvalidSignature, ValueError):
        raise Refused("bad-signature") from None

    require(body["schema"] == SCHEMA and body["scope"] == "full-product", "schema")
    require(body["signerSha256"] == fp, "signer-pin")
    require(_same(body["inspection"], INSPECTION), "inspection")
    issued, exp = body["issuedAt"], body["expiresAt"]
    require(_int(issued) and _int(exp) and exp == issued + MAX_AGE, "time-shape")
    require(issued - now <= MAX_SKEW, "future")
    require(now - issued <= MAX_AGE and now < exp, "stale")

    binding = body["binding"]
    _check_binding(binding)
    _check_time(binding, issued)
    op = digest(binding)
    require(body["operationId"] == op, "operation-id")
    require(
        body["receiptId"] == digest({"operationId": op, "signerSha256": fp}),
        "receipt-id",
    )
    return body
