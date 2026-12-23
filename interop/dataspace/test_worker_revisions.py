# SPDX-License-Identifier: MPL-2.0
"""Two revisions of one product through the worker.

The repository and registry code is the real one, against services that behave as
BaSyx and the registry did in the lab. The connectors are simulated.
"""

import copy
import time

import pytest

import buyer as B
import registry as G
import repository as R
import supplier as S
import worker as W
from app.services.exchange import claims, operations, progress
from app.services.exchange.store import Conflict
from inspection import claims as evidence
from simulated import LIFE, NEXT, Lab, approve
from test_replacement import MAIN, FakeBasyx, Killed, concept, postcode
from test_repository import interop, rb
from transport import TransportError

ORG = "supplier"


class Shop(Lab):
    """The supplier's side of the lab, with a repository that keeps content."""

    def __init__(self, tmp, patch):
        super().__init__(tmp, patch, repo=FakeBasyx())
        self.first, self.products = self.pins, {self.revision: self.product}
        self.store, self.blobs = self.supplier.store, self.supplier.blobs
        self.site, self.tick = self.supplier.site, self.supplier.tick

    def restart(self):
        self.edc.lose("supplier")
        self.supplier.life = NEXT

    def make(self, change):
        """Another reviewed package for the same order."""
        target = self.first["target"]
        got = rb.read_product(self.products[self.first["revision"]], "aasx", target)
        change(got.environment)
        text = rb.serialize(got.environment, "json", target)
        product = rb.pack(text, "json", got.parts)
        report = rb.inspect_receipt(product, "aasx", self.order)
        pins = evidence.snapshot(self.order, product, report)
        self.products[pins["revision"]] = product
        self.signer.known[product] = pins
        return pins

    def submit(self, pins, replaces, epoch=LIFE, **more):
        self.clock += 1
        args = self.products[pins["revision"]], pins
        approval = approve(pins, replaces, at=self.clock, **more)
        operations.submit(
            self.store, self.blobs, ORG, self.order, *args, approval, epoch, self.clock
        )

    def run(self, *kinds):
        out = [self.tick() for _ in kinds]
        assert [(o["kind"], o["outcome"]) for o in out] == [
            (k, "confirmed") for k in kinds
        ], out

    def stored(self, pins):
        """The repository has exactly this package. Changes nothing."""
        t, product = self.services.repository, self.products[pins["revision"]]
        keep = copy.deepcopy((t.db, t.files)), list(t.changes), t.kill
        t.kill = None
        try:
            R.store(t, product, self.order)
            return t.changes == keep[1]
        except rb.ReadbackError:
            return False
        finally:
            (t.db, t.files), t.changes, t.kill = keep

    def found(self, pins):
        return G._lookup(self.services.registry, pins["revision"], G.BUYER) != []

    def ops(self, pins):
        found = operations.history(self.store, ORG, pins["revision"])["operations"]
        return [(o["kind"], o["attempt"], o["state"]) for o in found]

    def stop(self, pins):
        self.clock += W.SETTLE
        with self.store.tx() as c:
            args = pins["revision"], "withdraw", {"why": "qa"}, LIFE, self.clock
            return operations.enqueue(c, ORG, *args)


@pytest.fixture
def shop(tmp_path, monkeypatch):
    return Shop(tmp_path, monkeypatch)


def test_a_new_revision_takes_the_shared_places(shop):
    a = shop.first
    shop.exchange()
    assert shop.stored(a) and shop.found(a)
    before = operations.history(shop.store, ORG, a["revision"])
    b = shop.make(postcode("52070"))
    shop.submit(b, a["revision"])
    shop.run("store", "discover", "offer")
    assert shop.stored(b) and not shop.stored(a)
    assert shop.found(b) and not shop.found(a)
    # What happened to the former revision stays on record, receipt included.
    assert operations.history(shop.store, ORG, a["revision"]) == before
    assert shop.outbox.count() == shop.inbox.count() == 1


def test_an_earlier_revision_is_brought_back(shop):
    a = shop.first
    shop.exchange()
    b = shop.make(postcode("52070"))
    shop.submit(b, a["revision"])
    shop.run("store", "discover", "offer")
    shop.submit(a, b["revision"], reason="wrong address")
    calls = len(shop.edc.sent)
    for _ in range(9):
        shop.tick()
    assert shop.stored(a) and shop.found(a) and not shop.found(b)
    assert ("store", 1, "confirmed") in shop.ops(a)
    assert ("discover", 1, "confirmed") in shop.ops(a)
    assert shop.edc.sent[calls:] == []  # the earlier offer still stands


def test_withdrawing_the_former_revision_leaves_the_new_one(shop):
    a = shop.first
    shop.exchange()
    b = shop.make(postcode("52070"))
    shop.submit(b, a["revision"])
    shop.run("store", "discover", "offer")
    shop.stop(a)
    out = [shop.tick(wait=60) for _ in range(6)]
    assert ("withdraw", "confirmed") in [(o["kind"], o["outcome"]) for o in out if o]
    assert shop.stored(b) and shop.found(b)


