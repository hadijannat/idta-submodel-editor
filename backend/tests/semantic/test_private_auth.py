# SPDX-License-Identifier: MPL-2.0
"""Private semantic auth gate tests: real RS256 tokens, pinned JWKS, no network."""

import logging
import hashlib

from app.services.semantic.private_service import (
    PrivateLookup,
    PrivateLookupError,
    lookup,
)
from app.services.semantic.releases import ReleaseStore
import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm

from app.config import get_settings
from app.dependencies import OIDCValidator, get_oidc_validator
from app.main import app
from scripts.semantic_release import main as cli

ISS, AUD, KID = "https://idp.test.invalid", "semantic-api", "k1"
URL = "/api/semantic/private/releases"
LOOKUP = "/api/semantic/private/lookup"
READ, HIST = "semantic:private:read", "semantic:private:history"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = {**RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True), "kid": KID}


def tok(key=KEY, **over):
    c = {
        "iss": ISS,
        "aud": AUD,
        "sub": "u-1",
        "org": "org-a",
        "exp": int(time.time()) + 600,
        "permissions": [READ],
    }
    c.update(over)
    c = {k: v for k, v in c.items() if v is not None}
    return jwt.encode(c, key, algorithm="RS256", headers={"kid": KID})


def H(t):
    return {"Authorization": f"Bearer {t}"}


def publish(root, tmp, org, ver):
    src = tmp / f"{org}{ver}.json"
    src.write_text(
        json.dumps(
            [
                {
                    "canonicalId": f"urn:demo:eclass:{org}",
                    "canonicalIri": "urn:demo:a",
                    "kind": "property",
                    "preferredName": "Len",
                    "definition": "d",
                    "datatypeHint": "real",
                    "unitHint": "mm",
                    "synonyms": [],
                }
            ]
        )
    )

    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    base = ["--root", str(root), "--org", org, "--provider", "eclass"]
    assert (
        cli(
            [
                "publish",
                *base,
                "--source",
                str(src),
                "--sha256",
                sha,
                "--rights",
                "internal-use",
                "--expires-at",
                "2099-01-01T00:00:00+00:00",
                "--version",
                ver,
                "--licence",
                "LIC-1",
            ]
        )
        == 0
    )
    return base


@pytest.fixture
def env(tmp_path, monkeypatch, capsys):
    root = tmp_path / "store"
    root.mkdir(mode=0o700)
    for org in ("org-a", "org-b"):
        base = publish(root, tmp_path, org, "v1")
        publish(root, tmp_path, org, "v2")
        capsys.readouterr()
        cli(["list", *base])
        rels = json.loads(capsys.readouterr().out)["releases"]
        cli(["activate", *base, "--release-id", rels[0]["release_id"]])
        capsys.readouterr()
    s = get_settings()
    for k, v in {
        "semantic_releases_enabled": True,
        "semantic_release_root": root,
        "semantic_enabled": True,
        "oidc_enabled": True,
        "oidc_issuer_url": ISS,
        "oidc_audience": AUD,
    }.items():
        monkeypatch.setattr(s, k, v, raising=False)
    v = OIDCValidator(s)
    v._jwks_cache = {"keys": [JWK]}
    monkeypatch.setitem(app.dependency_overrides, get_oidc_validator, lambda: v)
    yield TestClient(app), s


def test_two_orgs_isolated_no_store(env):
    c, _ = env
    a = c.get(URL, headers=H(tok()))
    b = c.get(URL, headers=H(tok(org="org-b", sub="u-2")))
    assert a.status_code == b.status_code == 200
    assert "no-store" in a.headers["cache-control"]
    assert "authorization" in {v.strip().lower() for v in a.headers["vary"].split(",")}
    ra = a.json()["providers"][0]["active"]["releaseId"]
    rb = b.json()["providers"][0]["active"]["releaseId"]
    assert ra != rb and rb not in a.text and "history" not in a.json()["providers"][0]


