# SPDX-License-Identifier: MPL-2.0
"""What one company can prove alone, against the recordings of the real connectors.

The checks of both sides together are the yardstick: each side alone has to come to the
same agreement and the same transfer, without what only the partner can see.
"""

import base64
import json
import tempfile
from pathlib import Path

import pytest

import agreements
import inspector
import offers
import pull_checks
import receipts
import registry
import wire
from offers import OfferError
from inspection.claims import Refused, canonical
from runtime import LabError
from test_agreements import FAKE, call, wire as contract
from test_offers import PRD, REV, catalog
from test_pull_checks import TOK, run, wire as transfer
from test_registry import W, registered
from transport import TransportError

SIDES = "buyer", "supplier"


# --- the agreement -----------------------------------------------------------


def own(side, w):
    asset = w["offer"]["assetId"]
    reads = w[side], w[f"{side}ById"], w[f"{side}ByNeg"]
    return agreements.own(side, asset, None, *reads)


@pytest.mark.parametrize("side", SIDES)
def test_each_side_alone_sees_the_agreement_both_see(side):
    both, alone = call(contract()), own(side, contract())
    partner = "supplier" if side == "buyer" else "buyer"
    assert f"{partner}AgreementId" not in alone  # only the partner knows it
    for key in set(alone) - {"policy"}:
        assert alone[key] == both[key], key
    assert alone["policy"]["odrl:permission"] == both["policy"]["odrl:permission"]


@pytest.mark.parametrize("side", SIDES)
@pytest.mark.parametrize(
    "part,key,value",
    [
        ("", "state", "TERMINATED"),
        ("", "type", "OTHER"),
        ("", "counterPartyId", "denied"),
        ("", "assetId", "studio-" + "0" * 64),
        ("", "contractAgreementId", FAKE),
        ("", "createdAt", 1797803274000 + 31_000),  # signed before it was asked for
        ("", "createdAt", 1797803274000 - 3601_000),
        ("", "extra", 1),
        ("ById", "agreementId", FAKE),
        ("ByNeg", "agreementId", FAKE),
        ("ById", "assetId", "studio-" + "0" * 64),
        ("ById", "contractSigningDate", 1),
    ],
)
def test_an_agreement_that_does_not_fit_is_refused(side, part, key, value):
    w = contract()
    w[side + part][key] = value
    with pytest.raises(OfferError):
        own(side, w)


@pytest.mark.parametrize("side", SIDES)
def test_one_negotiation_cannot_be_its_own_partner(side):
    w = contract()
    w[side]["correlationId"] = w[side]["@id"]
    with pytest.raises(OfferError):
        own(side, w)


def test_the_records_of_one_side_are_not_those_of_the_other():
    w = contract()
    for mine, other in (SIDES, SIDES[::-1]):
        reads = w[other], w[f"{other}ById"], w[f"{other}ByNeg"]
        with pytest.raises(OfferError):
            agreements.own(mine, w["offer"]["assetId"], None, *reads)


# --- the transfer ------------------------------------------------------------


def test_each_side_alone_sees_the_transfer_both_see():
    w = transfer()
    both, _ = run(transfer())
    alone, secret = pull_checks.mine(w["agreement"], w["buyer"], w["entry"], w["edr"])
    assert alone == both and secret.reveal() == TOK
    seen = pull_checks.theirs(w["agreement"], [w["supplier"]])
    assert seen["copies"] == [w["supplier"]["@id"]]
    for key in ("transferId", "agreementId", "assetId", "transferType"):
        assert seen[key] == both[key]


def test_a_supplier_accepts_copies_of_one_request_only():
    w = transfer()
    one = w["supplier"]
    copy = one | {"@id": FAKE, "state": "TERMINATED"}
    got = pull_checks.theirs(w["agreement"], [one, copy])
    assert got["copies"] == sorted([one["@id"], FAKE])
    with pytest.raises(OfferError):
        pull_checks.theirs(w["agreement"], [one, copy | {"correlationId": one["@id"]}])
    with pytest.raises(OfferError):
        pull_checks.theirs(w["agreement"], [])


@pytest.mark.parametrize(
    "key,value",
    [
        ("type", "CONSUMER"),
        ("assetId", "studio-" + "0" * 64),
        ("contractId", FAKE),
        ("transferType", "HttpData-PUSH"),
        ("correlationId", "f8098928-edde-4f62-a5d4-749312fca697"),  # its own id
        ("@id", "x"),
    ],
)
def test_a_transfer_that_does_not_fit_is_refused_by_the_supplier(key, value):
    w = transfer()
    w["supplier"][key] = value
    with pytest.raises(OfferError):
        pull_checks.theirs(w["agreement"], [w["supplier"]])


