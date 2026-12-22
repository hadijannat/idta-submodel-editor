# SPDX-License-Identifier: MPL-2.0
"""Switching releases over HTTP, and the record of who did it."""

import json
import os
from pathlib import Path

import pytest

from app.config import get_settings
from app.services.semantic import releases, service
from app.services.semantic.release_meta import Expired
from app.services.semantic.releases import ReleaseStore
from tests.semantic import test_private_auth as base
from tests.semantic.test_private_auth import H, HIST, READ, URL, env, tok  # noqa: F401

SWITCH = "semantic:private:release"
ADMIN = [READ, HIST, SWITCH]


@pytest.fixture
def two(env, monkeypatch):  # noqa: F811
    client, settings = env[:2]
    monkeypatch.setattr(settings, "oidc_client_id", "studio")
    root = settings.semantic_release_root
    ids = {m.version: m.release_id for m in ReleaseStore(root).list("org-a", "eclass")}
    active = ReleaseStore(root).active("org-a", "eclass")[0]
    other = next(v for v in ids.values() if v != active.release_id)
    return client, ReleaseStore(root), active.release_id, other


def _switch(client, to, expected, perms=ADMIN, **over):
    body = {
        "provider": "eclass",
        "releaseId": to,
        "expected": expected,
        "reason": "New contract",
        **over,
    }
    return client.post(
        URL + "/active", json=body, headers=H(tok(permissions=perms, sub="admin-1"))
    )


def _overview(client, perms=ADMIN):
    found = client.get(URL, headers=H(tok(permissions=perms))).json()["providers"]
    return {p["provider"]: p for p in found}


def test_a_switch_and_the_way_back_are_recorded(two):
    client, _, first, second = two
    assert _switch(client, second, first).status_code == 200
    assert _overview(client)["eclass"]["active"]["releaseId"] == second
    assert _switch(client, first, second, reason="Wrong units").status_code == 200
    changes = _overview(client)["eclass"]["changes"]
    assert [(c["to"], c["by"], c["reason"], c["done"]) for c in changes[:2]] == [
        (first, "admin-1", "Wrong units", True),
        (second, "admin-1", "New contract", True),
    ]
    # The command line leaves its mark as well.
    assert changes[-1]["by"] == "local operator" and changes[-1]["from"] is None


def test_only_the_seen_release_is_replaced(two):
    client, store, first, second = two
    assert _switch(client, second, None).status_code == 409
    assert _switch(client, second, second).status_code == 409
    assert store.active("org-a", "eclass")[0].release_id == first


@pytest.mark.parametrize(
    "perms", [[READ], [READ, HIST], [SWITCH], [READ, "semantic:private:online"]]
)
def test_switching_needs_its_own_permission(two, perms):
    client, store, first, second = two
    assert _switch(client, second, first, perms).status_code == 403
    assert store.active("org-a", "eclass")[0].release_id == first


@pytest.mark.parametrize(
    "bad",
    [
        {"reason": " "},
        {"reason": ""},
        {"releaseId": "../x"},
        {"provider": "demo"},
        {"extra": 1},
    ],
)
def test_malformed_requests_change_nothing(two, bad):
    client, store, first, second = two
    assert _switch(client, second, first, **bad).status_code == 422
    assert store.active("org-a", "eclass")[0].release_id == first


def test_foreign_and_damaged_releases_are_refused(two):
    client, store, first, second = two
    foreign = store.list("org-b", "eclass")[0].release_id
    assert _switch(client, foreign, first).status_code == 404
    assert _switch(client, "0" * 64, first).status_code == 404
    index = store.root / "org-a" / "eclass" / second / "semantic.sqlite"
    index.write_bytes(index.read_bytes() + b"x")
    assert _switch(client, second, first).status_code == 409
    assert store.active("org-a", "eclass")[0].release_id == first


