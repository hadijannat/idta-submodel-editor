# SPDX-License-Identifier: MPL-2.0
"""Authentication, route coverage, issuer availability and private operations."""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import get_args, get_type_hints
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from app import studio_identity, studio_web
from app.config import Settings
from app.routers import studio
from app.studio_identity import Keycloak, validate_configuration
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm

ISSUER = "https://idp.example.org/realms/site"
CLIENT = "studio-web"
AUDIENCE = "studio-api"


@pytest.fixture(scope="module")
def signing():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _key(private, kid="primary"):
    public = json.loads(RSAAlgorithm.to_jwk(private.public_key()))
    return dict(public, kid=kid, use="sig", alg="RS256")


def _settings():
    return Settings(
        _env_file=None,
        env="production",
        secret_key="unit-test-credential-only" * 2,
        debug=False,
        oidc_enabled=True,
        allow_insecure_prod_auth=False,
        oidc_issuer_url=ISSUER,
        oidc_audience=AUDIENCE,
        oidc_client_id=CLIENT,
        oidc_client_secret="",
    )


@pytest.fixture
def client(tmp_path, monkeypatch, signing, request):
    if getattr(request, "param", None) == "collector":
        monkeypatch.setenv("STUDIO_MONITOR_CLIENT_ID", "studio-prometheus")
        monkeypatch.setenv("STUDIO_MONITOR_SUBJECT", "collector-account")
    if getattr(request, "param", None) == "recovery":
        monkeypatch.setenv("STUDIO_REJECT_TOKENS_THROUGH", str(int(time.time()) - 45))
    (tmp_path / ".studio-web").write_text("1")
    (tmp_path / "assets").mkdir()
    (tmp_path / "studio-assets").mkdir()
    (tmp_path / "index.html").write_text("Studio web")
    (tmp_path / "studio-assets/signed-in.html").write_text("Signed in")
    monkeypatch.setenv("STUDIO_STATIC_DIR", str(tmp_path))
    monkeypatch.setattr(studio_web, "get_settings", _settings)

    async def fetch(self):
        return {"primary": jwt.PyJWK.from_dict(_key(signing))}

    monkeypatch.setattr(Keycloak, "_fetch", fetch)
    with TestClient(studio_web.create_application()) as service:
        yield service


def auth(signing, roles=("author",), *, omit=(), kid="primary", **changes):
    now = int(time.time())
    claims = {
        "sub": "private-user",
        "iss": ISSUER,
        "azp": CLIENT,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + 300,
        "typ": "Bearer",
        "resource_access": {AUDIENCE: {"roles": list(roles)}},
        **changes,
    }
    for key in omit:
        claims.pop(key)
    token = jwt.encode(claims, signing, algorithm="RS256", headers={"kid": kid})
    return {"Authorization": "Bearer " + token}


@pytest.mark.parametrize(
    "changes",
    [
        {"env": "development"},
        {"debug": True},
        {"oidc_enabled": False},
        {"allow_insecure_prod_auth": True},
        {"oidc_client_secret": "private"},
        {"oidc_client_id": ""},
        {"oidc_audience": ""},
        {"oidc_audience": CLIENT},
        {"oidc_issuer_url": "http://localhost/realms/unsafe"},
        {"oidc_issuer_url": "https://idp.example.org:70000/realms/test"},
        {"oidc_issuer_url": "https://idp..example.org/realms/test"},
        {"oidc_issuer_url": "https://idp.example.org/ü/realms/test"},
        {"oidc_issuer_url": "https://password@example.org/realms/a"},
        {"oidc_issuer_url": ISSUER + "?query=x"},
        {"oidc_issuer_url": ISSUER + "#fragment"},
        {"oidc_issuer_url": ISSUER + "/../other"},
        {"oidc_issuer_url": ISSUER + "\n"},
        {"studio_monitor_client_id": "collector"},
        {"studio_monitor_subject": "service"},
        {"studio_monitor_client_id": CLIENT, "studio_monitor_subject": "service"},
        {"studio_monitor_client_id": AUDIENCE, "studio_monitor_subject": "service"},
        {"studio_monitor_client_id": "bad id", "studio_monitor_subject": "service"},
        {"studio_monitor_client_id": "collector", "studio_monitor_subject": " "},
    ],
)
def test_web_never_accepts_development_defaults(changes):
    with pytest.raises(ValueError):
        validate_configuration(_settings().model_copy(update=changes))