def test_a_replacement_that_was_cut_short_is_finished(shop):
    a = shop.first
    shop.exchange()
    b = shop.make(postcode("52070"))
    shop.submit(b, a["revision"])
    shop.services.repository.changes.clear()
    shop.services.repository.kill = 2
    with pytest.raises(Killed):
        shop.tick()
    shop.services.repository.kill = None
    assert shop.tick() is None  # its lease still runs
    shop.clock += W.TTL.get("store", 180) + operations.SKEW + 1
    shop.run("store", "discover")
    assert shop.stored(b) and shop.found(b)


def test_a_package_the_repository_cannot_keep_ends_the_step(shop, monkeypatch):
    a = shop.first
    shop.exchange()
    b = shop.make(postcode("52070"))
    shop.submit(b, a["revision"])
    real = rb.read_back

    def read_back(repo, product, *args, **kwargs):
        if product == shop.products[b["revision"]]:
            raise rb.ReadbackError("differs")
        return real(repo, product, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(rb, "read_back", read_back)
        out = shop.tick()
    assert (out["kind"], out["outcome"]) == ("store", "conflict")
    assert shop.stored(a) and shop.found(a)
    assert shop.tick() is None


def test_a_changed_shared_concept_never_reaches_the_repository(shop):
    a = shop.first
    shop.exchange()
    b = shop.make(concept)
    shop.submit(b, a["revision"])
    out = shop.tick()
    assert (out["kind"], out["outcome"], out["reason"]) == (
        "store",
        "waiting",
        "repository",
    )
    assert shop.stored(a) and shop.found(a)


def test_after_a_restart_the_former_revision_cannot_overwrite(shop):
    a = shop.first
    shop.exchange()
    b = shop.make(postcode("52070"))
    shop.submit(b, a["revision"])
    shop.run("store", "discover", "offer")
    shop.restart()
    W.adopt(shop.site)
    with pytest.raises(Conflict, match="out of date"):
        shop.submit(a, None, epoch=NEXT)
    assert shop.stored(b)


# --- what an independent review broke -------------------------------------------


@pytest.fixture
def pair(shop):
    """One revision in place, and its approved successor waiting to be stored."""
    shop.exchange()
    b = shop.make(postcode("52070"))
    shop.submit(b, shop.first["revision"])
    shop.services.repository.changes.clear()
    return shop, shop.first, b


def altering(shop, pins, patch):
    """The repository always changes one value of this package."""
    t = shop.services.repository
    real, bad = t.upload, shop.products[pins["revision"]]

    def upload(raw):
        status = real(raw)
        if status == 200 and raw == bad:
            for route, record in t.db.items():
                if route.startswith("/shells/"):
                    record["idShort"] = "altered"
        return status

    patch.setattr(t, "upload", upload)


def work(shop, times=6, wait=400):
    return [shop.tick(wait) for _ in range(times)]


@pytest.mark.parametrize("fault", ["kill", "lose"])
@pytest.mark.parametrize("at", range(1, 2 * (MAIN + 1) + 1))
def test_the_former_package_survives_any_interruption(pair, monkeypatch, fault, at):
    shop, a, b = pair
    altering(shop, b, monkeypatch)
    t = shop.services.repository
    setattr(t, fault, at)
    if fault == "kill":
        with pytest.raises(Killed):
            shop.tick()
    else:
        assert shop.tick()["reason"] == "outcome-unknown"
    t.kill = t.lose = None
    work(shop)
    assert shop.stored(a) and shop.ops(b) == [("store", 0, "conflict")]


@pytest.mark.parametrize("code", [400, 409, 500, 507])
def test_the_former_package_survives_a_refused_upload(pair, monkeypatch, code):
    shop, a, b = pair
    t = shop.services.repository
    real, bad = t.upload, shop.products[b["revision"]]
    monkeypatch.setattr(t, "upload", lambda raw: code if raw == bad else real(raw))
    assert shop.tick()["outcome"] == "conflict"
    assert shop.stored(a)


def test_the_former_package_is_only_called_back_when_it_was_read(pair, monkeypatch):
    shop, a, b = pair
    altering(shop, b, monkeypatch)
    with monkeypatch.context() as m:
        altering(shop, a, m)
        assert shop.tick()["outcome"] == "waiting"  # neither is held exactly
        assert shop.ops(b) == [("store", 0, "requested")]
    altering(shop, b, monkeypatch)
    work(shop)
    assert shop.stored(a) and shop.ops(b) == [("store", 0, "conflict")]


def test_a_lost_search_leaves_nothing_in_doubt(pair, monkeypatch):
    shop, _, b = pair
    shop.run("store")
    t = shop.services.registry
    real = t.request

    def request(method, url, body=b"", headers=None):
        if "/lookup/" in url:
            raise TransportError("no answer")
        return real(method, url, body, headers)

    with monkeypatch.context() as m:
        m.setattr(t, "request", request)
        assert shop.tick()["reason"] == "transport"  # and the step is free again
    work(shop, 3)
    assert shop.found(b)


def test_a_write_is_not_begun_when_the_lease_is_nearly_over(pair, monkeypatch):
    shop, a, b = pair
    real = R._present

    def present(*args):
        shop.clock += W.TTL["store"] - W.MARGIN
        return real(*args)

    with monkeypatch.context() as m:
        m.setattr(R, "_present", present)
        assert shop.tick()["outcome"] == "waiting"
    assert operations.standing(shop.store, ORG, b["revision"]) == (a["revision"], [])
    assert shop.stored(a)


def test_a_new_decision_cleans_up_what_another_left(pair, monkeypatch):
    shop, a, b = pair
    altering(shop, b, monkeypatch)
    shop.services.repository.kill = MAIN + 1  # after the upload
    with pytest.raises(Killed):
        shop.tick()
    shop.services.repository.kill = None
    shop.clock += 700
    shop.submit(a, b["revision"], reason="give it back")
    work(shop)
    assert shop.stored(a) and shop.found(a)


def test_a_package_nobody_can_hold_is_removed(shop, monkeypatch):
    altering(shop, shop.first, monkeypatch)
    assert shop.tick()["outcome"] == "conflict"
    left = shop.services.repository.db
    assert not [r for r in left if not r.startswith("/concept-descriptions/")]


def test_unknown_records_are_refused_unless_a_write_was_begun(pair):
    shop, _, b = pair
    db = shop.services.repository.db
    next(v for k, v in db.items() if k.startswith("/shells/"))["idShort"] = "theirs"
    before = dict(db)
    assert {o["outcome"] for o in work(shop, 3)} == {"waiting"}
    assert db == before and shop.ops(b) == [("store", 0, "requested")]


@pytest.mark.parametrize("answer", [TransportError("lost"), 503])
def test_one_unreadable_answer_is_not_a_difference(pair, monkeypatch, answer):
    shop, _, b = pair
    t = shop.services.repository
    real, lost = t.request, []

    def request(method, url, body=b"", headers=None):
        if method == "GET" and "POST" in t.changes and not lost:
            lost.append(url)
            if isinstance(answer, int):
                return answer, {}, b""
            raise answer
        return real(method, url, body, headers)

    monkeypatch.setattr(t, "request", request)
    assert shop.tick()["outcome"] == "waiting"
    work(shop, 3)
    assert lost and shop.stored(b) and shop.found(b)
    assert t.changes.count("POST") == 1


def test_an_approval_has_to_name_the_shell_of_the_package(pair):
    shop, a, b = pair
    c = shop.make(postcode("10115"))
    with pytest.raises(Conflict, match="another product"):
        shop.submit(c, b["revision"], shell="urn:other")
    with pytest.raises(Conflict, match="product is known"):
        shop.submit(c, None)
    shop.submit(c, None, shell="urn:other")  # a slip: refused by the worker
    out = [o for o in work(shop) if o and o["kind"] == "store"]
    assert ("conflict", "The approval names another shell.") in [
        (o["outcome"], o.get("error")) for o in out
    ]
    assert shop.stored(b)


@pytest.mark.parametrize("name", ["provider", "recipient", "policy"])
def test_an_approval_for_other_terms_changes_nothing(pair, name):
    shop, a, b = pair
    c, t = shop.make(postcode("10115")), shop.services.repository
    before = copy.deepcopy((t.db, t.files))
    shop.submit(c, b["revision"], terms={**W.TERMS, name: "other"})
    out = [o for o in work(shop) if o and o.get("error")]
    assert [(o["kind"], o["outcome"], o["error"]) for o in out] == [
        ("store", "conflict", "The approval is for other terms.")
    ]
    assert (t.db, t.files) == before
    assert not shop.found(c)


def test_other_terms_after_a_write_began_do_not_hide_the_loss(shop, monkeypatch):
    a = shop.first
    shop.exchange()
    b = shop.make(postcode("52070"))
    shop.submit(b, a["revision"], terms=dict(W.TERMS))
    t = shop.services.repository
    t.changes.clear()
    t.kill = 2
    with pytest.raises(Killed):
        shop.tick()
    t.kill = None
    shop.clock += 4000
    monkeypatch.setitem(W.TERMS, "recipient", "someone else")
    assert shop.tick()["outcome"] == "conflict"

    def stored(pins):
        found = progress.progress(shop.store, ORG, pins["revision"])
        return found["stages"][0]["state"]

    assert not shop.stored(a) and (stored(a), stored(b)) == ("lost", "failed")
    # The next approval repairs it.
    shop.submit(a, b["revision"], terms=dict(W.TERMS))
    shop.run("store")
    assert shop.stored(a) and stored(a) == "confirmed"


@pytest.mark.parametrize("kill", [2, MAIN + 1])
@pytest.mark.parametrize("then", ["refused", "restart", "withdraw"])
def test_an_older_confirmation_does_not_hide_a_later_refusal(
    shop, monkeypatch, kill, then
):
    a = shop.first
    shop.exchange()
    b, c = shop.make(postcode("52070")), shop.make(postcode("52071"))
    terms = dict(W.TERMS)
    shop.submit(b, a["revision"], terms=terms)
    t = shop.services.repository
    t.changes.clear()
    t.kill = kill
    with pytest.raises(Killed):
        shop.tick()
    t.kill = None
    shop.clock += 1900

    def stored():
        found = progress.progress(shop.store, ORG, a["revision"])
        return found["stages"][0]["state"]

    # The first one again. The repository refuses it, so it is not there.
    shop.submit(a, b["revision"], terms=terms)
    raw, real = shop.products[a["revision"]], t.upload
    with monkeypatch.context() as m:
        m.setattr(t, "upload", lambda got: 400 if got == raw else real(got))
        assert shop.tick()["outcome"] == "conflict"
    assert not shop.stored(a) and stored() == "failed"

    # Once more, but another decision comes before that step runs.
    shop.submit(a, b["revision"], terms=terms)
    if then == "withdraw":
        shop.stop(a)
    else:
        shop.submit(c, a["revision"], terms=terms)
    assert not shop.stored(a) and stored() == "failed"
    if then == "refused":
        with monkeypatch.context() as m:
            m.setitem(W.TERMS, "recipient", "someone else")
            assert shop.tick()["outcome"] == "conflict"
    elif then == "restart":
        operations.open_epoch(shop.store, ORG, NEXT, {"x": 1}, shop.clock)
        shop.restart()
    else:
        shop.clock += 1
        shop.tick()
    assert not shop.stored(a) and stored() == "failed"


def test_an_approval_for_these_terms_is_carried_out(shop):
    pins = shop.make(postcode("10115"))
    shop.submit(pins, shop.first["revision"], terms=dict(W.TERMS))
    out = work(shop)
    assert "conflict" not in [o["outcome"] for o in out if o]
    assert shop.stored(pins) and shop.found(pins)


def test_the_offer_follows_the_newest_approval(shop, monkeypatch):
    shop.run("store", "discover")
    monkeypatch.setitem(W.TERMS, "recipient", "someone else")
    store = operations.history(shop.store, ORG, shop.revision)["operations"][0]
    monkeypatch.setitem(store["intent"]["approval"], "terms", {})
    monkeypatch.setattr(W.Work, "steps", lambda self: [store])
    out = shop.tick()
    assert (out["kind"], out["outcome"]) == ("offer", "conflict")


def test_a_withdrawn_revision_is_not_brought_back(pair):
    shop, a, b = pair
    shop.run("store", "discover", "offer")
    shop.submit(a, b["revision"], reason="back")
    shop.stop(a)
    work(shop)
    assert shop.stored(b) and shop.found(b) and not shop.found(a)
    assert ("withdraw", 0, "confirmed") in shop.ops(a)


def test_a_former_revision_that_was_never_registered_is_no_obstacle(shop):
    def broken(env):
        key = {"type": "GlobalReference", "value": "X"}
        env["assetAdministrationShells"][0]["assetInformation"]["specificAssetIds"] = [
            {
                "name": "partNo",
                "value": "1",
                "externalSubjectId": {"type": "ExternalReference", "keys": [key]},
            }
        ]

    shop.exchange()
    b = shop.make(broken)
    shop.submit(b, shop.first["revision"])
    shop.run("store")
    assert shop.tick()["reason"] == "registry"
    c = shop.make(postcode("52070"))
    shop.submit(c, b["revision"])
    shop.run("store", "discover")
    assert shop.found(c)


def test_a_late_removal_cannot_hit_the_new_entry(pair, monkeypatch):
    """The registry may still carry out a request whose answer was lost."""
    shop, a, b = pair
    shop.run("store")
    t = shop.services.registry
    real, late = t.request, []

    def request(method, url, body=b"", headers=None):
        if method == "DELETE" and not late:
            late.append((method, url, body, headers))
            raise TransportError("no answer")
        return real(method, url, body, headers)

    monkeypatch.setattr(t, "request", request)
    gone = shop.stop(a)
    k = claims.claim(shop.store, ORG, gone, "other", LIFE, shop.clock)
    assert W.run(shop.site, k)["reason"] == "outcome-unknown"
    assert shop.tick() is None  # the entry is still taken
    real(*late[0])
    work(shop)
    assert shop.found(b) and not shop.found(a)


TAKEN = "Another product has these identifiers."


def one(shop, pins):
    """Run the storage step of this product, whichever is due first."""
    due = operations.due(shop.store, ORG, LIFE, shop.clock)
    mine = [i for i in due if i["revision"] == pins["revision"]]
    oid = next(i["id"] for i in mine if i["kind"] == "store")
    claim = claims.claim(shop.store, ORG, oid, "w", LIFE, shop.clock, 600)
    return W.run(shop.site, claim)


def sharing(value, shell=None, ident="urn:shared:document"):
    """A product whose submodel has an identifier that others use as well."""

    def change(env):
        root, sub = env["assetAdministrationShells"][0], env["submodels"][0]
        root["id"], sub["id"] = shell or root["id"], ident
        root["submodels"][0]["keys"][0]["value"] = sub["id"]
        postcode(value)(env)

    return change


def never_sent(shop, patch):
    real = shop.services.repository.request

    def request(method, *rest):
        if method == "POST":
            raise TransportError("never arrived")
        return real(method, *rest)

    patch.setattr(shop.services.repository, "request", request)


def test_a_repeated_write_leaves_another_product_alone(shop, monkeypatch):
    shop.exchange()
    p = shop.make(sharing("11111", "urn:shell:p"))
    q = shop.make(sharing("22222", "urn:shell:q"))
    shop.submit(p, None, shell="urn:shell:p")
    with monkeypatch.context() as m:
        never_sent(shop, m)
        assert shop.tick()["reason"] == "outcome-unknown"
    shop.submit(q, None, shell="urn:shell:q")
    alone = shop.make(sharing("33333", "urn:shell:r", "urn:own:document"))
    # The first request may still be carried out, so other products wait.
    assert shop.tick()["error"] == TAKEN
    shop.submit(alone, None, shell="urn:shell:r")
    assert one(shop, alone)["error"] == "another package is being written"
    shop.clock += 700
    # P has begun, so it goes first, even if Q is asked earlier.
    assert one(shop, q)["error"] == TAKEN
    done = {o.get("error") for o in work(shop) if o and o["kind"] == "store"}
    assert done == {None, TAKEN}
    assert shop.stored(p) and shop.stored(alone) and not shop.stored(q)


def busy(shop, patch):
    """One step that meets a repository without an answer."""
    t = shop.services.repository
    real = t.request
    with patch.context() as m:
        m.setattr(
            t,
            "request",
            lambda method, *r: (503, {}, b"") if method == "GET" else real(method, *r),
        )
        return shop.tick(0)


def test_an_interrupted_product_keeps_its_place(shop, monkeypatch):
    """Another one must not take identifiers that are free only for the moment."""
    shop.exchange()
    t = shop.services.repository
    q = shop.make(sharing("22222", "urn:shell:q"))
    q2 = shop.make(sharing("33333", "urn:shell:q"))
    p = shop.make(sharing("11111", "urn:shell:p"))
    shop.submit(q, None, shell="urn:shell:q")
    shop.run("store", "discover", "offer")
    work(shop, 3)
    shop.submit(q2, q["revision"], shell="urn:shell:q")
    t.changes.clear()
    t.kill = MAIN
    with pytest.raises(Killed):
        one(shop, q2)
    t.kill = None
    shop.clock += 700
    shop.submit(p, None, shell="urn:shell:p")
    assert busy(shop, monkeypatch)["outcome"] == "waiting"
    assert one(shop, p)["error"] == TAKEN
    work(shop, 6)
    assert shop.stored(q2) and not shop.stored(p)


def test_a_product_that_never_arrived_blocks_nobody_for_good(shop, monkeypatch):
    shop.exchange()
    p = shop.make(sharing("11111", "urn:shell:p"))
    q = shop.make(sharing("22222", "urn:shell:q"))
    shop.submit(p, None, shell="urn:shell:p")
    with monkeypatch.context() as m:
        never_sent(shop, m)
        shop.tick()
    shop.submit(q, None, shell="urn:shell:q")
    shop.clock += 700
    busy(shop, monkeypatch)
    assert one(shop, q)["error"] == TAKEN
    work(shop, 6)
    assert shop.stored(p)
    # Once P gives the identifier up, Q gets it.
    p2 = shop.make(sharing("44444", "urn:shell:p", "urn:own:document"))
    shop.submit(p2, p["revision"], shell="urn:shell:p")
    work(shop, 12, 60)
    assert shop.stored(p2) and shop.stored(q)


def test_a_revision_that_wanted_a_taken_identifier_can_be_given_up(shop):
    shop.exchange()
    p = shop.make(sharing("11111", "urn:shell:p"))
    q = shop.make(sharing("22222", "urn:shell:q", "urn:own:document"))
    q2 = shop.make(sharing("33333", "urn:shell:q"))
    q3 = shop.make(sharing("44444", "urn:shell:q", "urn:own:document"))
    shop.submit(p, None, shell="urn:shell:p")
    shop.submit(q, None, shell="urn:shell:q")
    work(shop, 8, 60)
    shop.submit(q2, q["revision"], shell="urn:shell:q")
    assert one(shop, q2)["error"] == TAKEN
    shop.clock += 60
    shop.submit(q3, q2["revision"], shell="urn:shell:q")
    assert one(shop, q3)["outcome"] == "confirmed"
    assert shop.stored(q3) and shop.stored(p)
    # A package that is there already is not taken away to store it again.
    t = shop.services.repository
    t.changes.clear()
    shop.submit(q3, q2["revision"], shell="urn:shell:q", reason="once more")
    assert one(shop, q3)["outcome"] == "confirmed" and t.changes == []


def test_an_identifier_taken_at_the_last_moment_is_not_waited_for(shop, monkeypatch):
    """A step that waits as a writer would block the product that was faster."""
    shop.exchange()
    p = shop.make(sharing("11111", "urn:shell:p"))
    q = shop.make(sharing("22222", "urn:shell:q"))
    p2 = shop.make(sharing("33333", "urn:shell:p"))
    shop.submit(p, None, shell="urn:shell:p")
    shop.submit(q, None, shell="urn:shell:q")
    real = claims.Claim.start

    def start(claim, now):
        with monkeypatch.context() as m:
            m.setattr(claims.Claim, "start", real)
            assert one(shop, p)["outcome"] == "confirmed"
        return real(claim, now)

    with monkeypatch.context() as m:
        m.setattr(claims.Claim, "start", start)
        out = one(shop, q)
    assert (out["outcome"], out["error"]) == ("conflict", TAKEN)
    assert shop.stored(p)
    shop.submit(p2, p["revision"], shell="urn:shell:p")
    work(shop, 6)
    assert shop.stored(p2)


def test_an_unfinished_write_stays_on_record_when_a_place_is_taken(shop, monkeypatch):
    shop.exchange()
    a, b = shop.first, shop.make(postcode("52070"))
    shop.submit(b, a["revision"])
    t = shop.services.repository
    t.changes.clear()
    t.kill = 1
    with pytest.raises(Killed):
        shop.tick()
    t.kill = None
    shop.clock += 700
    d = shop.make(sharing("33333"))  # the same shell, and an identifier P wants too
    p = shop.make(sharing("11111", "urn:shell:p"))
    shop.submit(d, b["revision"])
    shop.submit(p, None, shell="urn:shell:p")
    real = claims.Claim.start

    def start(claim, now):
        with monkeypatch.context() as m:
            m.setattr(claims.Claim, "start", real)
            assert one(shop, p)["outcome"] == "confirmed"
        return real(claim, now)

    with monkeypatch.context() as m:
        m.setattr(claims.Claim, "start", start)
        out = one(shop, d)
    assert (out["outcome"], out["error"]) == ("waiting", TAKEN)
    begun = operations.standing(shop.store, ORG, a["revision"])[1]
    assert set(begun) == {b["revision"], d["revision"]}
    shop.submit(a, d["revision"], reason="give it back")
    work(shop, 5, 130)
    assert shop.stored(a) and shop.stored(p)


def test_a_slip_does_not_forget_an_unfinished_write(pair, monkeypatch):
    shop, a, b = pair
    altering(shop, b, monkeypatch)
    t = shop.services.repository
    t.kill = MAIN + 1
    with pytest.raises(Killed):
        shop.tick()
    t.kill = None
    shop.clock += 700

    def renamed(env):
        env["assetAdministrationShells"][0]["id"] = "urn:shell:wrong"

    c = shop.make(renamed)
    shop.submit(c, b["revision"])
    assert one(shop, c)["outcome"] == "conflict"
    shop.submit(a, c["revision"], reason="give it back")
    work(shop, 4)
    assert shop.stored(a)


def test_an_older_product_survives_a_slip_in_its_shell(shop):
    shop.exchange()
    a, b = shop.first, shop.make(postcode("52070"))
    shop.submit(b, a["revision"])
    shop.run("store", "discover", "offer")
    c = shop.make(sharing("10115", "urn:shell:c"))
    shop.submit(c, None, shell="urn:shell:slip")
    assert one(shop, c)["outcome"] == "conflict"
    shop.submit(c, None, shell="urn:shell:c")
    work(shop, 4)
    assert shop.stored(c) and shop.stored(b)


def test_a_later_revision_does_not_inherit_what_was_begun(pair):
    """Only the packages that were begun can have left something."""
    shop, a, b = pair
    t = shop.services.repository
    t.kill = 1
    with pytest.raises(Killed):
        shop.tick()
    t.kill = None
    shop.clock += 700
    c = shop.make(sharing("33333"))
    theirs = f"/submodels/{interop.identifier_step('urn:shared:document')}"
    t.db[theirs] = {"id": "urn:shared:document", "modelType": "Submodel"}
    before = dict(t.db)
    shop.submit(c, b["revision"])
    assert {o["error"] for o in work(shop, 3) if o["kind"] == "store"} == {
        "Repository is partial or holds others."
    }
    assert t.db == before


def test_a_refused_write_was_never_begun(shop):
    shop.exchange()
    for shell, value in (("urn:shell:q", "22222"), ("urn:shell:p", "11111")):
        pins = shop.make(sharing(value, shell))
        shop.submit(pins, None, shell=shell)
        out = [o for o in work(shop, 4) if o and o["kind"] == "store"]
    assert out[-1]["error"] == "Another product has these identifiers."
    assert operations.standing(shop.store, ORG, pins["revision"]) == (None, [])


def test_other_products_are_looked_up_again_once_nobody_else_writes(pair, monkeypatch):
    shop, a, b = pair
    real = claims.Claim.start

    def start(claim, now):
        real(claim, now)
        # Somebody else finished in the meantime.
        monkeypatch.setattr(operations, "neighbours", lambda *_: [a])

    monkeypatch.setattr(claims.Claim, "start", start)
    assert shop.tick()["error"] == "Another product has these identifiers."
    assert shop.services.repository.changes == [] and shop.stored(a)


def test_a_former_package_that_came_back_altered_is_still_ours(shop, monkeypatch):
    shop.exchange()
    a, b = shop.first, shop.make(sharing("44444"))
    shop.submit(b, a["revision"])
    altering(shop, b, monkeypatch)
    with monkeypatch.context() as m:
        altering(shop, a, m)
        assert shop.tick()["outcome"] == "waiting"
    altering(shop, b, monkeypatch)
    work(shop)
    assert shop.stored(a) and shop.ops(b) == [("store", 0, "conflict")]


def test_a_busy_repository_refuses_nothing(pair, monkeypatch):
    shop, _, b = pair
    t = shop.services.repository
    real, new = t.upload, shop.products[b["revision"]]
    with monkeypatch.context() as m:
        m.setattr(t, "upload", lambda raw: 503 if raw == new else real(raw))
        assert shop.tick()["outcome"] == "waiting"
    work(shop, 3)
    assert shop.stored(b)


def test_giving_back_leaves_another_product_alone(pair, monkeypatch):
    """The other product takes the identifier between the removal and the refusal."""
    shop, a, b = pair
    real, taken = R._take_back, []

    def take_back(t, routes, was, free):
        key = next(k for k in routes if k[0] == "submodels")
        shop.services.repository.db[routes[key]] = {"id": key[1]}
        monkeypatch.setattr(S, "_identifiers", lambda *_: frozenset({key}))
        monkeypatch.setattr(operations, "neighbours", lambda *_: [a])
        taken.append(routes[key])
        return real(t, routes, was, free)

    monkeypatch.setattr(R, "_take_back", take_back)
    altering(shop, b, monkeypatch)
    out = shop.tick()
    assert (out["outcome"], out["error"]) == (
        "waiting",
        "Another product has these identifiers.",
    )
    assert taken[0] in shop.services.repository.db


def test_one_internal_error_while_reading_is_no_difference(pair, monkeypatch):
    shop, _, b = pair
    t = shop.services.repository
    real, seen = t.request, []

    def request(method, url, body=b"", headers=None):
        if method == "GET" and "POST" in t.changes and not seen:
            seen.append(url)
            return 500, {}, b""
        return real(method, url, body, headers)

    monkeypatch.setattr(t, "request", request)
    shop.run("store")
    assert seen and shop.stored(b)


def test_a_clear_difference_is_read_once(pair, monkeypatch):
    """A slow repository leaves no time in one lease for a second full read."""
    shop, a, b = pair
    altering(shop, b, monkeypatch)
    real, reads = rb.read_back, []

    def read_back(repo, product, *rest, **more):
        reads.append(product == shop.products[b["revision"]])
        return real(repo, product, *rest, **more)

    monkeypatch.setattr(rb, "read_back", read_back)
    assert shop.tick()["outcome"] == "conflict"
    # Once before the change, where the former package has the same identifiers.
    assert reads.count(True) == 2 and shop.stored(a)


def test_a_collision_is_told_from_an_older_one(monkeypatch):
    import bench as Q

    busy = {"errorDetail": "item is already leased", "state": "TERMINATED"}
    run = Q.Bench.__new__(Q.Bench)
    run.revision, run.lab = "r", type("Lab", (), {"t": None})()
    for newest, expected in (
        (busy, True),
        ({"state": "REQUESTED"}, False),
        (busy | {"state": "REQUESTED"}, False),
        ({"state": "TERMINATED", "errorDetail": "refused"}, False),
    ):
        items = [busy | {"createdAt": 1}, newest | {"createdAt": 2}]
        monkeypatch.setattr(W, "items", lambda *_, items=items: items)
        assert run.collided("negotiate") is expected
    monkeypatch.setattr(W, "items", lambda *_: [])
    assert run.collided("negotiate") is False


def test_a_claimed_step_stops_when_a_withdrawal_arrives(pair):
    shop, a, b = pair
    shop.run("store", "discover", "offer")
    shop.submit(a, b["revision"], reason="back")
    due = operations.due(shop.store, ORG, LIFE, shop.clock)
    oid = next(i["id"] for i in due if i["kind"] == "store")
    claim = claims.claim(shop.store, ORG, oid, "w", LIFE, shop.clock, 600)
    with shop.store.tx() as c:
        args = a["revision"], "withdraw", {"why": "qa"}, LIFE, shop.clock
        operations.enqueue(c, ORG, *args)
    before = len(shop.services.repository.changes)
    assert W.run(shop.site, claim)["outcome"] == "waiting"
    assert len(shop.services.repository.changes) == before and shop.stored(b)


# --- the end of access -------------------------------------------------------


def limited(shop, seconds):
    """A new revision whose approved access ends this long from now."""
    pins = shop.make(postcode("10115"))
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(shop.clock + seconds))
    terms = {**W.TERMS, "policy": W.UNTIL, "until": until}
    shop.submit(pins, shop.first["revision"], terms=terms)
    shop.revision = pins["revision"]
    return pins, until