def test_history_permission(env):
    c, _ = env
    r = c.get(URL, headers=H(tok(permissions=[READ, HIST])))
    ent = r.json()["providers"][0]
    assert r.status_code == 200 and len(ent["history"]) == 1
    assert ent["history"][0]["status"] == "readonly"


@pytest.mark.parametrize(
    "over,code",
    [
        ({"sub": None}, 403),
        ({"exp": None}, 403),
        ({"aud": "other"}, 401),
        ({"iss": "https://evil.invalid"}, 401),
        ({"permissions": ["x"]}, 403),
        ({"permissions": READ}, 403),
        ({"permissions": [READ, 1]}, 403),
        ({"exp": int(time.time()) - 10}, 401),
    ],
)
def test_claim_failures(env, over, code):
    c, _ = env
    r = c.get(URL, headers=H(tok(**over)))
    assert r.status_code == code and "no-store" in r.headers["cache-control"]


def test_no_auth_and_bad_tokens_no_echo(env):
    c, _ = env
    assert c.get(URL).status_code == 401
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for t in ("garbage.tok.SECRETX", tok(key=other)):
        r = c.get(URL, headers=H(t))
        assert r.status_code == 401
        assert (
            r.json()["message"] == "Authentication required."
            and r.json()["detail"] is None
        )
        assert "SECRETX" not in r.text and "Signature" not in r.text


def test_disabled_fails_closed(env, monkeypatch):
    c, s = env
    monkeypatch.setattr(s, "semantic_releases_enabled", False, raising=False)
    assert c.get(URL, headers=H(tok())).status_code == 404
    monkeypatch.setattr(s, "semantic_releases_enabled", True, raising=False)
    monkeypatch.setattr(s, "semantic_release_root", "/not/a/path", raising=False)
    assert c.get(URL, headers=H(tok())).status_code == 404
    monkeypatch.setattr(s, "semantic_release_root", None, raising=False)
    assert c.get(URL).status_code == 404


def test_cross_org_controls_ignored(env):
    c, _ = env
    own = c.get(URL, headers=H(tok())).json()
    assert c.get(URL + "?org=org-b", headers=H(tok())).status_code == 400
    r = c.get(URL, headers={**H(tok()), "X-Org": "org-b"})
    assert r.json() == own
    rb = c.get(URL, headers=H(tok(org="org-b"))).text
    denied_response = c.post(
        LOOKUP,
        headers={**H(tok()), "X-Org": "org-b"},
        json={"org": "org-b", "query": "urn:demo:eclass:org-b"},
    )
    assert (
        denied_response.status_code in (404, 422)
        and "org-b" not in denied_response.text
    )
    assert (
        json.loads(rb)["providers"][0]["active"]["releaseId"]
        not in denied_response.text
    )


JH = {"Content-Type": "application/json"}


def _post(c, body, t=None, raw=None):
    h = {**H(t or tok()), **JH}
    if raw is not None:
        return c.post(LOOKUP, headers=h, content=raw)
    return c.post(LOOKUP, headers=h, json=body)


def _rels(c, org="org-a"):
    p = c.get(URL, headers=H(tok(org=org, permissions=[READ, HIST]))).json()
    e = p["providers"][0]
    return e["active"], e["history"][0]


def test_lookup_active_resolve_details(env):
    c, _ = env
    act, _ = _rels(c)
    r = _post(
        c,
        {"op": "resolve", "provider": "eclass", "identifier": "urn:demo:eclass:org-a"},
    )
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    j = r.json()
    assert j["status"] == "active" and j["releaseId"] == act["releaseId"]
    assert j["internalUseOnly"] is True and j["embeddable"] is False
    assert j["total"] == 1 and j["results"][0]["canonicalId"] == "urn:demo:eclass:org-a"
    assert j["sourceSha256"] == act["sourceSha256"]