@pytest.mark.parametrize("client", ["recovery"], indirect=True)
def test_recovery_checkpoint_is_inclusive_for_every_role(client, signing):
    cutoff = _settings().studio_reject_tokens_through
    assert cutoff > 0
    for role, path in (
        ("author", "/api/session"),
        ("issue", "/api/session"),
        ("inspect", "/api/session"),
        ("monitor", "/ops/metrics"),
    ):
        for delta in (-1, 0, 1):
            response = client.get(
                path, headers=auth(signing, [role], iat=cutoff + delta)
            )
            assert response.status_code == (401 if delta <= 0 else 200)
            if delta <= 0:
                assert response.headers["www-authenticate"] == "Bearer"
                assert "private-user" not in response.text


@pytest.mark.parametrize(
    "value", ["-1", "", "1.0", "1700000000000", " 1700000000", "true"]
)
def test_malformed_recovery_checkpoint_fails_closed(monkeypatch, value):
    monkeypatch.setenv("STUDIO_REJECT_TOKENS_THROUGH", value)
    with pytest.raises(ValueError):
        _settings()


def test_future_recovery_checkpoint_stops_startup(monkeypatch):
    monkeypatch.setenv("STUDIO_REJECT_TOKENS_THROUGH", str(int(time.time()) + 600))
    with pytest.raises(ValueError, match="future"):
        validate_configuration(_settings())


def test_live_access_policy_covers_every_route_purpose_and_review_mode():
    source = Path(__file__).resolve().parents[2] / "deploy/studio/access.json"
    modes = {
        "/api/studio/open": ("purpose", studio.open_file),
        "/api/studio/review": ("kind", studio.check),
    }
    policy = {
        **studio_web.POLICY,
        ("GET", "/api/session"): studio_identity.WORKSPACE_ROLES,
        ("GET", "/ops/metrics"): {"monitor"},
    }
    expected = {}
    for (method, path), roles in policy.items():
        if path in modes:
            parameter, function = modes[path]
            for value in get_args(get_type_hints(function)[parameter]):
                expected[method, path, value] = (
                    studio_identity.WORKSPACE_ROLES
                    if parameter == "purpose" and value == "request"
                    else roles
                )
        else:
            expected[method, path, None] = roles
    actual = {}
    for row in json.loads(source.read_bytes())["operations"]:
        parts = urlsplit(row["path"])
        path = re.sub(
            r"/(guides|requirements/fields)/[^/]+$", r"/\1/{code}", parts.path
        )
        mode = None
        if path in modes:
            (mode,) = parse_qs(parts.query, strict_parsing=True)[modes[path][0]]
        key = (row["method"], path, mode)
        assert key not in actual
        actual[key] = set(row["roles"])
    assert actual == expected


def test_every_studio_operation_has_an_explicit_policy(client, signing):
    operations = {
        (method, route.path)
        for route in studio.router.routes
        for method in route.methods
    }
    assert set(studio_web.POLICY) == operations
    for (method, template), roles in studio_web.POLICY.items():
        path = template.replace("{code}", "02006")
        anonymous = client.request(method, path)
        assert anonymous.status_code == 401, path
        assert anonymous.headers["www-authenticate"] == "Bearer"
        for role in ("author", "issue", "inspect", "monitor"):
            result = client.request(method, path, headers=auth(signing, [role]))
            if role in roles:
                assert result.status_code not in (401, 403), (
                    role,
                    path,
                    result.text[:100],
                )
            else:
                assert result.status_code == 403, (role, path)


