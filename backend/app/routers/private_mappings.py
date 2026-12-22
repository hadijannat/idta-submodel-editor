# SPDX-License-Identifier: MPL-2.0
"""Checks against private releases, and review of mappings between dictionaries."""

from __future__ import annotations

import time
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import get_settings
from app.routers.private_semantic import (
    _HIST,
    Principal,
    _fail,
    _live,
    _ok,
    _store,
    require_private,
)
from app.routers.semantic_body import _read_limited, _strict_json
from app.services.exchange.store import Conflict
from app.services.semantic import mappings, release_check
from app.services.semantic.release_meta import Expired

router = APIRouter(prefix="/private", include_in_schema=False)

_PROPOSE = "semantic:private:mapping:propose"
_REVIEW = "semantic:private:mapping:review"
_ENVIRONMENT_LIMIT = 8 * 1024 * 1024
_BODY_LIMIT = 32 * 1024

_Id = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_Person = Annotated[Principal, Depends(require_private)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Pins(_Strict):
    eclass: _Id | None = None
    iec_cdd: _Id | None = None


class _Validate(_Strict):
    environment: dict[str, Any]
    releases: _Pins = Field(default_factory=_Pins)


class _Decision(_Strict):
    decision: Literal["approved", "rejected", "revoked"]
    reason: str = Field(min_length=1, max_length=2000)


@lru_cache(maxsize=4)
def _open(root: Path) -> mappings.MappingStore:
    return mappings.MappingStore(root)


def _mapping_store() -> mappings.MappingStore | None:
    root = getattr(get_settings(), "semantic_mapping_root", None)
    if root is None:
        return None
    try:
        return _open(Path(root))
    except Exception:
        raise _fail(503, "Mapping store unavailable.") from None


def _reviewed() -> mappings.MappingStore:
    store = _mapping_store()
    if store is None:
        raise _fail(404, "Not found.")
    return store


async def _body(request: Request, limit: int) -> Any:
    kind = request.headers.get("content-type", "").split(";")[0].strip()
    if kind != "application/json":
        raise _fail(415, "Unsupported media type.")
    try:
        raw = await _read_limited(request, limit)
    except HTTPException as exc:
        raise _fail(exc.status_code, "Invalid request.") from None
    try:
        return _strict_json(raw)
    except (ValueError, RecursionError):
        raise _fail(422, "Invalid request.") from None


async def _run(p: Principal, work) -> JSONResponse:
    try:
        result = await run_in_threadpool(work)
    except HTTPException:
        raise
    except Conflict as exc:
        # These messages are fixed words and never contain what was sent.
        missing = str(exc) == "not found"
        raise _fail(404 if missing else 409, f"Refused: {exc}.") from None
    except Exception:
        raise _fail(503, "Unavailable.") from None
    _live(p)
    return _ok(result)


@router.post("/validate")
async def private_validate(request: Request, p: _Person) -> JSONResponse:
    releases = _store()
    try:
        body = _Validate.model_validate(await _body(request, _ENVIRONMENT_LIMIT))
    except (ValidationError, RecursionError):
        raise _fail(422, "Invalid request.") from None
    wanted = body.releases.model_dump(exclude_none=True)

    def older() -> bool:
        for provider, chosen in wanted.items():
            try:
                active = releases.active(p.org, provider)
            except Exception:
                return True
            if active is None or active[0].release_id != chosen:
                return True
        return False

    def work() -> dict[str, Any]:
        if _HIST not in p.permissions and older():
            raise _fail(403, "Forbidden.")
        store = _mapping_store()
        known = [] if store is None else mappings.listing(store, p.org)
        try:
            opened = release_check.pinned(releases, p.org, wanted)
            with opened as (found, unusable):
                try:
                    out = release_check.check(body.environment, found, known, unusable)
                except Expired:
                    raise _fail(409, "The release has expired.") from None
                except (ValueError, TypeError, KeyError, AttributeError):
                    raise _fail(422, "The model could not be checked.") from None
        except (OSError, ValueError):
            raise _fail(404, "Not found.") from None
        return {
            **out,
            "mappingReview": store is not None,
            "internalUseOnly": True,
            "embeddable": False,
        }

    return await _run(p, work)


@router.get("/mappings")
async def list_mappings(p: _Person) -> JSONResponse:
    store = _reviewed()

    def work() -> dict[str, Any]:
        found, head = mappings.state(store, p.org)
        return {
            "mappings": found,
            "head": head,
            "person": p.sub,
            "may": {
                "propose": _PROPOSE in p.permissions,
                "review": _REVIEW in p.permissions,
            },
        }

    return await _run(p, work)


@router.get("/mappings/{mapping}/history")
async def mapping_history(mapping: str, p: _Person) -> JSONResponse:
    store = _reviewed()
    return await _run(p, lambda: {"events": mappings.history(store, p.org, mapping)})


def _confirm(p: Principal, body: dict[str, Any]) -> None:
    with release_check.pinned(_store(), p.org) as (found, _):
        release_check.confirm(found, body)


@router.post("/mappings")
async def propose_mapping(request: Request, p: _Person) -> JSONResponse:
    store = _reviewed()
    if _PROPOSE not in p.permissions:
        raise _fail(403, "Forbidden.")
    given = await _body(request, _BODY_LIMIT)
    try:
        body = mappings.proposal(given)
    except Conflict:
        raise _fail(422, "Invalid request.") from None

    def work() -> dict[str, Any]:
        _confirm(p, body)
        _live(p)
        return mappings.propose(store, p.org, body, by=p.sub, at=int(time.time()))

    return await _run(p, work)


@router.post("/mappings/{mapping}/decision")
async def decide_mapping(mapping: str, request: Request, p: _Person) -> JSONResponse:
    store = _reviewed()
    if _REVIEW not in p.permissions:
        raise _fail(403, "Forbidden.")
    try:
        body = _Decision.model_validate(await _body(request, _BODY_LIMIT))
    except ValidationError:
        raise _fail(422, "Invalid request.") from None

    def work() -> dict[str, Any]:
        if body.decision == "approved":
            # Approve only what the present releases still contain. Refusing or
            # revoking needs no release, so it always stays possible.
            known = {m["mappingId"]: m for m in mappings.listing(store, p.org)}
            if mapping not in known:
                raise Conflict("not found")
            _confirm(p, known[mapping])
        _live(p)
        return mappings.decide(
            store,
            p.org,
            mapping,
            body.decision,
            body.reason,
            by=p.sub,
            at=int(time.time()),
        )

    return await _run(p, work)
