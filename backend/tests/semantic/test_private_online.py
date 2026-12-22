# SPDX-License-Identifier: MPL-2.0
"""Private online semantic route tests: real RS256 tokens, pinned JWKS, no network."""

import json
import socket
import time
import types

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm

from app.config import get_settings
from app.dependencies import OIDCValidator, get_oidc_validator
from app.main import app
from app.routers import private_semantic as ps
from app.services.semantic import online_service

ISS, AUD, KID = "https://idp.test.invalid", "semantic-api", "k1"
ON, ST = "/api/semantic/private/online", "/api/semantic/private/online/status"
READ, ONLINE = "semantic:private:read", "semantic:private:online"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EVIL = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = {**RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True), "kid": KID}
BODY = {
    "provider": "eclass",
    "identifier": "0173-1#02-AAA000#001",
    "release": "r1",
    "confirm": True,
}
JSON = {"Content-Type": "application/json"}


def _tok(key=KEY, **over):
    c = {
        "iss": ISS,
        "aud": AUD,
        "sub": "u-1",
        "org": "org-a",
        "exp": int(time.time()) + 600,
        "permissions": [READ, ONLINE],
    }
    c.update(over)
    c = {k: v for k, v in c.items() if v is not None}
    return jwt.encode(c, key, algorithm="RS256", headers={"kid": KID})


def _h(t=None, **over):
    return {"Authorization": f"Bearer {t or _tok(**over)}", **JSON}


@pytest.fixture
def env(tmp_path, monkeypatch):
    def _no_net(*a, **k):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", _no_net)
    root = (tmp_path / "online").resolve()
    root.mkdir(mode=0o700)
    s = get_settings()
    for k, v in {
        "semantic_online_enabled": True,
        "semantic_online_root": root,
        "semantic_releases_enabled": False,
        "semantic_release_root": None,
        "semantic_enabled": True,
        "oidc_enabled": True,
        "oidc_issuer_url": ISS,
        "oidc_audience": AUD,
    }.items():
        monkeypatch.setattr(s, k, v, raising=False)
    v = OIDCValidator(s)
    v._jwks_cache = {"keys": [JWK]}
    monkeypatch.setitem(app.dependency_overrides, get_oidc_validator, lambda: v)
    calls = []

    def resolve(r, org, prov, ident, rel):
        calls.append((r, org, prov, ident, rel))
        entry = {"canonicalId": ident, "datatypeHint": "REAL_MEASURE"}
        return {
            "provider": prov,
            "identifier": ident,
            "release": rel,
            "org": org,
            "entry": entry,
        }

    def status(r, org, prov):
        return {
            "release": "r1",
            "remainingDaily": 5,
            "remainingMinute": 1,
            "cachedCount": 2,
        }

    monkeypatch.setattr(online_service, "resolve", resolve)
    monkeypatch.setattr(online_service, "status", status)
    yield TestClient(app), s, root, calls


def _priv(r):
    assert r.headers["cache-control"] == "no-store, private"
    assert "authorization" in {v.strip().lower() for v in r.headers["vary"].split(",")}
    assert r.headers["x-robots-tag"] == "noindex"


def test_success_private_headers_and_root_pinned(env):
    c, _, root, calls = env
    r = c.post(ON, json=BODY, headers=_h())
    assert r.status_code == 200 and r.json()["org"] == "org-a"
    _priv(r)
    assert calls == [(root, "org-a", "eclass", BODY["identifier"], "r1")]


def test_the_field_is_compared_but_never_sent(env):
    c, _, root, calls = env
    field = {"elementType": "Property", "valueType": "xs:string"}
    r = c.post(ON, json={**BODY, **field}, headers=_h()).json()
    assert r["preview"]["semanticId"] == BODY["identifier"]
    assert r["preview"]["warnings"] == [
        "Dictionary datatype suggests valueType xs:double"
    ]
    assert calls == [(root, "org-a", "eclass", BODY["identifier"], "r1")]
    assert c.post(ON, json=BODY, headers=_h()).json()["preview"]["warnings"] == []
    long = {**BODY, "valueType": "x" * 65}
    assert c.post(ON, json=long, headers=_h()).status_code == 422 and len(calls) == 2


def test_defaults_closed(env, monkeypatch):
    c, s, _, calls = env
    monkeypatch.setattr(s, "semantic_online_enabled", False, raising=False)
    assert c.post(ON, json=BODY, headers=_h()).status_code == 404
    monkeypatch.setattr(s, "semantic_online_enabled", 1, raising=False)
    assert c.post(ON, json=BODY, headers=_h()).status_code == 404
    monkeypatch.setattr(s, "semantic_online_enabled", True, raising=False)
    monkeypatch.setattr(s, "semantic_online_root", None, raising=False)
    assert c.get(ST, headers=_h()).status_code == 404
    assert calls == []


