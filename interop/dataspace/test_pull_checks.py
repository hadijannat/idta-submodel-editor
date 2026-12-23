# SPDX-License-Identifier: MPL-2.0
"""Fail-closed tests for pull_checks against a sanitized wire trace."""

import copy
import hashlib
import json
import pathlib
import sys
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import delivery  # noqa: E402
import pull_checks as pc  # noqa: E402
from offers import OfferError  # noqa: E402

RAW = json.loads(pathlib.Path(__file__).with_name("pull-wire.json").read_text())
TOK = "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJidXllciJ9.c2lnbmF0dXJlLWZha2UtMDE"
ALT = "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJvdGhlciJ9.c2lnbmF0dXJlLWZha2UtMDI"


@pytest.fixture(autouse=True)
def aud(monkeypatch):
    monkeypatch.setattr(delivery, "AUD", "http://supplier:8185/public")


def wire():
    w = copy.deepcopy(RAW)
    w["buyer"]["dataDestination"]["authorization"] = TOK
    w["supplier"]["dataDestination"]["authorization"] = TOK
    w["edr"]["authorization"] = TOK
    return w


def run(w):
    return pc.check(w["agreement"], w["buyer"], w["supplier"], w["entry"], w["edr"])


def bad(w, secret=TOK):
    with pytest.raises(OfferError) as e:
        run(w)
    assert secret not in str(e.value) and secret not in repr(e.value)


def test_valid_and_redacted():
    s, sec = run(wire())
    assert s["transferId"] == RAW["buyer"]["@id"]
    assert s["startedAt"] == 1797803891305
    assert sec.reveal() == TOK and TOK not in repr(sec) + str(sec) + repr(s)


@pytest.mark.parametrize("part", ["buyer", "supplier", "entry", "edr"])
def test_extra_and_missing_keys(part):
    w = wire()
    w[part]["extra"] = 1
    bad(w)
    w = wire()
    w[part].pop("assetId" if part != "edr" else "authType")
    bad(w)


@pytest.mark.parametrize("part", ["buyer", "supplier"])
def test_destination_keys(part):
    w = wire()
    w[part]["dataDestination"]["x"] = "y"
    bad(w)
    w = wire()
    w[part]["dataDestination"]["endpoint"] = "http://evil/public"
    bad(w)
    w = wire()
    w[part]["type"] = "OTHER"
    bad(w)


@pytest.mark.parametrize(
    "k",
    [
        "agreementId",
        "buyerAgreementId",
        "supplierAgreementId",
        "buyerNegotiationId",
        "supplierNegotiationId",
    ],
)
def test_agreement_ids(k):
    w = wire()
    w["agreement"][k] = "nope"
    bad(w)


def test_correlation():
    w = wire()
    w["buyer"]["correlationId"] = w["buyer"]["@id"]
    bad(w)
    w = wire()
    w["supplier"]["correlationId"] = "016d376f-db71-4f4c-b955-37e855486970"
    bad(w)
    w = wire()
    w["supplier"]["@id"] = w["buyer"]["@id"]
    bad(w)


def test_cross_links():
    w = wire()
    w["buyer"]["contractId"] = w["agreement"]["supplierAgreementId"]
    bad(w)
    w = wire()
    w["supplier"]["assetId"] = "studio-x"
    bad(w)
    for k, v in [
        ("providerId", "buyer"),
        ("transferProcessId", RAW["supplier"]["@id"]),
        ("agreementId", RAW["agreement"]["supplierAgreementId"]),
        ("contractNegotiationId", RAW["agreement"]["supplierNegotiationId"]),
    ]:
        w = wire()
        w["entry"][k] = v
        bad(w)


def test_edr_address():
    w = wire()
    w["edr"]["authType"] = "basic"
    bad(w)
    w = wire()
    w["edr"]["@type"] = "Other"
    bad(w)


