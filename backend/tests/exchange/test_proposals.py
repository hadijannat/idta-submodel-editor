# SPDX-License-Identifier: MPL-2.0
"""Propose, approve and follow a product, through the routes the browser uses."""

import json
import re
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.dependencies import OIDCValidator, get_oidc_validator
from app.main import app
from app.routers import exchange as routes
from app.services.exchange import (
    claims,
    inspection,
    material,
    operations,
    progress,
    proposals,
)
from app.services.exchange.store import Conflict, sha
from tests.semantic.test_private_auth import AUD, ISS, JWK, H, tok

from .test_claims import U1, row

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "p402"
ORDER = (FIX / "json.request.json").read_bytes()
PRODUCT = (FIX / "one-json.aasx").read_bytes()
LIFE, NEXT = sha(b"life"), sha(b"next")
READ, PROPOSE, APPROVE = (f"exchange:{w}" for w in ("read", "propose", "approve"))
TERMS = {"provider": "supplier", "recipient": "buyer", "policy": inspection.POLICY}
URL = "/api/exchange"


def who(sub, *permissions, org="alpha"):
    return H(tok(sub=sub, org=org, permissions=[READ, *permissions]))


ANN, BOB = who("ann", PROPOSE), who("bob", APPROVE)


class Web:
    def __init__(self, root, monkeypatch):
        self.settings, self.patch = get_settings(), monkeypatch
        for key, value in {
            "exchange_enabled": True,
            "exchange_root": root,
            "exchange_provider": "supplier",
            "exchange_recipient": "buyer",
            "oidc_enabled": True,
            "oidc_issuer_url": ISS,
            "oidc_audience": AUD,
            "oidc_client_id": "studio",
        }.items():
            monkeypatch.setattr(self.settings, key, value, raising=False)
        validator = OIDCValidator(self.settings)
        validator._jwks_cache = {"keys": [JWK]}
        overrides = app.dependency_overrides
        monkeypatch.setitem(overrides, get_oidc_validator, lambda: validator)
        self.http = TestClient(app)
        self.site = routes._open(root)
        self.life(LIFE)

    def life(self, epoch):
        self.epoch = epoch
        operations.open_epoch(
            self.site.store, "alpha", epoch, {"by": "operator"}, int(time.time())
        )

    def propose(self, headers=ANN, order=ORDER, product=PRODUCT, **policy):
        policy = json.dumps({"access_type": "restricted"} | policy).encode()
        files = {
            "original": ("r.json", order),
            "file": ("p.aasx", product),
            "policy": ("policy.json", policy),
        }
        return self.http.post(f"{URL}/proposals", headers=headers, files=files)

    def decide(self, pid, headers=BOB, decision="approved", terms=TERMS, reason="ok"):
        body = {"decision": decision, "reason": reason, "terms": terms}
        return self.http.post(
            f"{URL}/proposals/{pid}/decision", headers=headers, json=body
        )

    def post(self, path, headers=BOB, **body):
        return self.http.post(URL + path, headers=headers, json=body)

    def view(self, headers=ANN):
        got = self.http.get(f"{URL}/overview", headers=headers)
        assert got.status_code == 200, got.text
        return got.json()

    def stages(self, revision):
        found = {r["revision"]: r for r in self.view()["revisions"]}[revision]
        return {s["stage"]: s["state"] for s in found["stages"]}

    def newest(self, revision, kind):
        steps = operations.history(self.site.store, "alpha", revision)["operations"]
        return [s for s in steps if s["kind"] == kind][-1]["id"]

    def claim(self, revision, kind):
        """Take the newest step of this kind, as the operator's worker would."""
        now = int(time.time())
        oid = self.newest(revision, kind)
        store = self.site.store
        return claims.claim(store, "alpha", oid, "w", self.epoch, now), now

    def done(self, revision, *kinds):
        for kind in kinds:
            k, now = self.claim(revision, kind)
            result = {"ok": True}
            if key := operations._REMOTE.get(kind):
                intent = row(self.site.store, "alpha", self.newest(revision, kind))
                k.prepare(intent["intent"], now)
                k.bind(U1, now)
                result = {key: U1}
            k.finish(result, now)


@pytest.fixture
def web(tmp_path, monkeypatch):
    root = (tmp_path / "exchange").resolve()
    root.mkdir(mode=0o700)
    return Web(root, monkeypatch)


def published(web):
    made = web.propose()
    assert made.status_code == 200, made.text
    done = web.decide(made.json()["id"])
    assert done.status_code == 200, done.text
    return done.json()


def test_the_inspection_code_is_the_buyers(web):
    lab = Path(__file__).resolve().parents[3] / "interop/dataspace/inspection/claims.py"
    assert Path(inspection.__file__).read_bytes() == lab.read_bytes()


