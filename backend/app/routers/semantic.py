# SPDX-License-Identifier: MPL-2.0
"""Semantic dictionary API endpoints."""

from typing import Annotated
import json
from typing import Literal

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.services.semantic.project_index import ProjectIndex


from fastapi import APIRouter, Depends, Query

from app.dependencies import get_semantic_service
from app.errors import APIError, ErrorCode
from app.schemas.semantic import (
    SemanticApplyPreviewRequest,
    SemanticApplyPreviewResponse,
    SemanticBatchResolveItem,
    SemanticBatchResolveRequest,
    SemanticBatchResolveResponse,
    SemanticProviderInfo,
    SemanticKind,
    SemanticResolveResponse,
    SemanticSearchResponse,
)
from app.services.semantic.service import SemanticService
from app.services.semantic.errors import SemanticRateLimitError

router = APIRouter(prefix="/api/semantic", tags=["semantic"])


def _handle_rate_limit(exc: SemanticRateLimitError) -> APIError:
    """Convert rate limit error to APIError with Retry-After header info."""
    return APIError(
        code=ErrorCode.UPSTREAM_RATE_LIMITED,
        message=str(exc),
        detail={"retry_after": exc.retry_after if exc.retry_after is not None else 60},
    )


@router.get("/providers", response_model=list[SemanticProviderInfo])
async def list_providers(
    service: Annotated[SemanticService, Depends(get_semantic_service)],
) -> list[SemanticProviderInfo]:
    """List available semantic providers with status details."""
    return service.providers_info()


@router.get("/search", response_model=SemanticSearchResponse)
async def search_semantics(
    service: Annotated[SemanticService, Depends(get_semantic_service)],
    q: Annotated[str, Query(min_length=2)],
    provider: Annotated[str | None, Query()] = None,
    kind: Annotated[SemanticKind | None, Query()] = None,
    lang: Annotated[str, Query()] = "en",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SemanticSearchResponse:
    """Search semantic dictionaries."""
    try:
        results, total = await service.search(
            q=q,
            provider=provider,
            kind=kind,
            lang=lang,
            limit=limit,
            offset=offset,
        )
        return SemanticSearchResponse(query=q, results=results, total=total)
    except SemanticRateLimitError as exc:
        raise _handle_rate_limit(exc)


@router.get("/resolve", response_model=SemanticResolveResponse)
async def resolve_semantic(
    service: Annotated[SemanticService, Depends(get_semantic_service)],
    identifier: Annotated[str, Query(alias="id")],
    provider: Annotated[str | None, Query()] = None,
    lang: Annotated[str, Query()] = "en",
) -> SemanticResolveResponse:
    """Resolve a semantic ID or IRI to a dictionary entry."""
    try:
        entry = await service.resolve(identifier, provider, lang)
    except SemanticRateLimitError as exc:
        raise _handle_rate_limit(exc)
    if not entry:
        raise APIError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Semantic entry not found",
            detail={"identifier": identifier},
        )
    return SemanticResolveResponse(entry=entry)


@router.post("/apply-preview", response_model=SemanticApplyPreviewResponse)
async def apply_preview(
    service: Annotated[SemanticService, Depends(get_semantic_service)],
    payload: SemanticApplyPreviewRequest,
) -> SemanticApplyPreviewResponse:
    """Preview semantic application and type suggestions."""
    try:
        result = await service.apply_preview(
            identifier=payload.identifier,
            provider=payload.provider,
            lang="en",
            element_type=payload.elementType,
            value_type=payload.valueType,
            prefer_iri=payload.preferIri,
        )
    except SemanticRateLimitError as exc:
        raise _handle_rate_limit(exc)
    if result is None:
        raise APIError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Semantic entry not found",
            detail={"identifier": payload.identifier},
        )
    return result


@router.post("/batch-resolve", response_model=SemanticBatchResolveResponse)
async def batch_resolve(
    service: Annotated[SemanticService, Depends(get_semantic_service)],
    payload: SemanticBatchResolveRequest,
) -> SemanticBatchResolveResponse:
    """Batch resolve multiple semantic IDs or IRIs.

    Resolves up to 100 identifiers in a single request. Useful for
    enriching auto-mapping with semantic synonyms and preferred names.
    """
    results: list[SemanticBatchResolveItem] = []

    for identifier in payload.identifiers:
        try:
            entry = await service.resolve(identifier, payload.provider, payload.lang)
            results.append(SemanticBatchResolveItem(identifier=identifier, entry=entry))
        except SemanticRateLimitError as exc:
            results.append(
                SemanticBatchResolveItem(
                    identifier=identifier,
                    error=f"Rate limited: retry after {exc.retry_after}s",
                )
            )
        except Exception:
            results.append(
                SemanticBatchResolveItem(
                    identifier=identifier,
                    error="The identifier could not be resolved.",
                )
            )

    return SemanticBatchResolveResponse(results=results)


