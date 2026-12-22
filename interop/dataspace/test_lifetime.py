# SPDX-License-Identifier: MPL-2.0
"""What a worker makes of its own connector after that connector was started again."""

import copy

import pytest

import lifetime
import supplier as S
import worker as W
from app.services.exchange import operations
from app.services.exchange.store import Conflict
from offers import OfferError
from simulated import NEXT, SHELL, SIDES, Lab
from test_worker_connectors import received, together


@pytest.fixture
def lab(tmp_path, monkeypatch):
    return Lab(tmp_path, monkeypatch)


def current(company):
    with company.store.tx(False) as c:
        return operations.current_epoch(c, company.role)


@pytest.mark.parametrize("role", SIDES)
def test_a_connector_that_kept_its_records_needs_nobody(lab, role):
    """Whatever restarted, the marker is there, so the same exchange goes on."""
    lab.upto("buyer", "receive")
    company = getattr(lab, role)
    before = current(company)
    assert W.adopt(company.site) == []
    together(lab)
    received(lab)
    assert current(company) == before == lifetime.read(company.site.connector, role)


@pytest.mark.parametrize("role", SIDES)
def test_a_connector_without_its_records_waits_for_a_person(lab, role):
    lab.upto("buyer", "transfer")
    lab.edc.lose(role)
    company = getattr(lab, role)
    states = company.states()
    assert company.tick(wait=600)["reason"] == "not-adopted"
    assert company.states() == states
    W.adopt(company.site)
    assert current(company) == lifetime.read(company.site.connector, role) != NEXT


def test_no_catalogue_shows_the_marker(lab):
    lab.upto("buyer", "store")
    assert lifetime.ID in lab.edc.offered["assets"]
    assert lifetime.ID not in str(lab.edc.catalogue())


@pytest.mark.parametrize("role", SIDES)
def test_a_worker_that_died_after_marking_finishes_the_adoption(lab, monkeypatch, role):
    company = getattr(lab, role)
    lab.edc.lose(role)

    def die(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(operations, "open_epoch", die)
        with pytest.raises(KeyboardInterrupt):
            W.adopt(company.site)
    marked = lifetime.read(company.site.connector, role)
    assert marked and current(company) != marked
    assert company.tick()["reason"] == "not-adopted"
    W.adopt(company.site)
    assert current(company) == marked


def test_a_marker_the_connector_does_not_keep_is_not_adopted(lab):
    lab.edc.lose("supplier")
    before = current(lab.supplier)

    def forget(method, path):
        if (method, path) == ("POST", lifetime.PATH):
            lab.supplier.life = "0" * 64  # another worker's, or none of ours

    lab.edc.after = forget
    with pytest.raises(OfferError, match="not kept"):
        W.adopt(lab.supplier.site)
    assert current(lab.supplier) == before


def test_a_marker_that_was_retired_is_never_used_again(lab):
    old = copy.deepcopy(lab.supplier.assets)
    lab.edc.lose("supplier")
    W.adopt(lab.supplier.site)
    lab.edc.offered["assets"] = old  # an old copy of its database
    with pytest.raises(Conflict, match="already retired"):
        W.adopt(lab.supplier.site)
    assert lab.supplier.tick()["reason"] == "not-adopted"


@pytest.mark.parametrize("value", [None, 7, "", "A" * 64, "0" * 63])
def test_a_malformed_marker_stops_everything_but_withdrawal(lab, value):
    lab.supplier.life = value
    out = lab.supplier.tick()
    assert (out["kind"], out["reason"]) == (None, "connector")
    with pytest.raises(OfferError, match="malformed"):
        W.adopt(lab.supplier.site)


# --- an older copy of the connector's database ---------------------------------------


def test_an_offer_that_was_withdrawn_and_is_back_stops_the_supplier(lab):
    lab.exchange()
    older = copy.deepcopy(lab.edc.offered)
    lab.supplier.withdraw()
    lab.supplier.finish()
    lab.edc.offered = older
    out = lab.supplier.tick()
    assert (out["kind"], out["reason"]) == (None, "connector")
    assert "not the recorded ones" in out["error"]
    # It opens nothing meanwhile: the file itself stays withdrawn.
    lab.edc.tp["supplier"][next(iter(lab.edc.tp["supplier"]))]["state"] = "STARTED"
    (token,) = lab.edc.tokens.values()
    assert lab.edc.download({"Authorization": token})[0] == 403
    with pytest.raises(OfferError, match="not the recorded ones"):
        S._look(lab.supplier.site, current(lab.supplier))


def test_an_offer_that_is_missing_stops_the_supplier(lab):
    lab.upto("buyer", "store")
    lab.edc.offered["contractdefinitions"].clear()
    assert "not the recorded ones" in lab.supplier.tick()["error"]
    lab.supplier.withdraw()  # and a person can still close it
    lab.supplier.finish()


@pytest.mark.parametrize("kind", ["negotiate", "transfer"])
def test_a_contract_that_is_missing_stops_the_buyer(lab, kind):
    lab.upto("buyer", "receive")
    table = lab.edc.neg if kind == "negotiate" else lab.edc.tp
    kept = dict(table["buyer"])
    table["buyer"].clear()
    out = lab.buyer.tick()
    assert (out["kind"], out["reason"]) == (None, "connector")
    assert f"recorded {kind}" in out["error"]
    assert "receive" in lab.buyer.states()
    table["buyer"].update(kept)
    lab.buyer.do("receive")
    table["buyer"].clear()  # nothing depends on it any more
    lab.supplier.tick()
    lab.buyer.tick()


def test_an_offer_on_its_way_in_or_out_is_no_difference(lab, monkeypatch):
    """The worker died between the change on the connector and the record of it."""

    class Killed(BaseException):
        pass

    def die(*_a, **_k):
        raise Killed

    lab.upto("supplier", "offer")
    for step in ("offer", "withdraw"):
        if step == "withdraw":
            lab.supplier.withdraw()
        with monkeypatch.context() as m:
            m.setattr(W.claims.Claim, "finish", die)
            with pytest.raises(Killed):
                lab.supplier.tick()
        S._look(lab.supplier.site, current(lab.supplier))
        lab.supplier.do(step, wait=400)
    assert SHELL not in lab.services.registry.db