def test_times():
    w = wire()
    w["entry"]["createdAt"] = w["buyer"]["stateTimestamp"] - 1
    bad(w)
    w = wire()
    w["buyer"]["stateTimestamp"] = 1797803273999
    bad(w)
    w = wire()
    w["supplier"]["stateTimestamp"] = 1797803891.0
    bad(w)
    w = wire()
    w["entry"]["createdAt"] = True
    bad(w)


@pytest.mark.parametrize("t", ["short", "a.b", "abc.def.ghi.jkl" * 2, 7, "A" * 9000])
def test_token_shape(t):
    w = wire()
    w["edr"]["authorization"] = t
    bad(w)


@pytest.mark.parametrize("part", ["buyer", "supplier", "edr"])
def test_token_mismatch(part):
    w = wire()
    d = w[part] if part == "edr" else w[part]["dataDestination"]
    d["authorization"] = ALT
    bad(w)
    bad(w, ALT)


BODY = b"payload-bytes"
DIG = hashlib.sha256(BODY).hexdigest()
HDR = {
    "Content-Type": "application/octet-stream",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Length": str(len(BODY)),
}


def recv(monkeypatch, status=200, h=None, body=BODY, size=len(BODY), boom=False):
    monkeypatch.setattr(delivery, "MAX", 1 << 20)
    monkeypatch.setattr(delivery, "proof", lambda k, t, r, p: "proof")

    def fetch(t, tok, pr):
        assert tok == TOK and pr == "proof"
        if boom:
            raise RuntimeError("leak " + tok)
        return status, HDR if h is None else h, body

    monkeypatch.setattr(delivery, "fetch", fetch)
    return pc.receive(object(), {}, pc.Secret(TOK), 1, DIG, size)


def rbad(monkeypatch, **kw):
    with pytest.raises(OfferError) as e:
        recv(monkeypatch, **kw)
    assert TOK not in str(e.value) and e.value.__cause__ is None
    assert e.value.__suppress_context__ or e.value.__context__ is None


def test_receive_ok(monkeypatch):
    assert recv(monkeypatch) == (BODY, {"sha256": DIG, "size": len(BODY)})


def test_receive_failures_redacted(monkeypatch):
    rbad(monkeypatch, boom=True)
    rbad(monkeypatch, status=206)
    with pytest.raises(OfferError):
        pc.receive(object(), {}, TOK, 1, DIG, len(BODY))


def test_tamper(monkeypatch):
    rbad(monkeypatch, body=b"payload-bytez")
    rbad(monkeypatch, body=BODY[:-1], size=len(BODY))
    rbad(monkeypatch, body=BODY.decode())


@pytest.mark.parametrize(
    "k,v",
    [
        ("Transfer-Encoding", "chunked"),
        ("Content-Encoding", "gzip"),
        ("Content-Range", "bytes 0-12/19"),
        ("Content-Type", "text/html"),
        ("X-Content-Type-Options", "sniff"),
        ("Cache-Control", "max-age=60"),
        ("Cache-Control", "no-store, public"),
    ],
)
def test_mime_and_no_store(monkeypatch, k, v):
    rbad(monkeypatch, h={**HDR, k: v})


def test_missing_no_store(monkeypatch):
    rbad(monkeypatch, h={k: v for k, v in HDR.items() if k != "Cache-Control"})


def test_duplicate_headers(monkeypatch):
    rbad(
        monkeypatch,
        h=list(HDR.items()) + [("content-type", "application/octet-stream")],
    )
    rbad(monkeypatch, h=[("Content-Type", 1)])
    rbad(monkeypatch, h=[("only-one",)])


@pytest.mark.parametrize("cl", ["", "-13", "+13", "13 ", "1e1", "١٣", "013", "14"])
def test_malformed_length(monkeypatch, cl):
    rbad(monkeypatch, h={**HDR, "Content-Length": cl})


@pytest.mark.parametrize("size", [0, -1, True, 1.0, (1 << 20) + 1])
def test_bad_size(monkeypatch, size):
    rbad(monkeypatch, size=size)