_JSON_LIMIT = 8 * 1024 * 1024
_RAW_LIMIT = 32 * 1024 * 1024
_MAX_CONCEPTS = 5000
_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def _no_dup(pairs: list) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key")
        out[k] = v
    return out


def _no_const(_: str):
    raise ValueError("non-finite number")


def _strict_json(raw: bytes):
    return json.loads(
        raw.decode("utf-8"), object_pairs_hook=_no_dup, parse_constant=_no_const
    )


class _LookupParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identifier: str | None = Field(None, min_length=1, max_length=2048)
    query: str | None = Field(None, min_length=1, max_length=256)
    kind: SemanticKind | None = None
    lang: str = Field(
        "en", max_length=16, pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8}){0,3}$"
    )
    limit: int = Field(30, ge=1, le=100)
    offset: int = Field(0, ge=0, le=100_000)
    elementType: str | None = Field(None, max_length=64)
    valueType: str | None = Field(None, max_length=64)


class _ProjectLookupBody(_LookupParams):
    conceptDescriptions: list[dict] = Field(max_length=_MAX_CONCEPTS)


class _FileParams(_LookupParams):
    fmt: Literal["aasx", "xml", "json"]
    target: Literal["3.1", "3.0"] = "3.1"


def _fail(status: int, message: str) -> HTTPException:
    # Generic messages only: never echo input, paths or parser details.
    return HTTPException(status, message, headers=_NO_STORE)


def _require_enabled() -> None:
    if not get_settings().semantic_enabled:
        raise _fail(404, "Not found.")


async def _read_limited(request: Request, limit: int) -> bytes:
    size = request.headers.get("content-length")
    if size is not None:
        if not size.isascii() or not size.isdecimal() or len(size) > 20:
            raise _fail(400, "Invalid request length.")
        if int(size) > limit:
            raise _fail(413, "The request exceeds the size limit.")
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > limit:
            raise _fail(413, "The request exceeds the size limit.")
    if not buf:
        raise _fail(400, "The request body is empty.")
    return bytes(buf)


async def _lookup(environment: dict, p: _LookupParams) -> Response:
    if len(environment.get("conceptDescriptions") or []) > _MAX_CONCEPTS:
        raise _fail(413, "Too many concept descriptions.")
    try:
        index = ProjectIndex(environment)
        out = await index.lookup(
            query=p.query,
            identifier=p.identifier,
            lang=p.lang,
            limit=p.limit,
            offset=p.offset,
            kind=p.kind,
            element_type=p.elementType,
            value_type=p.valueType,
        )
    except (ValueError, TypeError, KeyError):
        raise _fail(422, "The concept descriptions could not be read.") from None
    return Response(
        json.dumps(out, ensure_ascii=False, separators=(",", ":"), default=str),
        media_type="application/json",
        headers=_NO_STORE,
    )


@router.post("/project/lookup", include_in_schema=True)
async def project_lookup(request: Request) -> Response:
    """Look up concepts in caller-supplied ConceptDescriptions (offline only)."""
    _require_enabled()
    raw = await _read_limited(request, _JSON_LIMIT)
    try:
        payload = _ProjectLookupBody.model_validate(_strict_json(raw))
    except (ValueError, ValidationError, RecursionError):
        raise _fail(422, "The request body is not valid.") from None
    env = {"conceptDescriptions": payload.conceptDescriptions}
    return await _lookup(env, payload)


@router.post("/project/file")
async def project_file(request: Request) -> Response:
    """Look up concepts in an uploaded AASX/XML/JSON model (raw body)."""
    _require_enabled()
    qp = request.query_params
    if len(qp.keys()) != len(set(qp.keys())) or any(
        len(qp.getlist(k)) != 1 for k in qp.keys()
    ):
        raise _fail(422, "The query parameters are not valid.")
    try:
        params = _FileParams.model_validate(dict(qp))
    except ValidationError:
        raise _fail(422, "The query parameters are not valid.") from None
    reader = getattr(request.app.state, "read_model_file", None)
    if reader is None:
        raise _fail(503, "File lookup is not available.")
    data = await _read_limited(request, _RAW_LIMIT)
    try:
        product = await run_in_threadpool(reader, data, params.fmt, params.target)
    except (ValueError, KeyError, TypeError, RecursionError):
        raise _fail(422, "The file could not be read as a supported model.") from None
    return await _lookup(product.environment, params)