def test_the_monitoring_sees_waiting_steps_and_names_nobody(web, monkeypatch):
    def seen():
        text = web.http.get("/metrics").text
        return {
            line.rsplit(" ", 1)[0]: float(line.rsplit(" ", 1)[1])
            for line in text.splitlines()
            if line.startswith("exchange_")
        }, text

    published(web)
    values, text = seen()
    assert values["exchange_store_up"] == 1
    assert values['exchange_steps{state="requested"}'] >= 1
    assert "alpha" not in text
    later = time.time() + 3600
    monkeypatch.setattr(routes.time, "time", lambda: later)
    assert seen()[0]["exchange_oldest_due_step_seconds"] >= 3500

    def broken_store(*_):
        raise OSError("the store cannot be read")

    monkeypatch.setattr(routes.operations, "load", broken_store)
    broken, text = seen()  # the other values of the application are still there
    assert broken == {"exchange_store_up": 0} and "python_info" in text


def test_a_silent_store_does_not_take_the_other_values_away(web, monkeypatch):
    silent = threading.Event()
    monkeypatch.setattr(routes, "_PATIENCE", 0.2)
    monkeypatch.setattr(routes.operations, "load", lambda *_: silent.wait(20))
    try:
        for _ in range(2):  # the second one finds the first still waiting
            began = time.monotonic()
            text = web.http.get("/metrics").text
            assert time.monotonic() - began < 5
            assert "exchange_store_up 0" in text and "python_info" in text
    finally:
        silent.set()


def test_nothing_answers_without_an_exchange(web):
    for key, value in {
        "exchange_enabled": False,
        "exchange_root": None,
        "exchange_provider": "",
        "exchange_recipient": "",
        "oidc_enabled": False,
        "oidc_issuer_url": "",
        "oidc_client_id": "",
        "oidc_audience": "",
    }.items():
        with web.patch.context() as m:
            m.setattr(web.settings, key, value)
            login = web.http.get(f"{URL}/login")
            assert login.status_code == 200 and login.json() == {"configured": False}
            for path in ("overview", f"proposals/{LIFE}/product"):
                got = web.http.get(f"{URL}/{path}", headers=ANN)
                assert got.status_code == 404, (key, path)
            assert web.propose().status_code == 404


def test_a_second_person_publishes_exactly_what_was_proposed(web):
    login = web.http.get(f"{URL}/login").json()
    assert login == {
        "configured": True,
        "issuer": ISS,
        "clientId": "studio",
        "audience": AUD,
    }
    made = web.propose().json()
    assert made["revision"] == sha(ORDER + PRODUCT) and made["by"] == "ann"
    assert made["product"]["sha256"] == sha(PRODUCT) and made["replaces"] is None
    assert web.propose().status_code == 409
    assert web.view()["revisions"] == []  # nothing is handed over before approval

    both = who("ann", PROPOSE, APPROVE)
    assert web.decide(made["id"], both).json()["message"] == "Refused: own proposal."
    assert web.decide(made["id"], ANN).status_code == 403
    other = TERMS | {"recipient": "someone else"}
    assert web.decide(made["id"], terms=other).status_code == 409
    assert web.view()["revisions"] == []

    done = web.decide(made["id"]).json()
    assert done["state"] == "carried out"
    rev = made["revision"]
    (step,) = operations.history(web.site.store, "alpha", rev)["operations"]
    approval = step["intent"]["approval"]
    assert (approval["by"], approval["proposedBy"]) == ("bob", "ann")
    assert approval["terms"] == TERMS and approval["shell"] == made["shell"]
    assert web.decide(made["id"]).status_code == 409


def test_who_may_do_what_and_other_organisations_see_nothing(web):
    made = published(web)
    rev, pid = made["revision"], made["id"]
    assert web.http.get(f"{URL}/overview").status_code == 401
    bare = H(tok(sub="eve", org="alpha", permissions=["semantic:private:read"]))
    assert web.http.get(f"{URL}/overview", headers=bare).status_code == 403
    assert web.propose(BOB).status_code == 403
    for path, body in (
        (f"/revisions/{rev}/withdraw", {"reason": "x"}),
        (f"/revisions/{rev}/again", {"reason": "x", "operation": rev}),
        (f"/proposals/{pid}/publish", {}),
    ):
        assert web.post(path, ANN, **body).status_code == 403, path
    foreign = who("eve", PROPOSE, APPROVE, org="beta")
    seen = web.view(foreign)
    assert seen["proposals"] == seen["revisions"] == [] and not seen["connected"]
    assert web.decide(pid, foreign).status_code == 404
    assert web.post(f"/revisions/{rev}/withdraw", foreign, reason="x").status_code > 400