def test_opening_a_request_is_separate_from_opening_a_product(client, signing):
    headers = auth(signing, ["inspect"])
    original = (
        Path(__file__).parent / "fixtures/phase-a/02006.request.json"
    ).read_bytes()
    response = client.post(
        "/api/studio/open?purpose=request&buyerSchema=2",
        headers=headers,
        files={"file": ("request.json", original)},
    )
    assert response.status_code == 200 and response.json() == json.loads(original)
    for suffix in (
        "",
        "purpose=draft",
        "purpose=request&purpose=delivery",
        "purpose=delivery&purpose=request",
    ):
        assert (
            client.post("/api/studio/open?" + suffix, headers=headers).status_code
            == 403
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"iss": "https://other.example.org/realms/site"},
        {"aud": "other"},
        {"azp": "other"},
        {"sub": ""},
        {"typ": "ID"},
        {"exp": 1},
        {"kid": "retired"},
        {"omit": ("sub",)},
        {"omit": ("exp",)},
        {"omit": ("iat",)},
    ],
)
def test_session_denies_invalid_or_incomplete_access_tokens(client, signing, changes):
    assert (
        client.get("/api/session", headers=auth(signing, **changes)).status_code == 401
    )


def test_future_issue_time_is_rejected(client, signing):
    # Collection may precede execution by more than ten minutes. Keep the
    # lifetime valid so only the future issue time makes this case fail.
    issued = int(time.time()) + 600
    headers = auth(signing, iat=issued, exp=issued + 300)
    response = client.get("/api/session", headers=headers)
    assert response.status_code == 401


@pytest.mark.parametrize("seconds,expected", [(900, 200), (901, 401), (3600, 401)])
def test_access_token_lifetime(client, signing, seconds, expected):
    issued = int(time.time())
    headers = auth(signing, iat=issued, exp=issued + seconds)
    response = client.get("/api/session", headers=headers)
    assert response.status_code == expected


@pytest.mark.parametrize(
    "access",
    [
        {},
        {CLIENT: {"roles": ["author"]}},
        {AUDIENCE: {"roles": ["not-author"]}},
        {AUDIENCE: {"roles": "author"}},
        {AUDIENCE: {"roles": ["author", {}]}},
        {AUDIENCE: {"roles": ["monitor"]}},
    ],
)
def test_only_exact_workspace_roles_for_this_audience_grant_a_session(
    client, signing, access
):
    headers = auth(signing, resource_access=access, realm_access={"roles": ["author"]})
    assert client.get("/api/session", headers=headers).status_code == 403


@pytest.mark.parametrize("client", ["collector"], indirect=True)
def test_collector_has_one_subject_role_and_endpoint(client, signing):
    machine = {"azp": "studio-prometheus", "sub": "collector-account"}
    headers = auth(signing, ["monitor"], **machine)
    scrape = "/ops/metrics"
    assert client.get(scrape, headers=headers).status_code == 200
    for wrong in (
        {},
        {"azp": "studio-prometheus"},
        {"sub": "collector-account"},
        {**machine, "sub": "different"},
        {**machine, "azp": "different"},
        {**machine, "aud": "different"},
        {**machine, "exp": int(time.time()) - 1},
    ):
        token = auth(signing, ["monitor"], **wrong)
        assert client.get(scrape, headers=token).status_code == 401
    for roles in [[], ["author"], ["monitor", "author"], ["monitor", "extra"]]:
        token = auth(signing, roles, **machine)
        assert client.get(scrape, headers=token).status_code == 403
    for entry in [machine, {"sub": "collector-account"}]:
        token = auth(signing, ["author", "monitor"], **entry)
        assert client.get("/api/session", headers=token).status_code == 401
        for method, route in studio_web.POLICY:
            response = client.request(
                method, route.replace("{code}", "02006"), headers=token
            )
            assert response.status_code == 401, (method, route)
    assert client.get("/api/session", headers=auth(signing)).status_code == 200
    config = client.get("/api/session/config")
    assert not any(value in config.text for value in machine.values())


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (200, "success"),
        (201, "success"),
        (401, "identity"),
        (403, "denied"),
        (415, "other"),
        (429, "capacity"),
        (499, "other"),
        (500, "failure"),
        (503, "failure"),
    ],
)
def test_operation_buckets(status, expected):
    assert studio_web.operation_outcome(status) == expected


