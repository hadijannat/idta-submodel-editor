# SPDX-License-Identifier: MPL-2.0
import json
from app.services.semantic import online_store
import os
import time
from pathlib import Path
import pytest
from app.services.semantic import online_service as svc
from app.services.semantic.online_store import OnlineError

REL = "0173-1#11-ECLASS99.0#001"
IREL = "fiction-1"
P = "0173-1#02-ZZZ991#001"
P2 = "0173-1#02-ZZZ992#001"
CLS = "0173-1#01-ZZZ990#001"
IP = "0112/2///61360_4#ZZZ981#001"
MADE_UP = "TOPSECRET-KEY-MATERIAL"


def _mk(root, org, prov, **kw):
    d = root / org / prov
    d.mkdir(parents=True, exist_ok=True)
    for p in (root, root / org, d):
        os.chmod(p, 0o700)
    cfg = dict(
        provider=prov,
        org=org,
        enabled=True,
        release=REL if prov == "eclass" else IREL,
        host="www.eclass-cdp.com" if prov == "eclass" else "cdd.fiction-iec.ch",
        licence="lic-1",
        rights="internal-use",
        rights_until=int(time.time()) + 3600,
        daily_limit=10,
        minute_limit=5,
        cache_seconds=600,
        allow_cache=True,
        timeout_seconds=5,
    )
    cfg.update(kw)
    for n, b in (
        ("online.json", json.dumps(cfg)),
        ("client.pem", "CERT"),
        ("client-key.pem", MADE_UP),
    ):
        (d / n).write_text(b)
        os.chmod(d / n, 0o600)


@pytest.fixture
def root(tmp_path):
    r = Path(os.path.realpath(tmp_path)) / "online"
    r.mkdir()
    _mk(r, "org-a", "eclass")
    _mk(r, "org-a", "iec_cdd")
    _mk(r, "org-b", "eclass")
    return r


def _ec(i=P, rel=REL, lang="en", **kw):
    d = {
        "irdi": i,
        "release": rel,
        "preferredName": {lang: "FictionLength"},
        "definition": {lang: "Fiction only."},
        "propertyType": "non-dependent",
        "propertyDataType": "String",
    }
    d.update(kw)
    return json.dumps(d).encode()


def _iec(i=IP, rel=IREL):
    return json.dumps(
        {
            "format": "studio-iec-cdd-property/1",
            "release": rel,
            "property": {
                "canonicalId": i,
                "kind": "property",
                "preferredName": {"en": "FictionWidth"},
            },
        }
    ).encode()


@pytest.fixture
def fetch(monkeypatch):
    calls = []

    def use(fn):
        def f(cfg, ident):
            calls.append((cfg.org, ident))
            return fn(cfg, ident)

        monkeypatch.setattr(svc.wire, "fetch", f)
        return calls

    return use


def test_eclass_success_provenance(root, fetch):
    calls = fetch(lambda c, i: _ec(i))
    r = svc.resolve(root, "org-a", "eclass", P, REL)
    assert r["provider"] == "eclass" and r["release"] == REL
    assert r["entry"]["canonicalId"] == P and r["entry"]["kind"] == "property"
    assert r["internalUseOnly"] and not r["embeddable"] and not r["cached"]
    assert len(r["sourceSha256"]) == 64 and calls == [("org-a", P)]


def test_iec_success(root, fetch):
    fetch(lambda c, i: _iec(i))
    r = svc.resolve(root, "org-a", "iec_cdd", IP, IREL)
    assert r["entry"]["canonicalId"] == IP and r["release"] == IREL


@pytest.mark.parametrize("lang", ["en", "en-Latn", "zh-Hans-CN", "es-419", "de-DE"])
def test_lang_shapes_accepted(root, fetch, lang):
    fetch(lambda c, i: _ec(i, lang=lang))
    r = svc.resolve(root, "org-a", "eclass", P, REL)
    assert r["entry"]["canonicalId"] == P


@pytest.mark.parametrize("ident", [CLS, "0173-1#02-ZZZ991", "ZZZ991", "urn:demo:x", ""])
def test_class_and_bad_shape_rejected(root, fetch, ident):
    calls = fetch(lambda c, i: _ec(i))
    with pytest.raises(OnlineError):
        svc.resolve(root, "org-a", "eclass", ident, REL)
    assert calls == []


@pytest.mark.parametrize(
    "body",
    [
        b'{"irdi":"%s","irdi":"%s"}' % (P.encode(), P.encode()),
        _ec(P2),
        _ec(rel="0173-1#11-ECLASS98.0#001"),
        _ec(lang="en_?"),
        _iec(),
        b"",
        b"not json",
        b"[]",
        json.dumps({"responses": [{}]}).encode(),
        _ec(preferredName={}),
    ],
)
def test_invalid_responses(root, fetch, body):
    fetch(lambda c, i: body)
    with pytest.raises(OnlineError) as e:
        svc.resolve(root, "org-a", "eclass", P, REL)
    assert e.value.code == "unavailable"