def test_an_approver_can_read_the_exact_files(web):
    made = web.propose().json()["id"]
    for part, raw in (("product", PRODUCT), ("order", ORDER)):
        path = f"{URL}/proposals/{made}/{part}"
        got = web.http.get(path, headers=BOB)
        assert got.content == raw
        assert got.headers["content-type"] == "application/octet-stream"
        assert got.headers["content-disposition"] == "attachment"
        assert "no-store" in got.headers["cache-control"]
        assert web.http.get(path).status_code == 401
        assert web.http.get(path, headers=who("eve", org="beta")).status_code == 404
    assert web.http.get(f"{URL}/proposals/{made}/pins", headers=BOB).status_code == 422
    assert web.http.get(f"{URL}/proposals/{LIFE}/order", headers=BOB).status_code == 404


def test_what_does_not_meet_the_request_is_not_proposed(web):
    request = json.loads(ORDER)
    for files in (
        {"product": PRODUCT[:-10]},
        {"order": b"{}"},
        {"order": json.dumps(request | {"format": "aasx-xml"}).encode()},
        {"order": json.dumps(request | {"languages": ["en", "fr"]}).encode()},
    ):
        got = web.propose(**files)
        assert got.status_code == 422, (files.keys(), got.text)
    assert web.view()["proposals"] == []


def test_every_stage_stands_for_itself(web):
    rev = published(web)["revision"]
    none = dict.fromkeys([name for name, _ in progress.STAGES], "none")
    assert web.stages(rev) == none | {"stored": "waiting"}
    want = dict(none)
    for kinds, stage in (
        (["store"], "stored"),
        (["discover"], "discoverable"),
        (["offer"], "offered"),
        (["negotiate"], "negotiated"),
    ):
        web.done(rev, *kinds)
        want[stage] = "confirmed"
        got = web.stages(rev)
        assert {k: v for k, v in got.items() if v == "confirmed"} == {
            k: v for k, v in want.items() if v == "confirmed"
        }
    # A connector that reports a finished transfer has not shown any bytes.
    web.done(rev, "transfer")
    assert web.stages(rev)["transferred"] == "waiting"
    web.done(rev, "receive")
    assert web.stages(rev)["transferred"] == "confirmed"
    assert web.stages(rev)["verified"] == "waiting"
    web.done(rev, "inspect")
    assert web.stages(rev)["verified"] == "confirmed"


def test_after_a_connector_restart_the_offer_is_lost_and_the_receipt_is_not(web):
    made = published(web)
    rev = made["revision"]
    web.done(rev, "store", "discover", "offer", "negotiate", "transfer", "receive")
    web.done(rev, "inspect")
    web.life(NEXT)
    got = web.stages(rev)
    assert (got["offered"], got["negotiated"]) == ("lost", "lost")
    assert (got["stored"], got["verified"]) == ("confirmed", "confirmed")
    again = web.post(f"/proposals/{made['id']}/publish")
    assert again.status_code == 200, again.text
    web.done(rev, "store", "discover", "offer")
    assert web.stages(rev)["offered"] == "confirmed"
    # Carrying it out once more changes nothing.
    before = operations.history(web.site.store, "alpha", rev)
    assert web.post(f"/proposals/{made['id']}/publish").status_code == 200
    assert operations.history(web.site.store, "alpha", rev) == before


def test_an_unanswered_request_waits_for_reconciliation(web):
    rev = published(web)["revision"]
    web.done(rev, "store", "discover", "offer")
    k, now = web.claim(rev, "negotiate")
    k.prepare(row(web.site.store, "alpha", web.newest(rev, "negotiate"))["intent"], now)
    assert web.stages(rev)["negotiated"] == "reconciling"


def test_a_person_can_ask_again_once_a_connector_has_ended_a_request(web):
    rev = published(web)["revision"]
    web.done(rev, "store", "discover", "offer")
    oid = web.newest(rev, "negotiate")
    path = f"/revisions/{rev}/again"
    assert web.post(path, reason="x", operation=oid).status_code == 409
    k, now = web.claim(rev, "negotiate")
    k.prepare(row(web.site.store, "alpha", oid)["intent"], now)
    k.bind(U1, now)
    k.block(now, "rejected")
    assert web.stages(rev)["negotiated"] == "failed"
    got = web.post(path, reason="Both connectors were busy.", operation=oid)
    assert got.status_code == 200, got.text
    assert web.stages(rev)["negotiated"] == "waiting"


def test_withdrawal_ends_the_offer_and_keeps_the_history(web):
    rev = published(web)["revision"]
    path = f"/revisions/{rev}/withdraw"
    assert web.post(path, reason="x").status_code == 404  # nothing was registered
    web.done(rev, "store", "discover", "offer")
    assert web.post(path, reason="").status_code == 422
    assert web.post(path, reason="Wrong flow rate.").status_code == 200
    got = web.stages(rev)
    assert (got["withdrawn"], got["offered"]) == ("waiting", "reconciling")
    assert web.post(path, reason="x").status_code == 409
    # Nothing newer exists, so nothing may say that it was replaced.
    assert got["negotiated"] == "reconciling" and "replaced" not in got.values()
    web.done(rev, "withdraw")
    for _ in range(2):  # and the same after a restart
        assert web.stages(rev) == {
            "stored": "confirmed",
            "discoverable": "ended",
            "offered": "ended",
            "negotiated": "ended",
            "transferred": "none",
            "verified": "none",
            "withdrawn": "confirmed",
        }
        web.life(NEXT)