def test_a_change_that_never_happened_is_not_reported_as_done(two, monkeypatch):
    client, store, first, second = two
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError()))
    assert _switch(client, second, first).status_code == 409
    monkeypatch.setattr(os, "replace", real)
    newest, *rest = store.changes("org-a", "eclass")
    assert (newest["to"], newest["done"]) == (second, False)
    assert rest[0]["done"] is True
    assert _switch(client, second, first).status_code == 200
    assert [c["done"] for c in store.changes("org-a", "eclass")][:3] == [
        True,
        False,
        True,
    ]


def test_half_a_line_neither_hides_nor_breaks_the_record(two):
    client, store, first, second = two
    log = store.root / "org-a" / "eclass" / ".changes.jsonl"
    with log.open("ab") as fh:
        fh.write(b'{"at": 1, "by"')
    assert _switch(client, second, first).status_code == 200
    found = store.changes("org-a", "eclass")
    assert found[0]["to"] == second and found[0]["done"] is True
    assert found[1] == {"unreadable": True}
    assert found[2]["done"] is True
    assert all(json.loads(x) for x in log.read_text().splitlines() if "reason" in x)


def test_the_overview_says_why_nothing_is_active(two):
    client, store, *_ = two
    found = _overview(client)
    assert found["iec_cdd"]["reason"] == "missing"
    assert "reason" not in found["eclass"]
    (store.root / "org-a" / "eclass" / "active.json").write_text("{}")
    broken = _overview(client)["eclass"]
    assert (broken["health"], broken["reason"]) == ("unavailable", "invalid")


def test_a_release_that_has_ended_can_be_replaced(two, monkeypatch):
    client, store, first, second = two
    real = ReleaseStore.active

    def ended(self, org, provider):
        found = real(self, org, provider)
        if found and found[0].release_id == first:
            raise Expired("expired")
        return found

    monkeypatch.setattr(ReleaseStore, "active", ended)
    seen = _overview(client)["eclass"]
    assert (seen["active"], seen["reason"]) == (None, "expired")
    assert seen["selected"] == first  # without it nobody could name what to replace
    assert _switch(client, second, seen["active"]).status_code == 409
    assert _switch(client, second, seen["selected"]).status_code == 200
    assert _overview(client)["eclass"]["active"]["releaseId"] == second


def test_only_readers_of_the_history_see_who_switched(two):
    seen = _overview(two[0], [READ])["eclass"]
    assert "changes" not in seen and "selected" not in seen


@pytest.mark.parametrize(("perms", "may"), [([READ], False), (ADMIN, True)])
def test_the_answer_says_whether_a_person_may_switch(two, perms, may):
    got = two[0].get(URL, headers=H(tok(permissions=perms))).json()
    assert got["maySwitch"] is may


def test_login_names_no_secret_and_nothing_when_disabled(two, monkeypatch):
    client = two[0]
    monkeypatch.setattr(get_settings(), "oidc_client_secret", "hidden", raising=False)
    found = client.get("/api/semantic/private/login")
    assert found.json()["configured"] is True and "hidden" not in found.text
    assert found.json()["issuer"] == base.ISS
    monkeypatch.setattr(get_settings(), "semantic_releases_enabled", False)
    assert client.get("/api/semantic/private/login").json() == {"configured": False}


def test_a_web_service_answers_only_when_it_is_named(monkeypatch):
    s = get_settings()
    for key, value in {
        "env": "development",
        "semantic_enabled": True,
        "semantic_demo_enabled": True,
        "semantic_eclass_online_enabled": True,
        "oidc_enabled": False,
    }.items():
        monkeypatch.setattr(s, key, value)
    found = service.SemanticService()
    assert {"eclass_online", "demo"} <= set(found._providers)
    everyone = [p.id for p in found._select_providers(None)]
    assert everyone == ["eclass_offline", "iec_cdd_offline"]
    assert [p.id for p in found._select_providers("eclass_online")] == ["eclass_online"]


def _index(store, release, org="org-a"):
    return store.root / org / "eclass" / release / "semantic.sqlite"