OFFERED = ("store", "discover", "offer")


def spy(monkeypatch, name):
    seen, real = [], getattr(W.offers, name)
    monkeypatch.setattr(
        W.offers, name, lambda *a, **k: (seen.append(a[3:]), real(*a, **k))[1]
    )
    return seen


def test_the_offer_and_its_withdrawal_name_the_approved_end(shop, monkeypatch):
    shop.exchange()
    offered, withdrawn = spy(monkeypatch, "publish"), spy(monkeypatch, "retire")
    pins, until = limited(shop, 600)
    shop.run(*OFFERED)
    assert B.on_offer(shop.buyer.site, approve(pins)["shell"])["until"] == until
    shop.stop(pins)
    while (shop.ops(pins)[-1][0], shop.ops(pins)[-1][2]) != ("withdraw", "confirmed"):
        assert shop.tick(wait=60)
    assert offered == [(until,)] and withdrawn == [(until,)] * len(withdrawn)
    assert withdrawn


ENDED = "conflict", "The approved access has ended."


@pytest.mark.parametrize("last", OFFERED)
def test_a_suppliers_step_after_the_end_is_refused_for_good(shop, last):
    shop.exchange()
    pins, until = limited(shop, 600)
    shop.run(*OFFERED[: OFFERED.index(last)])
    sent = len(shop.edc.sent)
    shop.clock = W.offers.ends(until)  # that very second is too late already
    out = shop.tick()
    if last == "discover":  # tells nobody about access, and the offer comes next
        assert out["outcome"] == "confirmed"
        out = shop.tick()
    assert (out["outcome"], out["error"]) == ENDED
    assert len(shop.edc.sent) == sent  # nothing was offered
    shop.clock += 900
    assert shop.tick() is None
    # It can still be taken back.
    if last != "store":
        shop.stop(pins)
        while shop.ops(pins)[-1][2] != "confirmed":
            assert shop.tick(wait=60)
        assert shop.ops(pins)[-1][0] == "withdraw" and not shop.found(pins)