def successor(web, first):
    """A second revision of the same product, proposed but not decided."""
    made = web.propose(order=ORDER + b"\n")
    assert made.status_code == 200, made.text
    assert made.json()["replaces"] == first
    return made.json()


def test_a_step_that_still_runs_does_not_end_an_approval(web):
    first = published(web)["revision"]
    k, now = web.claim(first, "store")
    pid = successor(web, first)["id"]
    got = web.decide(pid)
    assert got.status_code == 409
    assert got.json()["message"] == "Refused: operation still leased."
    (item,) = [p for p in web.view()["proposals"] if p["id"] == pid]
    assert item["state"] == "approved" and len(item["events"]) == 2
    k.release(now)
    done = web.post(f"/proposals/{pid}/publish")
    assert done.status_code == 200 and done.json()["state"] == "carried out"


@pytest.mark.parametrize("reason", ["material_io", "epoch is not current"])
def test_a_passing_fault_does_not_end_an_approval(web, monkeypatch, reason):
    pid = web.propose().json()["id"]

    def fails(*_):
        raise Conflict(reason)

    with monkeypatch.context() as m:
        m.setattr(operations, "submit", fails)
        assert web.decide(pid).status_code == 409
    assert web.post(f"/proposals/{pid}/publish").status_code == 200


def test_an_approval_that_can_never_be_carried_out_ends(web):
    first = published(web)["revision"]
    pid = successor(web, first)["id"]
    with web.patch.context() as m:
        m.setattr(operations, "current_epoch", lambda *_: None)
        web.decide(pid)  # stored, but not handed over
    # Meanwhile another decision about the same product was carried out.
    other = web.propose(order=ORDER + b"\n\n").json()["id"]
    assert web.decide(other).status_code == 200
    got = web.post(f"/proposals/{pid}/publish")
    assert got.json()["message"] == "Refused: approval is out of date."
    (item,) = [p for p in web.view()["proposals"] if p["id"] == pid]
    assert item["state"] == "refused"
    assert proposals._FINAL <= {
        line.split('Conflict("')[1].split('"')[0]
        for module in (operations, material)
        for line in Path(module.__file__).read_text().splitlines()
        if 'Conflict("' in line
    }


@pytest.mark.parametrize("reason", ["material_missing", "material_mismatch"])
def test_an_approval_without_its_files_ends(web, reason):
    proposal = web.propose().json()
    (kept,) = web.site.store.path.parent.rglob(sha(PRODUCT))
    if reason == "material_missing":
        kept.unlink()
    else:
        kept.write_bytes(b"x" + kept.read_bytes()[1:])
    assert web.decide(proposal["id"]).json()["message"] == f"Refused: {reason}."
    (item,) = web.view()["proposals"]
    assert item["state"] == "refused"
    if reason == "material_mismatch":  # never overwritten, so the operator has to act
        assert web.propose().json()["message"] == f"Refused: {reason}."
        kept.unlink()
    assert web.propose().status_code == 200


def test_a_repetition_that_never_ran_does_not_undo_the_former_one(web):
    first = published(web)["revision"]
    web.done(first, "store", "discover", "offer")
    second = successor(web, first)
    web.decide(second["id"])
    web.done(second["revision"], "store", "discover", "offer")
    web.decide(web.propose().json()["id"])  # the first one again, never run
    third = web.propose(order=ORDER + b"\n\n").json()
    web.decide(third["id"])
    assert web.stages(first)["stored"] == "replaced"
    assert web.stages(second["revision"])["stored"] == "confirmed"
    web.decide(web.propose(order=ORDER + b"\n").json()["id"])  # the second again
    fourth = web.propose(order=ORDER + b"\n\n\n").json()
    web.decide(fourth["id"])
    k, now = web.claim(fourth["revision"], "store")
    k.block(now, "conflict")
    found = {r["revision"]: r for r in web.view()["revisions"]}
    shown = found[second["revision"]]["stages"][:2]
    assert [s["state"] for s in shown] == ["confirmed", "confirmed"]
    assert all(s["evidence"] for s in shown)


def test_a_replaced_registration_that_may_have_been_written_is_lost(web):
    first = published(web)["revision"]
    web.done(first, "store", "discover", "offer")
    second = successor(web, first)
    web.decide(second["id"])
    web.done(second["revision"], "store")
    k, now = web.claim(second["revision"], "discover")
    k.release(now)
    third = web.propose(order=ORDER + b"\n\n").json()
    web.decide(third["id"])
    assert web.stages(second["revision"])["discoverable"] == "lost"


