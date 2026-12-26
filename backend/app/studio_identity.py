# SPDX-License-Identifier: MPL-2.0
"""Keycloak access tokens for the isolated Studio web service."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import ssl
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import jwt
from fastapi import HTTPException, Request

from app.config import Settings

ROLES = frozenset({"issue", "author", "inspect", "monitor"})
WORKSPACE_ROLES = ROLES - {"monitor"}
_CLIENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_KEY_TTL = 300
_REFRESH_COOLDOWN = 5


def validate_configuration(settings: Settings) -> None:
    """Keep the editor public client and any monitoring identity separate."""
    monitor = settings.studio_monitor_client_id
    subject = settings.studio_monitor_subject
    if (monitor or subject) and (
        not _CLIENT.fullmatch(monitor)
        or monitor in (settings.oidc_client_id, settings.oidc_audience)
        or not _CLIENT.fullmatch(subject)
    ):
        raise ValueError(
            "Provide a distinct Studio monitor client and service subject."
        )
    if (
        settings.studio_reject_tokens_through
        and settings.studio_reject_tokens_through > int(time.time())
    ):
        raise ValueError(
            "The Studio token checkpoint is in the future. Check the clock."
        )
    issuer = settings.oidc_issuer_url
    try:
        url = urlsplit(issuer)
        port = url.port
    except ValueError:
        raise ValueError("Invalid Studio issuer.") from None
    if (
        settings.env != "production"
        or settings.debug
        or not settings.oidc_enabled
        or settings.allow_insecure_prod_auth
        or settings.oidc_client_secret
        or len(settings.secret_key.strip()) < 32
        or not _CLIENT.fullmatch(settings.oidc_client_id)
        or not _CLIENT.fullmatch(settings.oidc_audience)
        or settings.oidc_client_id == settings.oidc_audience
        or url.scheme != "https"
        or not url.hostname
        or port == 0
        or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in url.hostname.split(".")
        )
        or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", url.netloc)
        or not re.fullmatch(
            r"(?:/[a-zA-Z0-9_-]+)*/realms/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", url.path
        )
        or issuer != f"https://{url.netloc}{url.path}"
    ):
        raise ValueError(
            "Studio web requires production mode, a private signing secret, a Keycloak "
            "HTTPS realm, distinct public client and API audience, and enforced OIDC."
        )


def _refuse() -> HTTPException:
    return HTTPException(
        401, "Sign in to Supplier Studio.", headers={"WWW-Authenticate": "Bearer"}
    )


def _unavailable() -> HTTPException:
    return HTTPException(503, "The identity service is unavailable. Try again shortly.")


@dataclass(frozen=True)
class Principal:
    roles: frozenset[str]
    workspace: str
    expires: int


class Keycloak:
    """One bounded signing-key cache per service worker. Never trust a token-supplied URL."""

    def __init__(self, settings: Settings):
        validate_configuration(settings)
        self.settings = settings
        self._keys: dict[str, jwt.PyJWK] = {}
        self._refresh = asyncio.Lock()
        self._expires = 0.0
        self._next_refresh = 0.0

    async def _fetch(self) -> dict[str, jwt.PyJWK]:
        url = self.settings.oidc_issuer_url + "/protocol/openid-connect/certs"
        async with (
            asyncio.timeout(6),
            httpx.AsyncClient(
                verify=ssl.create_default_context(), trust_env=False, timeout=4.0
            ) as client,
            client.stream("GET", url) as response,
        ):
            response.raise_for_status()
            raw = bytearray()
            async for chunk in response.aiter_bytes():
                if len(raw) + len(chunk) > 128 * 1024:
                    raise ValueError("Too many signing keys.")
                raw.extend(chunk)

        document = json.loads(raw)
        if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
            raise TypeError("Invalid signing key set.")
        result = {}
        for key in document["keys"]:
            if not isinstance(key, dict):
                raise TypeError("Invalid signing key.")
            if (key.get("kty"), key.get("alg"), key.get("use")) != (
                "RSA",
                "RS256",
                "sig",
            ):
                continue
            kid = key.get("kid")
            if not isinstance(kid, str) or not kid or kid in result or len(kid) > 256:
                raise ValueError("Invalid signing key identifier.")
            result[kid] = jwt.PyJWK.from_dict(key, algorithm="RS256")
        if not result:
            raise ValueError("No matching signing keys.")
        return result

    async def keys(self, kid: str | None = None) -> dict[str, jwt.PyJWK]:
        async with self._refresh:
            now = time.monotonic()
            if now < self._expires and (kid is None or kid in self._keys):
                return self._keys
            if now < self._next_refresh:
                if now >= self._expires:
                    raise _unavailable()
                return self._keys
            self._next_refresh = now + _REFRESH_COOLDOWN
            try:
                fresh = await self._fetch()
            except (
                httpx.HTTPError,
                TimeoutError,
                ValueError,
                OSError,
                TypeError,
                jwt.PyJWTError,
            ) as exc:
                raise _unavailable() from exc
            self._keys = fresh
            self._expires = time.monotonic() + _KEY_TTL
            return self._keys

    async def authenticate(
        self, request: Request, *, metrics: bool = False
    ) -> Principal:
        headers = request.headers.getlist("authorization")
        if len(headers) != 1 or len(headers[0]) > 16384:
            raise _refuse()
        scheme, _, token = headers[0].partition(" ")
        if scheme.lower() != "bearer" or not token or " " in token:
            raise _refuse()
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if (
                header.get("alg") != "RS256"
                or not isinstance(kid, str)
                or not 1 <= len(kid) <= 256
            ):
                raise _refuse()
            key = (await self.keys(kid)).get(kid)
            if key is None:
                raise _refuse()
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.settings.oidc_audience,
                issuer=self.settings.oidc_issuer_url,
                options={"require": ["iss", "sub", "aud", "exp", "iat", "azp", "typ"]},
            )
        except (jwt.PyJWTError, TypeError, ValueError, OverflowError) as exc:
            raise _refuse() from exc

        subject = claims["sub"]
        machine = metrics and bool(self.settings.studio_monitor_client_id)
        client = (
            self.settings.studio_monitor_client_id
            if machine
            else self.settings.oidc_client_id
        )
        if (
            claims["typ"] != "Bearer"
            or claims["azp"] != client
            or (machine and subject != self.settings.studio_monitor_subject)
            or (not machine and subject == self.settings.studio_monitor_subject)
            or not isinstance(subject, str)
            or not subject.strip()
            or type(claims["iat"]) is not int
            or claims["iat"] <= self.settings.studio_reject_tokens_through
            or type(claims["exp"]) is not int
            or not 0 < claims["exp"] - claims["iat"] <= 900
        ):
            raise _refuse()

        # Keep browser keys stable over operations-secret rotation. The browser
        # storage partition is independent from the pseudonym used in the audit.
        owner = (self.settings.oidc_issuer_url + "\0" + subject).encode()
        request.state.actor = hmac.new(
            self.settings.secret_key.encode(), owner, "sha256"
        ).hexdigest()[:32]
        access = claims.get("resource_access")
        assigned = (
            access.get(self.settings.oidc_audience)
            if isinstance(access, dict)
            else None
        )
        roles = assigned.get("roles") if isinstance(assigned, dict) else None
        if not isinstance(roles, list) or not all(
            isinstance(role, str) for role in roles
        ):
            roles = []
        if machine and roles != ["monitor"]:
            # A broader assignment is an operator error. Refuse the scrape.
            roles = []
        return Principal(
            ROLES.intersection(roles), hashlib.sha256(owner).hexdigest(), claims["exp"]
        )