@pytest.mark.parametrize("last", operations.STEP[:6])
def test_a_buyers_step_after_the_end_is_refused_for_good(shop, last):
    shop.exchange()
    _, until = limited(shop, 600)
    shop.run(*OFFERED)
    shop.obtain(replaces=shop.first["revision"])
    for kind in operations.STEP[: operations.STEP.index(last)]:
        shop.buyer.do(kind)
    sent = len(shop.edc.sent)
    shop.clock = W.offers.ends(until)
    out = shop.buyer.tick()
    assert (out["kind"], out["outcome"], out["error"]) == (last, *ENDED)
    assert len(shop.edc.sent) == sent
    assert shop.buyer.tick(wait=900) is None
    if last != "store":  # until then there is nothing to give up
        shop.buyer.withdraw()
        shop.buyer.finish()


def test_the_supplier_still_records_what_was_agreed_before_the_end(shop):
    shop.exchange()
    limited(shop, 600)
    shop.run(*OFFERED)
    shop.obtain(replaces=shop.first["revision"])
    for kind in operations.STEP[:6]:
        shop.buyer.do(kind)
    shop.clock += 900
    assert shop.buyer.tick()["reason"] == "receipt-held"
    shop.run("negotiate", "transfer", "receive", "inspect")
    shop.buyer.finish("inspect")