def _damage(store, release):
    index = _index(store, release)
    index.write_bytes(index.read_bytes() + b"x")


@pytest.mark.parametrize("broken", ["active", "other"])
def test_a_damaged_release_does_not_hide_the_healthy_ones(two, broken):
    client, store, first, second = two
    bad, good = (first, second) if broken == "active" else (second, first)
    _damage(store, bad)
    seen = _overview(client)["eclass"]
    assert {"provider": "eclass", "releaseId": bad, "status": "damaged"} in seen[
        "history"
    ]
    assert seen["selected"] == first
    if broken == "active":
        assert (seen["active"], seen["reason"]) == (None, "invalid")
        listed = {h["releaseId"]: h["status"] for h in seen["history"]}
        assert listed == {good: "readonly", bad: "damaged"}
        assert _switch(client, good, seen["selected"]).status_code == 200
    else:
        assert seen["active"]["releaseId"] == good
    with pytest.raises(ValueError):  # the command line still reports it
        store.list("org-a", "eclass")


def test_lost_files_are_damage_and_not_an_empty_shelf(two):
    client, store, first, _ = two
    _index(store, first).unlink()
    assert _overview(client)["eclass"]["reason"] == "invalid"
    assert store.health("org-a", "eclass") == "invalid"


def test_a_crash_while_switching_does_not_block_the_next_switch(two):
    client, store, first, second = two
    base_ = store.root / "org-a" / "eclass"
    for name in (".active.tmp", f".active.{os.getpid()}.tmp"):
        (base_ / name).write_text("half")
    assert _switch(client, second, first).status_code == 200
    assert _switch(client, first, second).status_code == 200


def test_a_damaged_record_is_not_blamed_on_the_release(two):
    client, store, first, second = two
    base_ = store.root / "org-a" / "eclass"
    os.chmod(base_ / ".changes.jsonl", 0o644)
    assert _overview(client)["eclass"]["changes"] is None
    refused = _switch(client, second, first)
    assert refused.status_code == 409 and "record of releases" in refused.text
    assert store.active("org-a", "eclass")[0].release_id == first
    os.chmod(base_ / ".changes.jsonl", 0o600)
    (base_ / "active.json").write_text("{}")
    refused = _switch(client, second, first)
    assert refused.status_code == 409 and "record of releases" in refused.text
    # The log itself is readable, only nobody can tell what took effect.
    changes = _overview(client)["eclass"]["changes"]
    assert changes and {c["done"] for c in changes} == {None}


def test_a_badly_kept_folder_does_not_hide_the_other_dictionary(two):
    client, store, first, _ = two
    other = store.root / "org-a" / "iec_cdd"
    other.mkdir(exist_ok=True)
    os.chmod(other, 0o755)
    found = _overview(client)
    assert found["iec_cdd"]["reason"] == "invalid" and not found["iec_cdd"]["history"]
    assert found["eclass"]["active"]["releaseId"] == first


@pytest.mark.parametrize(
    "ask", [{"op": "search", "query": "a\0b"}, {"identifier": "\0"}]
)
def test_a_text_with_a_zero_byte_does_not_blame_the_release(two, ask):
    body = {"op": "resolve", "provider": "eclass", **ask}
    url = URL.replace("releases", "lookup")
    found = two[0].post(url, json=body, headers=H(tok(permissions=ADMIN)))
    assert found.status_code == 422


def test_a_switch_stays_in_the_organisation_of_the_person(two):
    client, store, first, second = two
    mine = store.active("org-b", "eclass")[0].release_id
    other = next(
        m.release_id for m in store.list("org-b", "eclass") if m.release_id != mine
    )
    body = {
        "provider": "eclass",
        "releaseId": other,
        "expected": mine,
        "reason": "Ours",
    }
    head = H(tok(permissions=ADMIN, org="org-b", sub="admin-b"))
    assert client.post(URL + "/active", json=body, headers=head).status_code == 200
    assert store.active("org-b", "eclass")[0].release_id == other
    assert store.active("org-a", "eclass")[0].release_id == first
    del body["expected"]  # it must be said, also if nothing was active
    assert client.post(URL + "/active", json=body, headers=head).status_code == 422