def test_wrong_release_or_provider(root, fetch):
    fetch(lambda c, i: _ec(i))
    for args in (
        ("eclass", P, "0173-1#11-ECLASS98.0#001"),
        ("bogus", P, REL),
        ("iec_cdd", P, IREL),
    ):
        with pytest.raises(OnlineError):
            svc.resolve(root, "org-a", *args)


def test_cost_cap(root, fetch):
    _mk(root, "org-a", "eclass", minute_limit=1, cache_seconds=0, allow_cache=False)
    fetch(lambda c, i: _ec(i))
    svc.resolve(root, "org-a", "eclass", P, REL)
    with pytest.raises(OnlineError) as e:
        svc.resolve(root, "org-a", "eclass", P2, REL)
    assert e.value.code == "budget"


def test_expiry(root, fetch):
    _mk(root, "org-a", "eclass", rights_until=int(time.time()) - 1)
    calls = fetch(lambda c, i: _ec(i))
    with pytest.raises(OnlineError):
        svc.resolve(root, "org-a", "eclass", P, REL)
    assert calls == []


def test_cache_revalidated_and_org_segregated(root, fetch):
    calls = fetch(lambda c, i: _ec(i))
    a = svc.resolve(root, "org-a", "eclass", P, REL)
    b = svc.resolve(root, "org-a", "eclass", P, REL)
    assert b["cached"] and b["sourceSha256"] == a["sourceSha256"] and len(calls) == 1
    c = svc.resolve(root, "org-b", "eclass", P, REL)
    assert not c["cached"] and calls[-1] == ("org-b", P)


def test_control_change_midflight_no_result(root, fetch):
    def f(c, i):
        _mk(root, "org-a", "eclass", licence="lic-2")
        return _ec(i)

    fetch(f)
    with pytest.raises(OnlineError):
        svc.resolve(root, "org-a", "eclass", P, REL)
    fetch(lambda c, i: _ec(i))
    assert not svc.resolve(root, "org-a", "eclass", P, REL)["cached"]


def test_no_secret_echo(root, fetch):
    def boom(c, i):
        raise RuntimeError(MADE_UP + str(c.key))

    fetch(boom)
    with pytest.raises(OnlineError) as e:
        svc.resolve(root, "org-a", "eclass", P, REL)
    assert MADE_UP not in str(e.value) and e.value.__cause__ is None
    s = svc.status(root, "org-a", "eclass")
    assert MADE_UP not in repr(s) and "client-key" not in repr(s)


def _d(root, org="org-a", prov="eclass"):
    return root / org / prov


def _flip(root, flags):
    def f(c, i):
        if c.org == "org-a":
            for fl in flags:
                online_store.switch(_d(root), fl, int(time.time()))
        return _ec(i)

    return f


@pytest.mark.parametrize("flags", [[False], [False, True]])
def test_switch_midfetch_aborts(root, fetch, flags):
    before = svc.status(root, "org-a", "eclass")["remainingDaily"]
    calls = fetch(_flip(root, flags))
    with pytest.raises(OnlineError):
        svc.resolve(root, "org-a", "eclass", P, REL)
    assert len(calls) == 1
    if flags[-1] is False:
        with pytest.raises(OnlineError):
            svc.status(root, "org-a", "eclass")
        with pytest.raises(OnlineError):
            svc.resolve(root, "org-a", "eclass", P, REL)
        assert len(calls) == 1
        online_store.switch(_d(root), True, int(time.time()))
    s = svc.status(root, "org-a", "eclass")
    assert s["cachedCount"] == 0 and s["remainingDaily"] == before - 1
    fetch(lambda c, i: _ec(i))
    assert not svc.resolve(root, "org-a", "eclass", P, REL)["cached"]


def test_purge_midfetch_rejects_no_refill(root, fetch):
    before = svc.status(root, "org-a", "eclass")["remainingDaily"]
    g0 = online_store.generation(_d(root))

    def f(c, i):
        online_store.purge(_d(root))
        return _ec(i)

    calls = fetch(f)
    with pytest.raises(OnlineError):
        svc.resolve(root, "org-a", "eclass", P, REL)
    assert len(calls) == 1
    assert online_store.generation(_d(root)) > g0
    s = svc.status(root, "org-a", "eclass")
    assert s["cachedCount"] == 0 and s["remainingDaily"] == before - 1


def test_disable_other_org_unaffected(root, fetch):
    calls = fetch(lambda c, i: _ec(i))
    svc.resolve(root, "org-b", "eclass", P, REL)
    online_store.switch(_d(root), False, int(time.time()))
    with pytest.raises(OnlineError):
        svc.resolve(root, "org-a", "eclass", P, REL)
    assert calls == [("org-b", P)]
    assert svc.resolve(root, "org-b", "eclass", P, REL)["cached"]
    fetch(lambda c, i: _iec(i))
    assert svc.resolve(root, "org-a", "iec_cdd", IP, IREL)["provider"] == "iec_cdd"
