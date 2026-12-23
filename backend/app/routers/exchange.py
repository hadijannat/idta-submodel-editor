# SPDX-License-Identifier: MPL-2.0
"""Propose, approve and follow the exchange of a product with a buyer.

The browser never reaches a connector. These routes write decisions to the exchange
store and read its history; the operator's worker does the rest.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import timezone
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Security
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials
from prometheus_client import REGISTRY
from prometheus_client.core import GaugeMetricFamily
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import get_settings
from app.dependencies import OIDCValidator, get_oidc_validator, security
from app.routers.private_semantic import (
    _HEADERS,
    Principal,
    _authenticate,
    _fail,
    _live,
    _ok,
)
from app.routers.semantic_body import _read_limited, _strict_json
from app.routers.studio import MAX_REQUEST, MAX_TOTAL, _uploads, inspect_for_exchange
from app.schemas.dataspace import AccessType, PolicyConfig
from app.services.exchange import backup, inspection, operations, progress, proposals
from app.services.exchange.material import Blobs
from app.services.exchange.store import Conflict

router = APIRouter(prefix="/api/exchange", include_in_schema=False)

_READ = "exchange:read"
_PROPOSE = "exchange:propose"
_APPROVE = "exchange:approve"
_BODY_LIMIT = 16 * 1024
# The browser labels every exchange with this. No operational profile is qualified yet.
_ENVIRONMENT = "lab"
_FILE = {
    **_HEADERS,
    "Content-Type": "application/octet-stream",
    "Content-Disposition": "attachment",
    "X-Content-Type-Options": "nosniff",
}
_DIGEST = r"^[0-9a-f]{64}$"
# One answer holds this many revisions, and as many finished decisions besides theirs.
_PAGE = 50


def _path_id(request: Request) -> str:
    """The identifier in the address. A wrong one is not repeated in the answer."""
    given = request.path_params
    value = given.get("proposal") or given.get("revision") or ""
    if not re.fullmatch(_DIGEST, value):
        raise _fail(422, "Invalid request.")
    return value


_Id = Annotated[str, Depends(_path_id)]


def _skipped(request: Request) -> int:
    # In the path: a request with a query is refused, since it could carry a token.
    value = request.path_params.get("skip", "0")
    if not re.fullmatch(r"[0-9]{1,6}", value):
        raise _fail(422, "Invalid request.")
    return int(value)


class _Site:
    """The stores of one exchange. Its files are always in one private folder."""

    def __init__(self, root: Path, database: Path | None = None) -> None:
        self.blobs = Blobs(root)
        self.store, self.proposals = backup.stores(root, database)


@lru_cache(maxsize=2)
def _open(root: Path, database: Path | None = None) -> _Site:
    return _Site(root, database)


def _terms(until: str | None = None) -> dict[str, str]:
    s = get_settings()
    who = {"provider": s.exchange_provider, "recipient": s.exchange_recipient}
    if until is None:
        return who | {"policy": inspection.POLICY}
    return who | {"policy": inspection.UNTIL, "until": until}


# Whole seconds with a time zone.
_EXACT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.0+)?(Z|[+-]\d\d:\d\d)", re.ASCII)


def _wanted(raw: bytes) -> dict[str, str]:
    """The terms for a policy in the form of the Policy Builder.

    It can express more than the connectors enforce here. That is refused by name, never
    left out silently.
    """
    try:
        given = _strict_json(raw)
        wanted = PolicyConfig.model_validate(given)
    except (HTTPException, ValueError, RecursionError):
        raise _fail(422, "Invalid request.") from None
    partners = ([], [get_settings().exchange_recipient])
    beyond = {
        "access_type": wanted.access_type is not AccessType.RESTRICTED,
        "allowed_partners": wanted.allowed_partners not in partners,
        "target_paths": wanted.target_paths,
        "constraints": wanted.constraints,
        "valid_from": wanted.valid_from,
        "other fields": set(given) - set(PolicyConfig.model_fields),
    }
    if names := ", ".join(k for k, v in beyond.items() if v):
        raise _fail(422, f"The connectors do not enforce: {names}.")
    end = wanted.valid_until
    if end is None:
        return _terms()
    # The model also reads numbers and cuts off fractions.
    if not _EXACT.fullmatch(str(given["valid_until"])):
        raise _fail(422, "Invalid request.")
    try:
        return _terms(f"{end.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}")
    except OverflowError:
        raise _fail(422, "Invalid request.") from None


def _configured() -> bool:
    s = get_settings()
    return bool(
        s.exchange_enabled
        and s.oidc_enabled
        and s.exchange_root is not None
        and Path(s.exchange_root).is_absolute()
        and s.exchange_provider
        and s.exchange_recipient
        and s.oidc_issuer_url
        and s.oidc_client_id
        and s.oidc_audience
    )


def _ready() -> None:
    if not _configured():
        raise _fail(404, "Not found.")


def _site() -> _Site:
    s = get_settings()
    try:
        assert s.exchange_root is not None
        return _open(Path(s.exchange_root), s.exchange_database)
    except Exception:
        raise _fail(503, "Exchange store unavailable.") from None


# Prometheus gives up after 10 s, and would then lose the other values as well.
_PATIENCE = 3
_LOOKING = threading.Lock()  # one at a time, however long the database is silent


class _Load:
    """What `/metrics` says about the exchange. Read anew for each scrape."""

    def describe(self) -> list[Any]:
        return []  # do not read anything while the application starts

    def collect(self) -> Any:
        if not _configured():
            return
        states: dict[str, int] = {}
        waiting, up = 0, 1
        found: list[Any] = []

        def look() -> None:
            try:
                found.append(operations.load(_site().store, int(time.time())))
            except Exception:
                pass  # shown as a store that is not up
            finally:
                _LOOKING.release()

        until = time.monotonic() + _PATIENCE
        if _LOOKING.acquire(timeout=_PATIENCE):
            # A daemon: the end of the process does not wait for a silent database.
            seen = threading.Thread(target=look, name="exchange-metrics", daemon=True)
            seen.start()
            seen.join(max(0, until - time.monotonic()))
        if found:
            states, waiting = found[0]
        else:
            up = 0
        yield GaugeMetricFamily(
            "exchange_store_up", "Whether the exchange store answers", value=up
        )
        if up:
            steps = GaugeMetricFamily(
                "exchange_steps", "Steps of all exchanges by state", labels=["state"]
            )
            for state, number in sorted(states.items()):
                steps.add_metric([state], number)
            yield steps
            yield GaugeMetricFamily(
                "exchange_oldest_due_step_seconds",
                "How long the oldest step that nobody works on has been due",
                value=waiting,
            )


REGISTRY.register(_Load())


async def require_exchange(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Security(security)
    ] = None,
    validator: Annotated[OIDCValidator | None, Depends(get_oidc_validator)] = None,
) -> Principal:
    _ready()  # feature gates first; fail closed with 404
    return await _authenticate(request, credentials, validator, _READ)


_Person = Annotated[Principal, Depends(require_exchange)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Terms(_Strict):
    provider: str = Field(max_length=256)
    recipient: str = Field(max_length=256)
    policy: str = Field(max_length=256)
    until: str | None = Field(default=None, max_length=20)


class _Decision(_Strict):
    decision: Literal["approved", "rejected"]
    reason: str = Field(min_length=1, max_length=2000)
    # What the approver saw. A change since then makes the approval invalid.
    terms: _Terms


class _Reason(_Strict):
    reason: str = Field(min_length=1, max_length=2000)


class _Again(_Reason):
    operation: str = Field(pattern=_DIGEST)


def _may(p: Principal, permission: str) -> None:
    if permission not in p.permissions:
        raise _fail(403, "Forbidden.")


async def _read(request: Request, model: type[BaseModel]) -> Any:
    kind = request.headers.get("content-type", "").split(";")[0].strip()
    if kind != "application/json":
        raise _fail(415, "Unsupported media type.")
    try:
        raw = await _read_limited(request, _BODY_LIMIT)
        return model.model_validate(_strict_json(raw))
    except HTTPException as exc:
        raise _fail(exc.status_code, "Invalid request.") from None
    except (ValueError, ValidationError, RecursionError):
        raise _fail(422, "Invalid request.") from None


async def _run(
    p: Principal, work: Callable[[], Any], answer: Callable[[Any], Response] = _ok
) -> Response:
    try:
        result = await run_in_threadpool(work)
    except HTTPException:
        raise
    except Conflict as exc:
        # These messages are fixed words and never contain what was sent.
        missing = str(exc) in ("not found", "unknown operation", "unknown revision")
        raise _fail(404 if missing else 409, f"Refused: {exc}.") from None
    except Exception:
        raise _fail(503, "Exchange store unavailable.") from None
    _live(p)
    return answer(result)


def _asked(item: dict[str, Any]) -> dict[str, Any]:
    """A proposal as the browser sees it."""
    pins = item["pins"]
    keys = ("id", "state", "by", "at", "revision", "shell", "replaces", "terms")
    return {
        **{k: item[k] for k in keys},
        "product": {k: pins[k] for k in ("size", "format", "target")}
        | {"sha256": pins["productSha256"], "exceptions": pins["exceptions"]},
        "order": {"sha256": pins["orderSha256"]},
        "events": [
            {k: e[k] for k in ("event", "by", "at")}
            | {k: v for k, v in e["details"].items() if k in ("reason", "operation")}
            for e in item["events"]
        ],
    }


@router.get("/login")
async def login() -> Response:
    """Whether an exchange is set up, and where to sign in. Holds no secret."""
    if not _configured():
        return _ok({"configured": False})
    s = get_settings()
    return _ok(
        {
            "configured": True,
            "issuer": s.oidc_issuer_url,
            "clientId": s.oidc_client_id,
            "audience": s.oidc_audience,
        }
    )


@router.get("/overview")
@router.get("/overview/{skip}")
async def overview(p: _Person, skip: Annotated[int, Depends(_skipped)]) -> Response:
    """Everything a person can decide or follow. `skip` leads to older revisions."""

    def work() -> dict[str, Any]:
        site = _site()
        with site.store.tx(False) as c:
            connected = operations.current_epoch(c, p.org) is not None
        asked = proposals.listing(site.proposals, p.org)[::-1]
        known = progress.revisions(site.store, p.org)
        page = known[skip : skip + _PAGE]
        shown, others = [], 0
        for a in asked:
            if a["state"] == "carried out":
                keep = a["revision"] in page
            else:
                keep = a["state"] in ("proposed", "approved") or others < _PAGE
                others += a["state"] in ("rejected", "refused")
            if keep:
                shown.append(_asked(a))
        return {
            "person": p.sub,
            "may": {
                "propose": _PROPOSE in p.permissions,
                "approve": _APPROVE in p.permissions,
            },
            "terms": _terms(),
            "environment": _ENVIRONMENT,
            "connected": connected,
            "proposals": shown,
            "revisions": progress.several(site.store, p.org, page),
            "skipped": min(skip, len(known)),
            "more": max(0, len(known) - skip - _PAGE),
        }

    return await _run(p, work)


@router.post("/proposals")
async def propose(request: Request, p: _Person) -> Response:
    _may(p, _PROPOSE)
    limits = {"original": MAX_REQUEST, "file": MAX_TOTAL, "policy": _BODY_LIMIT}
    files = await _uploads(request, limits)
    order, product = files["original"][1], files["file"][1]
    terms = _wanted(files["policy"][1])

    def work() -> dict[str, Any]:
        site = _site()
        try:
            report, shells = inspect_for_exchange(product, order)
            pins = inspection.snapshot(order, product, report)
        except inspection.Refused:
            raise _fail(422, "The product does not meet this buyer request.") from None
        except ValueError:
            raise _fail(422, "The files could not be read.") from None
        if len(shells) != 1:
            raise _fail(422, "Publish one product with one shell at a time.")
        made = proposals.propose(
            site.proposals,
            site.store,
            site.blobs,
            p.org,
            order,
            product,
            pins,
            shells[0],
            terms,
            by=p.sub,
            at=int(time.time()),
        )
        return _asked(made)

    return await _run(p, work)


@router.get("/proposals/{proposal}/{part}")
async def material(proposal: _Id, part: str, p: _Person) -> Response:
    """The exact bytes a proposal is about, so that an approver can inspect them."""
    if part not in ("product", "order"):
        raise _fail(422, "Invalid request.")

    def work() -> bytes:
        site = _site()
        pins = proposals.get(site.proposals, p.org, proposal)["pins"]
        return site.blobs.get(p.org, pins[f"{part}Sha256"])

    return await _run(p, work, lambda raw: Response(raw, headers=_FILE))


@router.post("/proposals/{proposal}/decision")
async def decide(proposal: _Id, request: Request, p: _Person) -> Response:
    _may(p, _APPROVE)
    body = await _read(request, _Decision)

    def work() -> dict[str, Any]:
        site, now = _site(), int(time.time())
        terms = body.terms.model_dump(exclude_none=True)
        if body.decision == "approved" and terms != _terms(body.terms.until):
            raise Conflict("terms changed")
        done = proposals.decide(
            site.proposals,
            site.store,
            p.org,
            proposal,
            body.decision,
            body.reason,
            terms,
            by=p.sub,
            at=now,
        )
        if body.decision == "approved":
            done = _carry_out(site, p, proposal)
        return _asked(done)

    return await _run(p, work)


def _carry_out(site: _Site, p: Principal, proposal: str) -> dict[str, Any]:
    asked = proposals.get(site.proposals, p.org, proposal)
    if asked["terms"] != _terms(asked["terms"].get("until")):
        raise Conflict("terms changed")
    now = int(time.time())
    return proposals.carry_out(
        site.proposals, site.store, site.blobs, p.org, proposal, by=p.sub, at=now
    )


@router.post("/proposals/{proposal}/publish")
async def publish(proposal: _Id, p: _Person) -> Response:
    """Carry out a stored approval: after a crash, or after the connectors restarted."""
    _may(p, _APPROVE)
    return await _run(p, lambda: _asked(_carry_out(_site(), p, proposal)))


@router.post("/revisions/{revision}/withdraw")
async def withdraw(revision: _Id, request: Request, p: _Person) -> Response:
    _may(p, _APPROVE)
    body = await _read(request, _Reason)

    def work() -> dict[str, Any]:
        site, now = _site(), int(time.time())
        proposals.withdraw(
            site.store, p.org, revision, by=p.sub, at=now, reason=body.reason
        )
        return progress.progress(site.store, p.org, revision)

    return await _run(p, work)


@router.post("/revisions/{revision}/again")
async def again(revision: _Id, request: Request, p: _Person) -> Response:
    """Ask again for a negotiation or transfer that a connector ended."""
    _may(p, _APPROVE)
    body = await _read(request, _Again)

    def work() -> dict[str, Any]:
        site, now = _site(), int(time.time())
        found = progress.progress(site.store, p.org, revision)
        if body.operation not in {s.get("retry") for s in found["stages"]}:
            raise Conflict("not an ended request")
        why = {"by": p.sub, "reason": body.reason}
        progress.ask_again(site.store, p.org, body.operation, why, now)
        return progress.progress(site.store, p.org, revision)

    return await _run(p, work)