def test_a_request_that_was_sent_before_the_end_is_still_reconciled(shop):
    shop.exchange()
    limited(shop, 600)
    shop.run(*OFFERED)
    shop.obtain(replaces=shop.first["revision"])
    for kind in OFFERED:
        shop.buyer.do(kind)

    def lost(method, path):
        if (method, path) == ("POST", W.NEGOTIATIONS):
            raise TransportError("the answer was lost")

    shop.edc.after = lost
    assert shop.buyer.tick()["outcome"] == "waiting"
    shop.edc.after = None
    shop.buyer.do("negotiate", wait=600)
    assert shop.buyer.tick()["outcome"] == "conflict"  # but no new transfer


def test_received_bytes_are_inspected_after_the_end_too(shop):
    shop.exchange()
    _, until = limited(shop, 600)
    shop.run(*OFFERED)
    shop.obtain(replaces=shop.first["revision"])
    for kind in operations.STEP[:6]:
        shop.buyer.do(kind)
    shop.clock += 600
    assert shop.buyer.tick()["reason"] == "receipt-held"
    (raw,) = shop.outbox.about(shop.revision)
    policy = evidence.parse(raw)["body"]["binding"]["policy"]
    assert policy["policy"]["odrl:permission"] == [evidence.permission(until)]


@pytest.mark.parametrize("how", ["kill", "lose"])
def test_a_replacement_that_has_begun_is_finished_after_the_end(shop, how):
    shop.exchange()
    pins, until = limited(shop, 600)
    shop.services.repository.changes.clear()
    setattr(shop.services.repository, how, 2)
    if how == "kill":
        with pytest.raises(Killed):
            shop.tick()
    else:
        assert shop.tick()["outcome"] == "waiting"
    setattr(shop.services.repository, how, None)
    assert not shop.stored(shop.first)  # the former package is gone already
    wait = W.TTL.get("store", 180) + operations.SKEW + 1  # until its lease is over
    shop.clock = max(W.offers.ends(until), shop.clock + wait)
    shop.run("store", "discover")
    assert shop.stored(pins) and shop.found(pins)
    # Nobody gets access through it.
    assert shop.tick()["error"] == "The approved access has ended."


def test_an_end_under_the_name_of_the_other_policy_is_refused(shop):
    shop.exchange()
    pins = shop.make(postcode("10115"))
    terms = {**W.TERMS, "until": "2099-01-01T00:00:00Z"}
    shop.submit(pins, shop.first["revision"], terms=terms)
    out = shop.tick()
    assert (out["outcome"], out["error"]) == (
        "conflict",
        "The approval is for other terms.",
    )