def test_oidc_disabled_or_bad_token(env, monkeypatch):
    c, s, _, calls = env
    r = c.post(ON, json=BODY, headers=JSON)
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    assert c.post(ON, json=BODY, headers=_h("garbage")).status_code == 401
    monkeypatch.setattr(s, "oidc_enabled", False)
    assert c.post(ON, json=BODY, headers=_h()).status_code == 404
    assert calls == []


@pytest.mark.parametrize("perms", [[READ], [ONLINE], [], ["semantic:private:history"]])
def test_permission_intersection(env, perms):
    c, _, _, calls = env
    assert c.post(ON, json=BODY, headers=_h(permissions=perms)).status_code == 403
    assert c.get(ST, headers=_h(permissions=perms)).status_code == 403
    assert calls == []


def test_claims_and_forged_expiry(env):
    c, _, _, calls = env
    far = int(time.time()) + 10**8
    assert c.post(ON, json=BODY, headers=_h(_tok(key=EVIL, exp=far))).status_code == 401
    assert (
        c.post(ON, json=BODY, headers=_h(exp=int(time.time()) - 5)).status_code == 401
    )
    assert c.post(ON, json=BODY, headers=_h(exp=str(far))).status_code in (401, 403)
    for over in ({"org": None}, {"sub": " "}, {"permissions": READ}, {"org": "../x"}):
        assert c.post(ON, json=BODY, headers=_h(**over)).status_code in (401, 403)
    assert c.post(ON, json=BODY, headers=_h(aud="other")).status_code == 401
    assert calls == []


def test_org_isolation(env):
    c, _, _, calls = env
    r = c.post(ON, json=BODY, headers=_h(org="org-b"))
    assert r.status_code == 200 and calls[-1][1] == "org-b"
    r = c.post(ON, json={**BODY, "org": "org-a"}, headers=_h(org="org-b"))
    assert r.status_code == 422 and len(calls) == 1


@pytest.mark.parametrize("v", [False, 1, "true", None])
def test_confirm_must_be_true(env, v):
    c, _, _, calls = env
    assert c.post(ON, json={**BODY, "confirm": v}, headers=_h()).status_code == 422
    b = dict(BODY)
    b.pop("confirm")
    assert c.post(ON, json=b, headers=_h()).status_code == 422
    assert calls == []


def test_extra_duplicate_size_root_override(env):
    c, _, _, calls = env
    for extra in ({"root": "/tmp"}, {"x": 1}):
        assert c.post(ON, json={**BODY, **extra}, headers=_h()).status_code == 422
    dup = json.dumps(BODY)[:-1] + ', "provider": "iec_cdd"}'
    assert c.post(ON, content=dup, headers=_h()).status_code == 422
    big = json.dumps({**BODY, "identifier": "a" * 4000})
    assert c.post(ON, content=big, headers=_h()).status_code in (400, 413, 422)
    assert c.post(ON, content="[]", headers=_h()).status_code == 422
    h = {**_h(), "Content-Type": "text/plain"}
    assert c.post(ON, content=json.dumps(BODY), headers=h).status_code == 415
    assert calls == []


def test_no_query(env):
    c, _, _, calls = env
    assert c.post(ON + "?root=/etc", json=BODY, headers=_h()).status_code == 400
    assert c.get(ST + "?x=1", headers=_h()).status_code == 400
    assert calls == []


def test_no_shared_releases_requirement(env):
    c, s, _, _ = env
    assert not getattr(s, "semantic_releases_enabled", False)
    assert c.post(ON, json=BODY, headers=_h()).status_code == 200
    r = c.get(ST, headers=_h())
    assert r.status_code == 200
    _priv(r)


@pytest.mark.parametrize(
    "exc,code",
    [
        (lambda: online_service.OnlineError("budget"), 429),
        (lambda: online_service.OnlineError("upstream /secret/path"), 503),
        (lambda: RuntimeError("boom /etc/passwd"), 503),
    ],
)
def test_lookup_errors_unavailable_and_budget(env, monkeypatch, exc, code):
    c, _, _, _ = env

    def bad(*a, **k):
        raise exc()

    monkeypatch.setattr(online_service, "resolve", bad)
    r = c.post(ON, json=BODY, headers=_h())
    assert r.status_code == code
    _priv(r)
    assert "secret" not in r.text and "passwd" not in r.text