def test_a_replaced_write_that_had_begun_is_not_called_replaced(web):
    first = published(web)["revision"]
    web.done(first, "store")
    second = begun(web, first)
    third = web.propose(order=ORDER + b"\n\n").json()
    web.decide(third["id"])
    assert web.stages(second)["stored"] == "reconciling"  # the third one tidies up
    k, now = web.claim(third["revision"], "store")
    k.block(now, "conflict")
    assert web.stages(second)["stored"] == "lost"


def test_a_refused_registration_leaves_doubt(web):
    first = published(web)["revision"]
    web.done(first, "store", "discover", "offer")
    second = successor(web, first)
    web.decide(second["id"])
    web.done(second["revision"], "store")
    k, now = web.claim(second["revision"], "discover")
    k.block(now, "conflict")
    assert web.stages(first)["discoverable"] == "lost"
    assert web.stages(second["revision"])["discoverable"] == "failed"


def test_an_earlier_registration_is_not_confirmed_while_a_newer_one_is_open(web):
    first = published(web)["revision"]
    web.done(first, "store", "discover", "offer")
    second = successor(web, first)
    web.decide(second["id"])
    web.done(second["revision"], "store")
    assert web.stages(first)["stored"] == "replaced"
    assert web.stages(first)["discoverable"] == "confirmed"
    k, now = web.claim(second["revision"], "discover")
    assert web.stages(first)["discoverable"] == "reconciling"
    k.finish({"ok": True}, now)
    assert web.stages(first)["discoverable"] == "replaced"
    assert web.stages(second["revision"])["discoverable"] == "confirmed"


def test_nobody_claims_a_registration_after_an_unrecorded_newer_one(web):
    first = published(web)["revision"]
    web.done(first, "store", "discover", "offer")
    second = successor(web, first)
    web.decide(second["id"])
    rev = second["revision"]
    web.done(rev, "store")
    # The worker may have changed the registry before it died.
    k, now = web.claim(rev, "discover")
    k.release(now)
    assert web.post(f"/revisions/{rev}/withdraw", reason="x").status_code == 200
    web.done(rev, "withdraw")
    assert web.stages(rev)["discoverable"] == "ended"
    assert web.stages(first)["discoverable"] == "lost"


def begun(web, first):
    """A second revision whose worker died while it wrote to the repository."""
    second = successor(web, first)
    web.decide(second["id"])
    k, now = web.claim(second["revision"], "store")
    k.start(now)
    k.release(now)
    return second["revision"]


def test_an_unfinished_write_is_open_only_while_a_step_goes_on(web):
    first = published(web)["revision"]
    web.done(first, "store", "discover", "offer")
    begun(web, first)
    assert web.stages(first)["stored"] == "reconciling"
    web.life(NEXT)
    # No step is left that would finish or undo it, so a person has to publish again.
    assert web.stages(first)["stored"] == "lost"


def test_a_withdrawal_during_a_write_leaves_the_other_revision_lost(web):
    first = published(web)["revision"]
    web.done(first, "store", "discover", "offer")
    second = successor(web, first)
    web.decide(second["id"])
    web.done(second["revision"], "store", "discover", "offer")
    web.decide(web.propose().json()["id"])  # the first one is brought back
    k, now = web.claim(first, "store")
    k.start(now)
    k.release(now)
    assert web.stages(second["revision"])["stored"] == "reconciling"
    assert web.post(f"/revisions/{first}/withdraw", reason="x").status_code == 200
    assert web.stages(second["revision"])["stored"] == "lost"


def test_a_refused_attempt_does_not_bring_a_package_back(web):
    first = published(web)["revision"]
    web.done(first, "store")
    second = begun(web, first)
    k, now = web.claim(second, "store")
    k.block(now, "conflict")
    assert web.stages(second)["stored"] == "failed"
    assert web.stages(first)["stored"] == "lost"


def test_a_registration_replaced_before_its_result_leaves_doubt(web):
    first = published(web)["revision"]
    web.done(first, "store", "discover", "offer")
    second = successor(web, first)
    web.decide(second["id"])
    web.done(second["revision"], "store")
    k, now = web.claim(second["revision"], "discover")
    k.release(now)
    third = web.propose(order=ORDER + b"\n\n").json()
    web.decide(third["id"])
    k, now = web.claim(third["revision"], "store")
    k.block(now, "conflict")
    assert web.stages(first)["discoverable"] == "lost"


def test_a_transfer_that_ends_during_a_withdrawal_waits_for_nothing(web):
    rev = published(web)["revision"]
    web.done(rev, "store", "discover", "offer", "negotiate")
    k, now = web.claim(rev, "transfer")
    k.prepare(row(web.site.store, "alpha", web.newest(rev, "transfer"))["intent"], now)
    k.bind(U1, now)
    assert web.post(f"/revisions/{rev}/withdraw", reason="x").status_code == 200
    k.finish({"transferId": U1}, now)
    assert web.stages(rev)["transferred"] == "reconciling"
    web.done(rev, "withdraw")
    assert web.stages(rev)["transferred"] == "ended"