def test_each_refusal_says_what_is_wrong(two, monkeypatch):
    client, _, first, second = two
    assert "in the meantime" in _switch(client, second, second).text

    def ended(*a, **k):
        raise Expired("expired")

    monkeypatch.setattr(ReleaseStore, "load", ended)
    assert "has expired" in _switch(client, second, first).text


def test_a_sign_in_that_ends_on_the_way_changes_nothing(two, monkeypatch):
    client, store, first, second = two
    from app.routers import private_semantic

    async def slow(work):
        monkeypatch.setattr(private_semantic.time, "time", lambda: 9e9)
        return work()

    monkeypatch.setattr(private_semantic, "run_in_threadpool", slow)
    assert _switch(client, second, first).status_code == 401
    monkeypatch.undo()
    assert store.active("org-a", "eclass")[0].release_id == first


def test_the_release_is_compared_only_once_nobody_else_can_switch(two, monkeypatch):
    client, store, first, second = two
    real = ReleaseStore._lock
    raced = []

    def lock(self, base_):
        if not raced:
            raced.append(True)
            store.activate("org-a", "eclass", second, by="faster")
        return real(self, base_)

    monkeypatch.setattr(ReleaseStore, "_lock", lock)
    assert _switch(client, second, first).status_code == 409
    assert store.changes("org-a", "eclass")[0]["by"] == "faster"


def test_the_record_is_on_the_disk_before_the_switch(two, monkeypatch):
    client, store, first, second = two
    log = os.stat(store.root / "org-a" / "eclass" / ".changes.jsonl").st_ino
    order = []
    sync, move = os.fsync, os.replace

    def synced(fd):
        order.append(os.fstat(fd).st_ino)
        sync(fd)

    def moved(*a):
        order.append("switch")
        move(*a)

    monkeypatch.setattr(os, "fsync", synced)
    monkeypatch.setattr(os, "replace", moved)
    assert _switch(client, second, first).status_code == 200
    assert order.index(log) < order.index("switch")


def test_a_long_record_starts_with_a_whole_line(two, monkeypatch):
    client, store, first, second = two
    assert _switch(client, second, first).status_code == 200
    log = (store.root / "org-a" / "eclass" / ".changes.jsonl").read_bytes()
    newest = log.splitlines(keepends=True)[-1]
    monkeypatch.setattr(releases, "_LOG_LIMIT", len(newest) + 5)
    assert [c["to"] for c in store.changes("org-a", "eclass")] == [second]


def test_an_unusable_release_is_not_an_unknown_identifier(two):
    client, store, first, second = two
    url = URL.replace("/releases", "/lookup")
    known = {
        "op": "search",
        "provider": "eclass",
        "query": "Len",
    }
    unknown = {
        "op": "resolve",
        "provider": "eclass",
        "identifier": "urn:demo:eclass:none",
    }
    ask = lambda body: client.post(url, json=body, headers=H(tok(permissions=ADMIN)))  # noqa: E731
    assert ask(known).status_code == 200 and ask(unknown).status_code == 404
    _damage(store, second)
    assert ask({**known, "releaseId": second}).status_code == 409
    _damage(store, first)
    assert ask(known).status_code == ask(unknown).status_code == 409


@pytest.mark.parametrize("name", ["oidc_client_id", "oidc_issuer_url", "oidc_audience"])
def test_a_sign_in_that_cannot_work_is_not_offered(two, monkeypatch, name):
    monkeypatch.setattr(get_settings(), name, "")
    found = two[0].get("/api/semantic/private/login")
    assert found.json() == {"configured": False}


def test_a_broken_setup_is_not_reported_as_no_setup(two, monkeypatch):
    monkeypatch.setattr(get_settings(), "semantic_release_root", Path("relative"))
    assert two[0].get("/api/semantic/private/login").status_code == 503