def test_lookup_exact_pin_requires_history(env):
    c, _ = env
    act, old = _rels(c)
    q = {
        "op": "search",
        "provider": "eclass",
        "query": "Len",
        "releaseId": old["releaseId"],
    }
    assert _post(c, q).status_code == 404
    r = _post(c, q, tok(permissions=[READ, HIST]))
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "readonly" and j["releaseId"] == old["releaseId"]
    assert j["version"] == old["version"] != act["version"]
    pin = {**q, "releaseId": act["releaseId"]}
    assert _post(c, pin).json()["status"] == "active"


def test_lookup_wrong_org_release_denied(env):
    c, _ = env
    b_act, _ = _rels(c, "org-b")
    r = _post(
        c,
        {
            "op": "search",
            "provider": "eclass",
            "query": "Len",
            "releaseId": b_act["releaseId"],
        },
        tok(permissions=[READ, HIST]),
    )
    assert r.status_code == 404 and b_act["releaseId"] not in r.text
    assert "no-store" in r.headers["cache-control"]


@pytest.mark.parametrize(
    "body,raw",
    [
        ({"op": "search", "provider": "eclass", "query": "Len", "lang": "EN"}, None),
        ({"op": "search", "provider": "eclass", "query": "Len", "foo": 1}, None),
        ({"op": "drop", "provider": "eclass", "query": "Len"}, None),
        ({"op": "resolve", "provider": "eclass", "identifier": " x"}, None),
        (None, b'{"op":"search","op":"search","provider":"eclass","query":"L"}'),
        (None, b"[1]"),
    ],
)
def test_lookup_invalid_requests(env, body, raw):
    c, _ = env
    r = _post(c, body, raw=raw)
    assert r.status_code == 422 and r.json()["message"] == "Invalid request."
    assert "no-store" in r.headers["cache-control"]


def test_lookup_language_and_media(env):
    c, _ = env
    r = _post(
        c, {"op": "search", "provider": "eclass", "query": "Len", "lang": "de-DE"}
    )
    assert r.status_code == 200
    r = c.post(
        LOOKUP, headers={**H(tok()), "Content-Type": "text/plain"}, content=b"{}"
    )
    assert r.status_code == 415


# --- standalone service cases (real published release) ---
def _pub(root, tmp, org, prov, entries, ver="v1"):
    src = tmp / f"{org}{prov}{ver}.json"
    src.write_text(json.dumps(entries))
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    base = ["--root", str(root), "--org", org, "--provider", prov]
    assert (
        cli(
            [
                "publish",
                *base,
                "--source",
                str(src),
                "--sha256",
                sha,
                "--rights",
                "internal-use",
                "--expires-at",
                "2099-01-01T00:00:00+00:00",
                "--version",
                ver,
                "--licence",
                "LIC-1",
            ]
        )
        == 0
    )
    return base


def _e(cid, kind, details=None, unit=None):
    d = {
        "canonicalId": cid,
        "canonicalIri": cid,
        "kind": kind,
        "preferredName": cid,
        "definition": "d",
        "datatypeHint": "string",
        "unitHint": unit,
        "synonyms": [],
    }
    if details is not None:
        d.update(details)
    return d


@pytest.fixture
def svc(tmp_path, capsys):
    root = tmp_path / "s"
    root.mkdir(mode=0o700)
    for prov, p in (("eclass", "urn:demo:eclass:"), ("iec_cdd", "urn:demo:iec_cdd:")):
        ents = [
            _e(p + "C1", "class", {"propertyIds": [p + "P1", p + "P2", p + "P3"]}),
            _e(p + "C2", "class", {"propertyIds": [p + "P1"]}),
            _e(p + "P1", "property", {"unitId": p + "mm"}, unit="mm"),
            _e(p + "P2", "property", {"deprecated": True, "replacementId": p + "P3"}),
            _e(
                p + "P3",
                "property",
                {"allowedValues": [{"value": "red", "id": p + "Red", "label": "Red"}]},
            ),
        ]
        base = _pub(root, tmp_path, "org-c", prov, ents)
        capsys.readouterr()
        cli(["list", *base])
        rid = json.loads(capsys.readouterr().out)["releases"][0]["release_id"]
        cli(["activate", *base, "--release-id", rid])
        capsys.readouterr()
    return ReleaseStore(root)