def test_the_overview_is_read_in_pages(web, monkeypatch):
    monkeypatch.setattr(routes, "_PAGE", 2)
    made, old = [], None
    for i in range(3):
        item = web.propose(order=ORDER + b"\n" * i).json()
        assert item["replaces"] == old
        assert web.decide(item["id"]).status_code == 200
        old = item["revision"]
        made.append(old)
        web.done(old, "store")
    for _ in range(3):  # a rejection leaves room for the same file again
        pid = web.propose(order=ORDER + b" ").json()["id"]
        web.decide(pid, decision="rejected", reason="No.")
    top = web.view()
    assert (len(top["revisions"]), top["skipped"], top["more"]) == (2, 0, 1)
    states = [p["state"] for p in top["proposals"]]
    assert states.count("rejected") == 2 and states.count("carried out") == 2
    rest = web.http.get(f"{URL}/overview/2", headers=ANN)
    assert rest.status_code == 200, rest.text
    rest = rest.json()
    assert (len(rest["revisions"]), rest["skipped"], rest["more"]) == (1, 2, 0)
    seen = {r["revision"] for r in top["revisions"] + rest["revisions"]}
    assert seen == set(made)
    assert web.http.get(f"{URL}/overview/-1", headers=ANN).status_code == 422


def test_so_many_may_wait_and_no_more(web, monkeypatch):
    monkeypatch.setattr(proposals, "WAITING", 1)
    pid = web.propose().json()["id"]
    got = web.propose(order=ORDER + b"\n")
    assert got.json()["message"] == "Refused: too many proposals."
    web.decide(pid, decision="rejected", reason="No.")
    assert web.propose(order=ORDER + b"\n").status_code == 200


def test_a_refused_address_or_file_is_not_repeated(web):
    pid = web.propose().json()["id"]
    word = "SECRETINPUT"
    for path in (f"proposals/{word}/product", f"proposals/{pid}/{word}"):
        got = web.http.get(f"{URL}/{path}", headers=BOB)
        assert got.status_code == 422 and word not in got.text
        assert "no-store" in got.headers["cache-control"]
    order = json.dumps(json.loads(ORDER) | {word: 1}).encode()
    assert word not in web.propose(order=order).text


def test_the_same_proposal_in_the_same_second_is_another_one(web, monkeypatch):
    monkeypatch.setattr(routes.time, "time", lambda now=time.time(): now)
    pid = web.propose().json()["id"]
    web.decide(pid, decision="rejected", reason="No.")
    again = web.propose().json()["id"]
    assert again != pid
    assert [p["state"] for p in web.view()["proposals"]] == ["proposed", "rejected"]


def test_an_approval_survives_a_crash_and_a_missing_connector(web, monkeypatch):
    pid = web.propose().json()["id"]
    with monkeypatch.context() as m:
        m.setattr(operations, "current_epoch", lambda *_: None)
        got = web.decide(pid)
        assert got.json()["message"] == "Refused: no connector registered."
    (item,) = web.view()["proposals"]
    assert item["state"] == "approved"

    # The exchange has it, but this process died before it wrote that down.
    real = proposals._record

    def dying(c, org, pid, event, *rest):
        if event == "carried out":
            raise KeyboardInterrupt
        real(c, org, pid, event, *rest)

    with monkeypatch.context() as m:
        m.setattr(proposals, "_record", dying)
        with pytest.raises(KeyboardInterrupt):
            proposals.carry_out(
                web.site.proposals,
                web.site.store,
                web.site.blobs,
                "alpha",
                pid,
                by="bob",
                at=int(time.time()),
            )
    web.done(item["revision"], "store")
    done = web.post(f"/proposals/{pid}/publish")
    assert done.status_code == 200 and done.json()["state"] == "carried out"
    steps = operations.history(web.site.store, "alpha", item["revision"])["operations"]
    assert [s["kind"] for s in steps] == ["store", "discover"]


def test_a_rejected_proposal_ends_there_and_can_be_made_again(web):
    pid = web.propose().json()["id"]
    done = web.decide(pid, decision="rejected", reason="Wrong buyer.")
    assert done.json()["state"] == "rejected"
    assert web.post(f"/proposals/{pid}/publish").status_code == 409
    assert web.propose().status_code == 200


