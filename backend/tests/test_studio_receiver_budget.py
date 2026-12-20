# SPDX-License-Identifier: MPL-2.0
import copy

import pytest

from app.services.studio.writer_profiles import BASYX_JAVA, prepare_for_writer
from scripts import studio_interop as interop
from scripts import studio_readback as rb

from .test_studio_published import product

CODES = ("02017@1.2.2", "02017@1.1.2", "02050@1.0.1")


class FakeRepository(rb.Repository):
    def __init__(self, env):
        records = {
            (kind, r.get("id")): r
            for kind in interop.ROOTS
            for r in env.get(kind) or []
        }
        self.routes = {
            route: records[(kind, ident)] for kind, ident, route in interop._routes(env)
        }

    def json(self, route):
        return 200, copy.deepcopy(self.routes[route])


@pytest.mark.parametrize("code", CODES)
def test_retrieve_returns_original(code):
    expected, _ = prepare_for_writer(
        product(code)["environment"], BASYX_JAVA, "aasx-json"
    )
    snapshot = copy.deepcopy(expected)
    assert rb.retrieve(FakeRepository(expected), expected) == snapshot
    assert expected == snapshot


@pytest.mark.parametrize("code", CODES)
def test_retrieve_rejects_expanded_model(code):
    expected, _ = prepare_for_writer(
        product(code)["environment"], BASYX_JAVA, "aasx-json"
    )
    served = copy.deepcopy(expected)
    parent = "p" * 200000
    sm = served["submodels"][0]
    sm["idShort"] = parent
    sm["semanticId"] = {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": parent}] * 32,
    }
    with pytest.raises(interop.ComparisonLimit):
        rb.retrieve(FakeRepository(served), expected)


HUGE = 10**9


def small(short="x"):
    e = {k: [] for k in interop.ROOTS}
    e["submodels"] = [{"id": i, "idShort": short, "value": "v"} for i in "ab"]
    return e


@pytest.fixture
def limits(monkeypatch):
    def set_(normal=HUGE, reviewed=HUGE):
        monkeypatch.setattr(interop, "MAX_PATH_CHARS", normal)
        monkeypatch.setattr(interop, "MAX_REVIEWED_PATH_CHARS", reviewed)

    return set_


def total(limits, e):
    limits()
    return interop._bound_model(e, max_total=HUGE)


def test_default_exact_boundary(limits):
    t = total(limits, small())
    limits(normal=t)
    assert interop._bound_model(small()) == t
    limits(normal=t - 1)
    with pytest.raises(interop.ComparisonLimit):
        interop._bound_model(small())


def test_max_total_exact_boundary(limits):
    t = total(limits, small())
    limits(normal=t // 2, reviewed=t)
    assert interop._bound_model(small(), max_total=t) == t
    with pytest.raises(interop.ComparisonLimit):
        interop._bound_model(small(), max_total=t - 1)


def test_max_total_not_beyond_reviewed(limits):
    t = total(limits, small())
    limits(normal=t // 2, reviewed=t - 1)
    with pytest.raises(interop.ComparisonLimit):
        interop._bound_model(small(), max_total=t)


def test_per_record_limit_despite_high_total(limits):
    t = total(limits, small())
    limits(normal=t // 2 - 1)
    with pytest.raises(interop.ComparisonLimit):
        interop._bound_model(small(), max_total=HUGE)


def test_path_budget_levels(limits):
    t = total(limits, small())
    limits(normal=t, reviewed=2 * t)
    assert interop._path_budget(small()) == t
    limits(normal=t - 1, reviewed=t)
    assert interop._path_budget(small()) == t
    limits(normal=t // 2, reviewed=t - 1)
    with pytest.raises(interop.ComparisonLimit):
        interop._path_budget(small())


def test_combined_counts_not_multiplied(limits):
    t = total(limits, small())
    s = total(limits, small("xy"))
    limits(normal=s // 2, reviewed=t)
    assert interop._path_budget(small()) == t
    with pytest.raises(interop.ComparisonLimit):
        rb.retrieve(FakeRepository(small("xy")), small())


def test_ordinary_reviewed_not_eligible_for_larger(limits):
    t = total(limits, small())
    s = total(limits, small("xy"))
    limits(normal=t, reviewed=10 * s)
    assert interop._path_budget(small()) == t
    with pytest.raises(interop.ComparisonLimit):
        rb.retrieve(FakeRepository(small("xy")), small())


class Receiver:
    def __init__(self):
        self.calls = []

    def request(self, *args, **kwargs):
        self.calls.append(args)
        return 404, b""


def test_probe_oversized_before_network(limits):
    t = total(limits, small())
    limits(normal=t // 2, reviewed=t - 1)
    receiver = Receiver()
    with pytest.raises(interop.ComparisonLimit):
        interop.probe(receiver, {"environment": small()})
    assert receiver.calls == []