@pytest.mark.parametrize(
    "part,key,value",
    [
        ("buyer", "state", "TERMINATED"),
        ("buyer", "type", "PROVIDER"),
        ("buyer", "contractId", FAKE),
        ("buyer", "assetId", "studio-" + "0" * 64),
        ("buyer", "stateTimestamp", 1),
        ("entry", "transferProcessId", FAKE),
        ("entry", "providerId", "denied"),
        ("entry", "assetId", "studio-" + "0" * 64),
        ("edr", "endpoint", "http://evil/public"),
        ("edr", "authorization", ""),
    ],
)
def test_a_transfer_that_does_not_fit_is_refused_by_the_buyer(part, key, value):
    w = transfer()
    w[part][key] = value
    with pytest.raises(OfferError) as told:
        pull_checks.mine(w["agreement"], w["buyer"], w["entry"], w["edr"])
    assert TOK not in str(told.value)


# --- what is on offer --------------------------------------------------------


def test_a_buyer_reads_the_product_out_of_the_catalogue():
    assert offers.described(catalog(), REV) == (PRD, None)
    assert offers.described(catalog(), "0" * 64) is None
    assert offers.described(catalog() | {"dataset": []}, REV) is None
    single = catalog()
    single["dataset"] = single["dataset"][0]
    assert offers.described(single, REV) == (PRD, None)


@pytest.mark.parametrize("harm", ("twice", "no policy", "two rules", "text", "none"))
def test_a_catalogue_that_is_not_clear_is_refused(harm):
    cat = catalog()
    (one,) = cat["dataset"]
    if harm == "twice":
        cat["dataset"] = [one, one]
    elif harm == "no policy":
        del one["hasPolicy"]
    elif harm == "two rules":
        one["hasPolicy"][0]["permission"] *= 2
    else:
        cat = {"dataset": "x"} if harm == "text" else None
    with pytest.raises(OfferError):
        offers.described(cat, REV)


def test_a_buyer_learns_the_revision_from_the_registry():
    t = registered()
    entry, revision = registry.seen(t, W["id"])
    assert entry["id"] == W["id"] and revision == registry._rev(W)
    t.db.clear()
    assert registry.seen(t, W["id"]) == (None, None)


def test_an_entry_the_registry_does_not_find_again_is_refused():
    t = registered()
    t.over["POST"] = 200, {}, b'{"result": []}'
    with pytest.raises(registry.RegistryError):
        registry.seen(t, W["id"])


# --- the suppliers end for receipts ------------------------------------------


@pytest.mark.parametrize(
    "got",
    (
        [],
        {"state": "held"},
        {"state": "lost", "receipt": {}},
        {"state": "held", "receipt": "x"},
        {"state": "held", "receipt": {}, "extra": 1},
    ),
)
def test_an_answer_about_a_receipt_must_be_whole(got):
    with pytest.raises(Refused):
        receipts.answer(got)
    assert receipts.answer(None) is None
    assert receipts.answer({"state": "held", "receipt": {"a": 1}}) == (
        "held",
        canonical({"a": 1}),
    )


@pytest.mark.parametrize("rid", ("", "x", "../a", "A" * 64, "0" * 63, 7, None))
def test_the_desk_looks_up_nothing_but_receipt_ids(rid):
    desk = receipts.Desk(None, b"", "", frozenset())  # it would fail on any look
    assert desk.look(rid) is None


# --- the buyers inspection as a service --------------------------------------


class Box:
    public_pem = b"-----BEGIN PUBLIC KEY-----"

    def __init__(self):
        self.asked, self.broken = [], False

    def _did(self, *what):
        if self.broken:
            raise LabError("no container")
        self.asked.append(what)

    def hold(self, order):
        self._did("hold", order)
        return "digest"

    def candidate(self, product, order):
        self._did("candidate", product, order)
        return {"revision": "r"}

    def inspect(self, product, binding):
        self._did("inspect", product, binding)
        return {"envelope": {}, "inspection": {}}


@pytest.fixture
def box():
    made = Box()
    with tempfile.TemporaryDirectory(dir="/tmp") as short:  # a socket path is short
        where = Path(short).resolve() / "i"
        listener = inspector.serve(made, where)
        made.far = inspector.Remote(f"unix://{where}")
        yield made
        listener.stop()


def test_the_inspector_gets_exactly_what_was_given(box):
    raw = bytes(range(256))
    assert box.far.public_pem == Box.public_pem
    assert box.far.hold(raw) == "digest"
    assert box.far.candidate(raw, "o") == {"revision": "r"}
    assert box.far.inspect(raw, {"a": 1})["envelope"] == {}
    assert box.asked == [
        ("hold", raw),
        ("candidate", raw, "o"),
        ("inspect", raw, {"a": 1}),
    ]


def test_an_inspection_that_cannot_run_is_tried_again_and_not_judged(box):
    box.broken = True
    with pytest.raises(TransportError, match="503"):
        box.far.inspect(b"x", {})


@pytest.mark.parametrize(
    "path,body",
    (
        ("/inspect", b"{}"),
        ("/inspect", b"not json"),
        ("/hold", json.dumps({"order": "***"}).encode()),
        ("/other", json.dumps({"order": base64.b64encode(b"x").decode()}).encode()),
    ),
)
def test_a_request_the_inspector_does_not_know_reaches_no_container(box, path, body):
    status, _, raw = wire.ask(box.far._where, "POST", path, body)
    assert status >= 400 and box.asked == [] and b"Traceback" not in raw