def test_proposals_cannot_be_changed_or_removed(web):
    web.propose()
    raw = sqlite3.connect(web.site.proposals.path)
    for statement in (
        "UPDATE proposal_events SET by='eve'",
        "DELETE FROM proposal_events",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(statement)
    raw.close()


def test_people_are_written_one_way(web):
    for by in ("", " ann", "ann ", None, "x" * 257):
        with pytest.raises(Conflict, match="invalid person"):
            proposals._person(by)


def test_studio_has_words_for_every_refusal():
    root = Path(__file__).resolve().parents[3]
    known = (root / "frontend/src/studio/exchange/words.ts").read_text()
    said = proposals._FINAL | {"operation still leased", "operation differs"}
    said |= {"epoch is not current", "unknown operation", "unknown revision"}
    for module in (proposals, routes):
        source = Path(module.__file__).read_text()
        said |= set(re.findall(r'(?:Conflict\(|_fail\(\s*\d+,\s*)"([^"]+)"', source))
    assert len(said) > 25
    missing = {
        m
        for m in (s.rstrip(".") for s in said)
        if not re.search(rf"^    '?{m}'?:", known, re.M)
    }
    assert missing == set()


# --- the end of access ---------------------------------------------------------


def said(got):
    return got.status_code, got.json().get("message")


PARTNER = "BPNL000000001234"
ONLY_MEMBERS = {"left_operand": "Membership", "operator": "eq", "right_operand": "x"}


@pytest.mark.parametrize(
    "policy,named",
    [
        ({"access_type": "public"}, "access_type"),
        ({"access_type": "membership"}, "access_type"),
        ({"allowed_partners": [PARTNER]}, "allowed_partners"),
        ({"allowed_partners": [PARTNER] * 2}, "allowed_partners"),
        ({"target_paths": ["Nameplate"]}, "target_paths"),
        ({"valid_from": "2027-01-01T00:00:00Z"}, "valid_from"),
        ({"constraints": [ONLY_MEMBERS]}, "constraints"),
        ({"SECRETINPUT": 1}, "other fields"),
        ({"access_type": "public", "target_paths": ["a"]}, "access_type, target_paths"),
    ],
)
def test_terms_that_no_connector_enforces_are_refused_by_name(web, policy, named):
    got = web.propose(**policy)
    assert said(got) == (422, f"The connectors do not enforce: {named}.")
    assert "SECRETINPUT" not in got.text and web.view()["proposals"] == []


@pytest.mark.parametrize(
    "end",
    [
        "2099-01-01T00:00:00",  # whose time?
        "2099-01-01T00:00:00.5Z",
        "0001-01-01T00:00:00+14:00",
        "soon",
        ["2099-01-01T00:00:00Z"],
    ],
)
def test_an_end_that_is_not_one_exact_time_is_refused(web, end):
    assert said(web.propose(valid_until=end)) == (422, "Invalid request.")


@pytest.mark.parametrize("raw", ["", "[]", "{", '{"access_type":"restricted"} x'])
def test_a_policy_must_be_readable(web, raw):
    files = {"original": ORDER, "file": PRODUCT, "policy": raw.encode()}
    files = {k: (k, v) for k, v in files.items()}
    got = web.http.post(f"{URL}/proposals", headers=ANN, files=files)
    assert said(got) == (422, "Invalid request.")


def test_a_proposal_without_terms_is_refused(web):
    files = {"original": ("r", ORDER), "file": ("p", PRODUCT)}
    got = web.http.post(f"{URL}/proposals", headers=ANN, files=files)
    assert got.status_code == 422 and web.view()["proposals"] == []


def limited(web, end="2099-01-01T01:00:00+01:00"):
    made = web.propose(valid_until=end)
    assert made.status_code == 200, made.text
    return made.json()


def test_an_end_of_access_is_agreed_and_kept(web):
    made = limited(web)
    end = "2099-01-01T00:00:00Z"  # the same moment
    terms = TERMS | {"policy": inspection.UNTIL, "until": end}
    assert made["terms"] == terms
    # Only exactly what the person saw is approved.
    for other in (
        TERMS,
        TERMS | {"policy": inspection.UNTIL},
        TERMS | {"until": end},
        terms | {"until": "2099-01-01T00:00:01Z"},
        terms | {"until": "2099-01-01"},
        terms | {"recipient": "someone"},
    ):
        assert web.decide(made["id"], terms=other).status_code == 409
    done = web.decide(made["id"], terms=terms)
    assert done.status_code == 200, done.text
    assert web.view()["revisions"][0]["until"] == end


def test_the_recipient_itself_may_be_named(web, monkeypatch):
    monkeypatch.setattr(web.settings, "exchange_recipient", PARTNER)
    made = web.propose(allowed_partners=[PARTNER])
    assert made.json()["terms"] == TERMS | {"recipient": PARTNER}


def test_a_revision_without_an_end_says_so(web):
    published(web)
    assert web.view()["revisions"][0]["until"] is None


NEW_YEAR, FEBRUARY = "2099-01-01T00:00:00Z", "2099-02-01T00:00:00Z"


@pytest.mark.parametrize(
    "first,then", [(None, NEW_YEAR), (NEW_YEAR, None), (NEW_YEAR, FEBRUARY)]
)
def test_the_end_of_a_published_revision_is_fixed(web, first, then):
    made = web.propose(valid_until=first).json()
    assert web.decide(made["id"], terms=made["terms"]).status_code == 200
    got = web.propose(valid_until=then)
    assert said(got) == (409, "Refused: the end of access is fixed.")
    assert web.propose(valid_until=first).status_code == 200


def test_an_approval_cannot_move_the_end_either(web):
    made = limited(web)
    assert web.decide(made["id"], terms=made["terms"]).status_code == 200
    asked = proposals.get(web.site.proposals, "alpha", made["id"])
    now = int(time.time())
    approval = {"by": "bob", "at": now, "replaces": None, "terms": TERMS}
    approval |= {k: made[k] for k in ("revision", "shell")}
    rest = asked["pins"], approval, LIFE, now
    with pytest.raises(Conflict, match="the end of access is fixed"):
        operations.submit(
            web.site.store, web.site.blobs, "alpha", ORDER, PRODUCT, *rest
        )


def soon(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + seconds))