def test_token_expires_in_threadpool(env, monkeypatch):
    c, _, _, calls = env
    now = [time.time()]
    monkeypatch.setattr(ps, "time", types.SimpleNamespace(time=lambda: now[0]))

    def slow(r, org, prov, ident, rel):
        calls.append(org)
        now[0] += 10**4
        return {"org": org}

    monkeypatch.setattr(online_service, "resolve", slow)
    r = c.post(ON, json=BODY, headers=_h())
    assert r.status_code == 401 and "org" not in r.json()
    _priv(r)
    assert calls == ["org-a"]


def test_status_errors(env, monkeypatch):
    c, _, _, _ = env

    def status(r, org, prov):
        if prov == "iec_cdd":
            raise RuntimeError("leak /secret")
        return {
            "release": "r1",
            "remainingDaily": 5,
            "remainingMinute": 1,
            "cachedCount": 2,
        }

    monkeypatch.setattr(online_service, "status", status)
    r = c.get(ST, headers=_h())
    assert r.status_code == 200
    _priv(r)
    p = {x["provider"]: x for x in r.json()["providers"]}
    assert p["eclass"]["health"] == "ready"
    assert p["iec_cdd"] == {"provider": "iec_cdd", "health": "unavailable"}
    assert "secret" not in r.text
    monkeypatch.setattr(online_service, "status", lambda *a: {})
    r = c.get(ST, headers=_h())
    assert all(x["health"] == "unavailable" for x in r.json()["providers"])


@pytest.mark.parametrize(
    "over",
    [
        {"env": "development", "oidc_enabled": True},
        {"env": "production", "oidc_enabled": False},
        {"env": "production", "oidc_enabled": True},
        {"env": "development", "oidc_enabled": False, "semantic_demo_enabled": False},
        {
            "env": "development",
            "oidc_enabled": False,
            "semantic_eclass_online_enabled": False,
        },
        {"env": "development", "oidc_enabled": False, "semantic_enabled": False},
    ],
)
def test_legacy_public_gateway_disabled(env, monkeypatch, over):
    _, s, _, _ = env
    from app.services.semantic.service import SemanticService

    base = {
        "semantic_enabled": True,
        "semantic_eclass_online_enabled": True,
        "semantic_demo_enabled": True,
        "semantic_online_enabled": True,
    }
    for k, v in {**base, **over}.items():
        monkeypatch.setattr(s, k, v, raising=False)
    prov = SemanticService()._providers["eclass_online"]
    assert prov._enabled is False
    assert prov.status()[0] == "disabled"


def test_status_expires_in_threadpool(env, monkeypatch):
    c, _, _, _ = env
    now = [time.time()]
    monkeypatch.setattr(ps, "time", types.SimpleNamespace(time=lambda: now[0]))

    def status(r, org, prov):
        now[0] += 10**4
        return {
            "release": "r1",
            "remainingDaily": 5,
            "remainingMinute": 1,
            "cachedCount": 2,
        }

    monkeypatch.setattr(online_service, "status", status)
    r = c.get(ST, headers=_h())
    assert r.status_code == 401 and "providers" not in r.text
    assert r.headers["www-authenticate"] == "Bearer"
    _priv(r)


@pytest.mark.parametrize("exp", ["abc", "", str(int(time.time()) + 10**8)])
def test_invalid_string_exp(env, exp):
    c, _, _, calls = env
    assert c.post(ON, json=BODY, headers=_h(exp=exp)).status_code in (401, 403)
    assert c.get(ST, headers=_h(exp=exp)).status_code in (401, 403)
    assert calls == []


def test_settings_defaults_off():
    from app.config import Settings

    f = Settings.model_fields
    for name in (
        "semantic_online_enabled",
        "semantic_releases_enabled",
        "semantic_eclass_online_enabled",
    ):
        assert f[name].default is False
    for name in ("semantic_online_root", "semantic_release_root"):
        assert f[name].default is None


def test_no_outbound_default_and_disabled_search(env, monkeypatch):
    import asyncio

    from app.services.semantic.service import SemanticService

    _, s, _, _ = env
    seen = []

    def rec(*a, **k):
        seen.append(a)
        raise OSError("blocked")

    monkeypatch.setattr(socket.socket, "connect", rec)
    monkeypatch.setattr(socket, "getaddrinfo", rec)
    SemanticService()
    monkeypatch.setattr(s, "semantic_enabled", False, raising=False)
    assert asyncio.run(SemanticService().search("pump", None, None, "en", 5, 0)) == (
        [],
        0,
    )
    assert seen == []