def test_operation_counters_are_distinct_from_scrapes_and_unrouted_traffic(
    client, signing
):
    monitor = auth(signing, ["monitor"])

    def samples():
        from prometheus_client.parser import text_string_to_metric_families

        metrics = client.get("/ops/metrics", headers=monitor).text
        return {
            sample.labels["outcome"]: sample.value
            for family in text_string_to_metric_families(metrics)
            for sample in family.samples
            if sample.name == "studio_operations_total"
        }

    start = samples()
    assert len(start) == 6 and not any(start.values())
    client.get("/api/session")
    client.get("/api/studio/does-not-exist")
    client.get("/health/live")
    assert samples() == start
    route = "/api/studio/templates"
    assert client.get(route).status_code == 401
    assert client.get(route, headers=auth(signing)).status_code == 200
    assert client.get(route, headers=monitor).status_code == 403
    assert samples() == dict(start, success=1, identity=1, denied=1)


def test_private_metrics_and_subject_scoped_workspaces(client, signing, caplog):
    with caplog.at_level(logging.INFO, logger="uvicorn.error.studio.audit"):
        one = client.get("/api/session", headers=auth(signing, ["inspect", "issue"]))
        two = client.get(
            "/api/session", headers=auth(signing, sub="second-private-user")
        )
        assert one.status_code == two.status_code == 200
        assert one.json()["roles"] == ["inspect", "issue"]
        assert one.json()["workspace"] != two.json()["workspace"]
        assert (
            one.json()["workspace"]
            == client.get("/api/session", headers=auth(signing)).json()["workspace"]
        )
        assert client.get("/ops/metrics").status_code == 401
        assert client.get("/ops/metrics", headers=auth(signing)).status_code == 403
        client.get(
            "/api/studio/guides/confidential-part?source=other-private",
            headers=auth(signing),
        )
        observed = client.get("/ops/metrics", headers=auth(signing, ["monitor"]))
    assert (
        observed.status_code == 200 and "studio_http_request_seconds" in observed.text
    )
    events = [
        json.loads(r.message)
        for r in caplog.records
        if r.name == "uvicorn.error.studio.audit"
    ]
    assert any(
        e["actor"] and e["request"] == one.headers["x-request-id"] for e in events
    )
    for private in [
        "private-user",
        "confidential-part",
        "other-private",
        "Bearer ",
        '"sub"',
    ]:
        assert private not in observed.text and private not in json.dumps(events)


def test_only_public_bootstrap_metadata_and_liveness_are_visible(client):
    assert client.get("/api/session/config").json() == {
        "issuer": ISSUER,
        "clientId": CLIENT,
        "audience": AUDIENCE,
    }
    for path in [
        "/",
        "/studio",
        "/health/live",
        "/health/ready",
        "/studio-assets/signed-in.html",
    ]:
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert response.headers["referrer-policy"] == "no-referrer"
    for path in [
        "/docs",
        "/openapi.json",
        "/metrics",
        "/api/settings",
        "/api/exchange",
        "/api/templates",
    ]:
        assert client.get(path).status_code == 404