def _q(**kw):
    return PrivateLookup(**{"op": "suggest", "provider": "eclass", **kw})


def test_class_properties_exclude_deprecated(svc):
    out = lookup(svc, "org-c", _q(identifier="urn:demo:eclass:C1"))
    ids = [r["canonicalId"] for r in out["results"]]
    assert ids == ["urn:demo:eclass:P1", "urn:demo:eclass:P3"] and out["total"] == 2
    assert out["classification"]["details"]["propertyIds"][1] == "urn:demo:eclass:P2"
    d = out["semantic_details"]
    assert d["urn:demo:eclass:P1"]["unitId"] == "urn:demo:eclass:mm"
    assert d["urn:demo:eclass:P3"]["allowedValues"][0]["id"] == "urn:demo:eclass:Red"
    page = lookup(svc, "org-c", _q(identifier="urn:demo:eclass:C1", limit=1, offset=1))
    assert [r["canonicalId"] for r in page["results"]] == ["urn:demo:eclass:P3"]


def test_iec_allowed_values_and_reverse(svc):
    p = "urn:demo:iec_cdd:"
    out = lookup(svc, "org-c", _q(provider="iec_cdd", identifier=p + "C1"))
    assert out["semantic_details"][p + "P3"]["allowedValues"][0]["value"] == "red"
    rev = lookup(svc, "org-c", _q(identifier="urn:demo:eclass:P1"))
    assert rev["classSuggestions"] == ["urn:demo:eclass:C1", "urn:demo:eclass:C2"]
    assert rev["results"] == [] and rev["total"] == 2


@pytest.mark.parametrize(
    "prov,ident",
    [
        ("eclass", "urn:demo:iec_cdd:C1"),  # IEC ID in eClass release
        ("iec_cdd", "urn:demo:eclass:C1"),  # eClass ID in IEC release
    ],
)
def test_rejected_cross_ids(svc, prov, ident):
    with pytest.raises(PrivateLookupError) as ei:
        lookup(svc, "org-c", _q(provider=prov, identifier=ident))
    assert ident not in str(ei.value)


def test_service_wrong_org_unavailable(svc):
    with pytest.raises(PrivateLookupError):
        lookup(svc, "org-a", _q(identifier="urn:demo:eclass:C1"))


def test_preview_prefers_id(svc):
    pid = "urn:demo:eclass:P1"
    out = lookup(svc, "org-c", _q(op="preview", identifier=pid))
    assert out["preview"]["semanticId"] == pid and out["embeddable"] is False


def test_search_empty(svc):
    out = lookup(svc, "org-c", _q(op="search", query="zzzqqq", identifier=None))
    assert out["results"] == [] and out["total"] == 0


def test_suggest_deprecated_property_rejected(svc):
    with pytest.raises(PrivateLookupError):
        lookup(svc, "org-c", _q(identifier="urn:demo:eclass:P2"))


def test_suggest_skips_deprecated_class(tmp_path, capsys):
    root = tmp_path / "d"
    root.mkdir(mode=0o700)
    p = "urn:demo:eclass:"
    base = _pub(
        root,
        tmp_path,
        "org-d",
        "eclass",
        [
            _e(p + "A", "class", {"propertyIds": [p + "P"], "deprecated": True}),
            _e(p + "B", "class", {"propertyIds": [p + "P"]}),
            _e(p + "P", "property"),
        ],
    )
    capsys.readouterr()
    cli(["list", *base])
    rid = json.loads(capsys.readouterr().out)["releases"][0]["release_id"]
    cli(["activate", *base, "--release-id", rid])
    out = lookup(ReleaseStore(root), "org-d", _q(identifier=p + "P"))
    assert out["classSuggestions"] == [p + "B"] and out["total"] == 1