def later(monkeypatch, seconds):
    monkeypatch.setattr(routes.time, "time", lambda now=time.time() + seconds: now)


def test_nothing_is_agreed_after_the_end(web, monkeypatch):
    over = (409, "Refused: access has ended.")
    assert said(web.propose(valid_until=soon(-1))) == over
    made = limited(web, soon(10))
    later(monkeypatch, 20)
    assert said(web.decide(made["id"], terms=made["terms"])) == over
    # Saying no is still possible.
    got = web.decide(made["id"], terms=made["terms"], decision="rejected")
    assert got.status_code == 200, got.text


def test_an_approval_that_waited_too_long_is_not_carried_out(web, monkeypatch):
    made = limited(web, soon(10))
    with monkeypatch.context() as m:
        m.setattr(operations, "current_epoch", lambda *_: None)
        web.decide(made["id"], terms=made["terms"])
    later(monkeypatch, 20)
    got = web.post(f"/proposals/{made['id']}/publish")
    assert said(got) == (409, "Refused: access has ended.")
    (item,) = web.view()["proposals"]
    assert item["state"] == "refused"
    assert item["events"][-1]["reason"] == "access has ended"
    assert web.view()["revisions"] == []


def test_nobody_asks_again_after_the_end(web, monkeypatch):
    made = limited(web, soon(15))
    web.decide(made["id"], terms=made["terms"])
    rev = made["revision"]
    web.done(rev, "store", "discover", "offer")
    oid = web.newest(rev, "negotiate")
    k, now = web.claim(rev, "negotiate")
    k.prepare(row(web.site.store, "alpha", oid)["intent"], now)
    k.bind(U1, now)
    k.block(now, "rejected")
    # That very second is too late already.
    end = float(inspection.instant(made["terms"]["until"]))
    monkeypatch.setattr(routes.time, "time", lambda: end)
    got = web.post(f"/revisions/{rev}/again", reason="x", operation=oid)
    assert said(got) == (409, "Refused: access has ended.")
    # Withdrawal is still open, and still needed.
    got = web.post(f"/revisions/{rev}/withdraw", reason="Over.")
    assert got.status_code == 200, got.text


def test_an_outdated_approval_is_not_even_stored(web, monkeypatch):
    made = limited(web)
    monkeypatch.setattr(web.settings, "exchange_recipient", "someone else")
    got = web.decide(made["id"], terms=made["terms"])
    assert said(got) == (409, "Refused: terms changed.")
    assert [p["state"] for p in web.view()["proposals"]] == ["proposed"]


@pytest.mark.parametrize(
    "change",
    [
        {"until": NEW_YEAR},  # an end that the policy does not know
        {"policy": inspection.UNTIL},  # a policy without its end
        {"policy": inspection.UNTIL, "until": "2099-01-01"},
        {"policy": inspection.UNTIL, "until": 1},
        {"extra": "x"},
    ],
)
def test_the_store_takes_only_the_two_forms_of_terms(change):
    with pytest.raises(Conflict, match="invalid terms"):
        proposals._agreed(TERMS | change, 0)
    assert proposals._agreed(TERMS, 0) == TERMS


def test_the_end_itself_is_too_late():
    terms = TERMS | {"policy": inspection.UNTIL, "until": NEW_YEAR}
    end = inspection.instant(NEW_YEAR)
    assert proposals._agreed(terms, end - 1) == terms
    with pytest.raises(Conflict, match="access has ended"):
        proposals._agreed(terms, end)


@pytest.mark.parametrize(
    "end", [4070908800, "4070908800", 4070908800000, "2099-01-01T00:00:00.0000009Z"]
)
def test_an_end_is_not_guessed_from_a_number_or_cut(web, end):
    assert said(web.propose(valid_until=end)) == (422, "Invalid request.")
    # The form in which a browser writes a whole second stays valid.
    got = web.propose(valid_until="2099-01-01T00:00:00.000Z")
    assert got.json()["terms"]["until"] == "2099-01-01T00:00:00Z"