@pytest.mark.asyncio
async def test_key_rotation_cooldown_and_no_stale_success(monkeypatch, signing):
    clock = [1000.0]
    calls = []

    async def fetch():
        calls.append(clock[0])
        if len(calls) > 2:
            raise TimeoutError
        kid = str(len(calls))
        return {kid: jwt.PyJWK.from_dict(_key(signing, kid))}

    class Clock:
        @staticmethod
        def monotonic():
            return clock[0]

    monkeypatch.setattr(studio_identity, "time", Clock)
    identity = Keycloak(_settings())
    monkeypatch.setattr(identity, "_fetch", fetch)
    assert "1" in await identity.keys("1")
    assert "2" not in await identity.keys("2") and len(calls) == 1
    clock[0] += 6
    assert "2" in await identity.keys("2") and len(calls) == 2
    assert "1" not in await identity.keys("1")
    clock[0] += 301
    for _ in range(2):
        with pytest.raises(HTTPException) as failure:
            await identity.keys("2")
        assert failure.value.status_code == 503
    assert len(calls) == 3


def test_wrong_entry_point_cannot_serve_a_classic_build(client, tmp_path):
    (tmp_path / ".studio-web").unlink()
    with pytest.raises(RuntimeError, match="frontend build"):
        studio_web.create_application()


def test_unexpected_error_is_correlated_and_confidential(client, caplog, monkeypatch):
    async def unavailable(*args):
        raise RuntimeError("private order 123")

    monkeypatch.setattr(Keycloak, "authenticate", unavailable)
    with caplog.at_level(logging.INFO, logger="uvicorn.error.studio.audit"):
        result = client.get("/api/session?identity=private")
    assert result.status_code == 500
    assert result.headers["cache-control"] == "no-store"
    request_id = result.headers["x-request-id"]
    assert request_id == result.json()["request"]
    audit = [
        r.message for r in caplog.records if r.name == "uvicorn.error.studio.audit"
    ]
    assert len(audit) == 2
    for message in (*audit, result.text):
        assert (
            request_id in message
            and "private" not in message
            and "order 123" not in message
        )


def test_downloaded_keys_are_restricted_to_the_configured_issuer(monkeypatch, signing):
    import httpx

    class Transport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            assert request.url == ISSUER + "/protocol/openid-connect/certs"
            return httpx.Response(
                200,
                json={
                    "keys": [{**_key(signing, "other"), "use": "enc"}, _key(signing)]
                },
            )

    existing = httpx.AsyncClient

    def create(**options):
        assert options["trust_env"] is False
        assert options["verify"].check_hostname
        return existing(transport=Transport(), **options)

    monkeypatch.setattr(studio_identity.httpx, "AsyncClient", create)
    import asyncio

    assert set(asyncio.run(Keycloak(_settings()).keys())) == {"primary"}


def test_admission_accounts_for_concurrent_bodies_and_releases_on_failure():
    from contextlib import ExitStack

    from starlette.requests import Request

    def request(size, *, batch=False, method="POST"):
        return Request(
            {
                "type": "http",
                "method": method,
                "path": "/api/studio/review",
                "query_string": b"kind=batch" if batch else b"",
                "headers": []
                if size is None
                else [(b"content-length", str(size).encode())],
            }
        )

    gate = studio_web.Admission()
    with ExitStack() as stack:
        for _ in range(25):
            stack.enter_context(gate.reserve(request(200000)))
        assert gate.available == 7
        with pytest.raises(HTTPException) as busy:
            stack.enter_context(gate.reserve(request(None)))
        assert busy.value.status_code == 429
        assert busy.value.headers["Retry-After"] == "5"
    assert gate.available == 32
    with (
        pytest.raises(InterruptedError),
        gate.reserve(request(5000000)),
        gate.reserve(request(1000, batch=True)),
    ):
        with gate.reserve(request(None, method="GET")):
            assert gate.available == 0
        with pytest.raises(HTTPException), gate.reserve(request(1024)):
            pytest.fail("A busy server must refuse a new upload.")
        raise InterruptedError
    assert gate.available == 32