def test_oidc_disabled_404(env, monkeypatch):
    c, s = env
    monkeypatch.setattr(s, "oidc_enabled", False, raising=False)
    body = {"op": "search", "provider": "eclass", "query": "Len"}
    assert _post(c, body).status_code == 404


def test_failed_lookup_logs_clean(env, caplog):
    c, _ = env
    caplog.set_level(logging.DEBUG)
    ident = "urn:demo:eclass:NOPE-SECRET"
    r = _post(c, {"op": "resolve", "provider": "eclass", "identifier": ident})
    assert r.status_code == 404
    assert ident not in caplog.text and "org-a" not in caplog.text


def test_lookup_auth_no_echo(env):
    c, _ = env
    body = {"op": "search", "provider": "eclass", "query": "Len"}
    r = _post(c, body, t="bad.SECRETX.tok")
    assert r.status_code == 401 and "no-store" in r.headers["cache-control"]
    assert r.json()["message"] == "Authentication required." and "SECRETX" not in r.text


STD, PRJ = "0112/2///61360_7#CAA000#001", "0112//2///61360_7#CBA031#001"


@pytest.fixture
def both(tmp_path, capsys):
    root = tmp_path / "b"
    root.mkdir(mode=0o700)
    ents = [
        _e(STD, "property", {"preferredName": "IEC standard CAA000"}),
        _e(PRJ, "property", {"preferredName": "P-402 fictional entry"}),
    ]
    ents.append(
        _e(
            "0112/2///61360_7#CBA031#001",
            "property",
            {"preferredName": "Fictional separate entry"},
        )
    )
    base = _pub(root, tmp_path, "org-b", "iec_cdd", ents)
    capsys.readouterr()
    cli(["list", *base])
    rid = json.loads(capsys.readouterr().out)["releases"][0]["release_id"]
    cli(["activate", *base, "--release-id", rid])
    capsys.readouterr()
    return ReleaseStore(root)


def _r(store, ident):
    q = PrivateLookup(op="resolve", provider="iec_cdd", identifier=ident)
    return lookup(store, "org-b", q)


def test_both_spellings_resolve_exactly_and_separately(both):
    a, b = _r(both, STD)["results"], _r(both, PRJ)["results"]
    assert [x["canonicalId"] for x in a] == [STD]
    assert [x["canonicalId"] for x in b] == [PRJ]
    assert "CAA000" in json.dumps(a[0]["preferredName"])
    assert "P-402 fictional entry" in json.dumps(b[0]["preferredName"])
    assert a[0]["preferredName"] != b[0]["preferredName"]
    assert (
        _r(both, "0112/2///61360_7#CBA031#001")["results"][0]["preferredName"]
        == "Fictional separate entry"
    )


@pytest.mark.parametrize(
    "bad",
    [
        "0112/2///61360_7#CAA000#002",
        "0112///2///61360_7#CAA000#001",
        "0112//2///61360_7#CBA031#002",
        "0112/2///61360_7#CBA031#002",
        "0112//2///61360_7#CAA000#001",
        "0112/2///61360_7#CAA000",
    ],
)
def test_no_inferred_equality_or_version(both, bad):
    with pytest.raises(PrivateLookupError):
        _r(both, bad)


def test_normalize_keeps_exact_version_both_forms():
    from app.services.semantic.normalize import normalize_identifier as n

    for cid in (STD, PRJ):
        iri = "https://cdd.iec.ch/cdd/iec61360/iec61360.nsf/" + cid
        assert n(iri) == (cid, iri)
        assert n(cid) == (cid, None)
    legacy = "https://x.example/0112/2///61360_4#AAA001"
    assert n(legacy) == ("0112/2///61360_4#AAA001", legacy)
    e = "https://x.example/0173-1#02-AAO677#004"
    assert n(e)[0] == "0173-1#02-AAO677#004"
