# SPDX-License-Identifier: MPL-2.0
"""Private semantic routes, included under /api/semantic as /api/semantic/private/*."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Security
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import get_settings
from app.dependencies import (
    OIDCValidator,
    get_current_user,
    get_oidc_validator,
    security,
)
from app.routers.semantic_body import _read_limited, _strict_json
from app.schemas.semantic import SemanticEntry
from app.services.semantic.private_service import (
    PrivateLookup,
    PrivateLookupError,
    ReleaseUnavailable,
    lookup,
    preview,
)
from app.services.semantic.release_meta import Expired
from app.services.semantic.releases import (
    Changed,
    ReleaseStore,
    Unreadable,
    safe_org,
)
from app.services.semantic import online_service

router = APIRouter(prefix="/private", include_in_schema=False)

_READ = "semantic:private:read"
_HIST = "semantic:private:history"
_ONLINE = "semantic:private:online"
_SWITCH = "semantic:private:release"
_ONLINE_LIMIT = 2048
_PROVIDERS = ("eclass", "iec_cdd")
_BODY_LIMIT = 16 * 1024
_HEADERS = {
    "Cache-Control": "no-store, private",
    "Pragma": "no-cache",
    "Vary": "Authorization",
    "X-Robots-Tag": "noindex",
    "Content-Security-Policy": "frame-ancestors 'none'",
}


class Principal(BaseModel):
    org: str
    sub: str
    exp: int
    permissions: frozenset[str]


def _fail(code: int, msg: str) -> HTTPException:
    # Generic messages only; never echo input, claims, paths or parser details.
    h = dict(_HEADERS)
    if code == 401:
        h["WWW-Authenticate"] = "Bearer"
    return HTTPException(code, msg, headers=h)


def _ok(payload: dict[str, Any]) -> JSONResponse:
    return JSONResponse(payload, headers=dict(_HEADERS))


def _store() -> ReleaseStore:
    s = get_settings()
    root: Path | None = getattr(s, "semantic_release_root", None)
    if not (
        s.oidc_enabled
        and s.semantic_enabled
        and getattr(s, "semantic_releases_enabled", False)
        and isinstance(root, Path)
    ):
        raise _fail(404, "Not found.")
    if not root.is_absolute():
        raise _fail(503, "Release store unavailable.")
    return ReleaseStore(root)


async def require_private(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Security(security)
    ] = None,
    validator: Annotated[OIDCValidator | None, Depends(get_oidc_validator)] = None,
) -> Principal:
    _store()  # feature gates first; fail closed with 404
    return await _authenticate(request, credentials, validator)


async def _authenticate(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
    validator: OIDCValidator | None,
    needed: str = _READ,
) -> Principal:
    if request.query_params:
        raise _fail(400, "Invalid request.")
    if credentials is None:
        raise _fail(401, "Authentication required.")
    try:
        user = await get_current_user(credentials, validator)
    except Exception:
        raise _fail(401, "Authentication required.") from None
    if not isinstance(user, dict):
        raise _fail(404, "Not found.")  # auth disabled
    org, sub, exp, perms = (user.get(k) for k in ("org", "sub", "exp", "permissions"))
    if (
        not isinstance(org, str)
        or not isinstance(sub, str)
        or not sub.strip()
        or type(exp) is not int
        or exp <= int(time.time())
        or not isinstance(perms, list)
        or not all(isinstance(p, str) for p in perms)
        or needed not in perms
    ):
        raise _fail(403, "Forbidden.")
    try:
        org = safe_org(org)
    except Exception:
        raise _fail(403, "Forbidden.") from None
    return Principal(org=org, sub=sub, exp=exp, permissions=frozenset(perms))


def _public(meta: Any, provider: str, status: str) -> dict[str, Any]:
    return {
        "provider": provider,
        "releaseId": meta.release_id,
        "version": meta.version,
        "expiresAt": meta.expires_at.isoformat(),
        "sourceSha256": meta.source_sha256,
        "indexSha256": meta.index_sha256,
        "status": status,
    }


def _summary(store: ReleaseStore, org: str, history: bool) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for prov in _PROVIDERS:
        entry: dict[str, Any] = {
            "provider": prov,
            "health": "unavailable",
            "active": None,
        }
        act = None
        try:
            act = store.active(org, prov)
            why = "missing"
        except FileNotFoundError:
            why = "missing"
        except Expired:
            why = "expired"
        except Exception:
            why = "invalid"
        if act is None:
            entry["reason"] = why
        if act is not None:
            entry["health"] = "ready"
            entry["active"] = _public(act[0], prov, "active")
        if history:
            hist: list[dict[str, Any]] = []
            damaged: list[str] = []
            try:
                for meta in store.list(org, prov, damaged):
                    if meta.expires_at.timestamp() <= time.time():
                        continue
                    if act is None or meta.release_id != act[0].release_id:
                        hist.append(_public(meta, prov, "readonly"))
            except FileNotFoundError:
                pass  # nothing was ever imported
            except Exception:
                # One badly kept folder says nothing about the other dictionary.
                entry.setdefault("reason", "invalid")
            entry["history"] = hist + [
                {"provider": prov, "releaseId": name, "status": "damaged"}
                for name in damaged
            ]
            try:
                # To replace a release that has ended, a person has to name it.
                entry["selected"] = store.selected(org, prov)
            except Exception:
                entry["selected"] = None
            try:
                entry["changes"] = store.changes(org, prov)
            except FileNotFoundError:
                entry["changes"] = []
            except Exception:
                entry["changes"] = None  # there may be some, but nobody can read them
        items.append(entry)
    return {"providers": items}


@router.get("/login")
async def login() -> JSONResponse:
    """Whether private dictionaries are set up, and where to sign in. No secret."""
    try:
        _store()
    except HTTPException as e:
        if e.status_code != 404:
            raise  # set up, but unable to answer
        return _ok({"configured": False})
    s = get_settings()
    if not (s.oidc_issuer_url and s.oidc_client_id and s.oidc_audience):
        return _ok({"configured": False})  # nobody could sign in
    return _ok(
        {
            "configured": True,
            "issuer": s.oidc_issuer_url,
            "clientId": s.oidc_client_id,
            "audience": s.oidc_audience,
        }
    )


class _Switch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: Literal["eclass", "iec_cdd"]
    releaseId: str = Field(pattern=r"^[0-9a-f]{64}$")
    # What was active when the person decided. Null if nothing was.
    expected: str | None = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(min_length=1, max_length=2000, pattern=r"\S")


@router.post("/releases/active")
async def switch_release(
    request: Request, p: Annotated[Principal, Depends(require_private)]
) -> JSONResponse:
    """Make another imported release the active one. Rolling back is the same step."""
    store = _store()
    if _SWITCH not in p.permissions:
        raise _fail(403, "Forbidden.")
    if (
        request.headers.get("content-type", "").split(";")[0].strip()
        != "application/json"
    ):
        raise _fail(415, "Unsupported media type.")
    try:
        body = _Switch.model_validate(
            _strict_json(await _read_limited(request, _BODY_LIMIT)), strict=True
        )
    except HTTPException as e:
        raise _fail(e.status_code, "Invalid request.") from None
    except (ValueError, UnicodeDecodeError, RecursionError, ValidationError):
        raise _fail(422, "Invalid request.") from None

    def work() -> dict[str, Any]:
        _live(p)
        try:
            meta = store.activate(
                p.org,
                body.provider,
                body.releaseId,
                by=p.sub,
                reason=body.reason,
                expected=body.expected,
            )
        except Changed:
            raise _fail(409, "Another release was activated in the meantime.") from None
        except Expired:
            raise _fail(409, "The release has expired.") from None
        except Unreadable:
            raise _fail(
                409, "The record of releases is damaged. An operator has to repair it."
            ) from None
        except FileNotFoundError:
            raise _fail(404, "Not found.") from None
        except Exception:
            raise _fail(409, "The release cannot be used.") from None
        return _public(meta, body.provider, "active")

    return _ok(await run_in_threadpool(work))


@router.get("/releases")
async def private_releases(
    p: Annotated[Principal, Depends(require_private)],
) -> JSONResponse:
    store = _store()
    data = await run_in_threadpool(_summary, store, p.org, _HIST in p.permissions)
    data["maySwitch"] = _SWITCH in p.permissions
    _live(p)
    return _ok(data)


@router.post("/lookup")
async def private_lookup(
    request: Request, p: Annotated[Principal, Depends(require_private)]
) -> JSONResponse:
    store = _store()
    if (
        request.headers.get("content-type", "").split(";")[0].strip()
        != "application/json"
    ):
        raise _fail(415, "Unsupported media type.")
    try:
        raw = await _read_limited(request, _BODY_LIMIT)
    except HTTPException as e:
        raise _fail(e.status_code, "Invalid request.") from None
    try:
        if not isinstance(_strict_json(raw), dict):
            raise ValueError
        body = PrivateLookup.model_validate_json(raw, strict=True)
    except (ValueError, UnicodeDecodeError, RecursionError, ValidationError):
        raise _fail(422, "Invalid request.") from None
    try:
        result = await run_in_threadpool(
            lookup, store, p.org, body, history=_HIST in p.permissions
        )
    except ReleaseUnavailable:
        raise _fail(409, "The release cannot be used.") from None
    except PrivateLookupError:
        raise _fail(404, "Not found.") from None
    except Exception:
        raise _fail(409, "Lookup unavailable.") from None
    _live(p)
    return _ok(result)


class OnlineLookup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: Literal["eclass", "iec_cdd"]
    identifier: str = Field(min_length=1, max_length=256)
    release: str = Field(min_length=1, max_length=128)
    confirm: Literal[True]
    # The field that would cite it. Never sent to the web service.
    elementType: str | None = Field(None, max_length=64)
    valueType: str | None = Field(None, max_length=64)


def _online_root() -> Path:
    s = get_settings()
    root: Path | None = getattr(s, "semantic_online_root", None)
    if not (
        s.oidc_enabled
        and s.semantic_enabled
        and getattr(s, "semantic_online_enabled", False) is True
        and isinstance(root, Path)
    ):
        raise _fail(404, "Not found.")
    try:
        ok = root.is_absolute() and root.is_dir() and root.resolve() == root
    except Exception:
        ok = False
    if not ok:
        raise _fail(503, "Online lookup unavailable.")
    return root


def _live(p: Principal) -> None:
    if p.exp <= int(time.time()):
        raise _fail(401, "Authentication required.")


def _resolve_live(p: Principal, root: Path, body: OnlineLookup) -> Any:
    _live(p)
    result = online_service.resolve(
        root, p.org, body.provider, body.identifier, body.release
    )
    _live(p)
    found = SemanticEntry(
        provider=body.provider,
        kind="property",
        canonicalId=body.identifier,
        datatypeHint=result["entry"].get("datatypeHint"),
    )
    return {**result, "preview": preview(found, body.elementType, body.valueType)}


async def require_online(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Security(security)
    ] = None,
    validator: Annotated[OIDCValidator | None, Depends(get_oidc_validator)] = None,
) -> Principal:
    request.state.online_root = _online_root()  # single disabled gate, 404
    p = await _authenticate(request, credentials, validator)
    if _ONLINE not in p.permissions:
        raise _fail(403, "Forbidden.")
    _live(p)
    return p


def _online_status(root: Path, org: str) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for prov in _PROVIDERS:
        try:
            st = online_service.status(root, org, prov)
            items.append(
                {
                    "provider": prov,
                    "health": "ready",
                    "release": st["release"],
                    "remainingDaily": st["remainingDaily"],
                    "remainingMinute": st["remainingMinute"],
                    "cachedCount": st["cachedCount"],
                }
            )
        except Exception:
            items.append({"provider": prov, "health": "unavailable"})
    return {"providers": items}


@router.get("/online/status")
async def private_online_status(
    request: Request,
    p: Annotated[Principal, Depends(require_online)],
) -> JSONResponse:
    data = await run_in_threadpool(_online_status, request.state.online_root, p.org)
    _live(p)
    return _ok(data)


@router.post("/online")
async def private_online(
    request: Request, p: Annotated[Principal, Depends(require_online)]
) -> JSONResponse:
    root = request.state.online_root
    if (
        request.headers.get("content-type", "").split(";")[0].strip()
        != "application/json"
    ):
        raise _fail(415, "Unsupported media type.")
    try:
        raw = await _read_limited(request, _ONLINE_LIMIT)
    except HTTPException as e:
        raise _fail(e.status_code, "Invalid request.") from None
    try:
        data = _strict_json(raw.decode("utf-8", "strict"))
        if not isinstance(data, dict) or data.get("confirm") is not True:
            raise ValueError
        body = OnlineLookup.model_validate(data, strict=True)
    except (ValueError, UnicodeDecodeError, RecursionError, ValidationError):
        raise _fail(422, "Invalid request.") from None
    _live(p)
    try:
        result = await run_in_threadpool(_resolve_live, p, root, body)
    except HTTPException:
        raise
    except online_service.OnlineError as e:
        if str(e) == "budget":
            raise _fail(429, "Rate limit exceeded.") from None
        raise _fail(503, "Online lookup unavailable.") from None
    except Exception:
        raise _fail(503, "Online lookup unavailable.") from None
    _live(p)
    return _ok(result)
