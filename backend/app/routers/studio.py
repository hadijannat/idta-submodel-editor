"""Local, stateless Supplier Studio. No persistence or third-party requests."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal

from anyio import from_thread
from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.config import get_settings
from app.services.studio import plant, published, releases, requirement_fields
from app.services.studio.backup import restore
from app.services.studio.buyer import read_buyer
from app.services.studio.delivery import batch, inspect, review
from app.services.studio.handoff import deliver, open_delivery
from app.services.studio.models import RESOURCES, catalogue
from app.services.studio.package import Part
from app.services.studio.buyer_schema import MAX_REQUEST, BuyerV2
from app.services.studio.requirements import validate_requirements
from app.services.studio.safety import (
    MAX_FILE,
    MAX_TOTAL,
    MIB,
    StudioError,
    read_json,
    safe_path,
    verify_media,
)
from app.services.studio.sources import source

router = APIRouter(prefix="/api/studio", tags=["supplier-studio"])
# Leave workers available for interactive checks even while bulk reviews run.
_batch_slots = BoundedSemaphore(2)


@router.get("/templates")
def templates(guides: releases.Version = "v1") -> dict[str, dict]:
    """Return only the guides supported by the requested client version."""
    try:
        plans = {} if guides in ("v1", "v2") else published.summaries()
        return releases.select(guides, catalogue(guides), plans)
    except releases.ReleaseMismatch as exc:
        raise HTTPException(503, detail=str(exc)) from exc


@router.get("/guides/{code}", response_class=Response)
def published_guide(code: str) -> Response:
    """Load one release on demand. Only released plans are addressable."""
    try:
        if code not in published.summaries():
            raise HTTPException(404, "This published guide is not installed.")
        return Response(
            content=published.plan_bytes(code), media_type="application/json"
        )
    except releases.ReleaseMismatch as exc:
        raise HTTPException(503, detail=str(exc)) from exc


@router.get("/requirements/schema")
def requirements_schema() -> dict:
    """JSON Schema for portable v2 requests. Validate guide bindings separately."""
    return BuyerV2.model_json_schema()


@router.get("/requirements/fields/{code}")
def fields_for_guide(code: str) -> requirement_fields.FieldCatalogue:
    """Load one pinned field tree for either a quick start or a published guide."""
    try:
        entry = requirement_fields.installed().get(code)
        if entry is None:
            raise HTTPException(404, "This guide is not installed.")
        return requirement_fields.field_catalogue(code, entry)
    except releases.ReleaseMismatch as exc:
        raise HTTPException(503, detail=str(exc)) from exc


@router.post("/requirements/validate")
async def validate_profile(request: Request, response: Response) -> BuyerV2:
    """Check a request without saving it or making a delivery decision."""
    response.headers["Cache-Control"] = "no-store"
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(415, "Submit the buyer request as JSON.")
    data = await _bounded_json(
        request, MAX_REQUEST, "Keep the buyer request within 64 KiB."
    )
    try:
        return await run_in_threadpool(validate_requirements, read_json(data))
    except releases.ReleaseMismatch as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except StudioError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/catalogue", response_class=Response)
def template_catalogue() -> Response:
    """Static release metadata, loaded only when the user opens the catalogue."""
    return Response(
        content=(RESOURCES / "idta-catalogue.json").read_bytes(),
        media_type="application/json",
    )


def _upload(name: str, data: bytes, purpose: str, separator: str | None) -> dict:
    fmt = Path(name).suffix.lower().removeprefix(".")
    if purpose == "delivery" and fmt == "zip":
        return open_delivery(data)
    if purpose == "draft" and fmt == "json":
        return restore(data)
    if purpose == "source" and fmt in ("csv", "xlsx", "pdf"):
        return source(data, fmt, separator=separator)
    if purpose == "plant" and fmt == "aml":
        return plant.project(data, for_picker=True).options()
    if purpose == "attachment":
        media = verify_media(data, name)
        if not media or "/" in name or "\\" in name:
            raise StudioError("Choose a file with a plain filename.")
        return Part(safe_path("/aasx/files/" + name), media, data).as_json()
    if purpose == "request" and fmt == "json":
        profile = read_buyer(read_json(data))
        if profile:
            return profile.model_dump()
    if purpose == "open" and fmt in ("aasx", "json", "xml"):
        return inspect(data, fmt)
    raise StudioError("Select a supported file for this action.")


async def _limited_stream(request: Request, limit: int) -> AsyncGenerator[bytes, None]:
    # The envelope has its own small allowance for boundaries and part headers.
    remaining = limit + 16 * 1024
    size = request.headers.get("content-length")
    if size is not None:
        if not size.isascii() or not size.isdecimal() or len(size) > 20:
            raise HTTPException(400, "Invalid upload length.")
        if int(size) > remaining:
            raise HTTPException(413, "The upload exceeds the size limit.")
    async for chunk in request.stream():
        remaining -= len(chunk)
        if remaining < 0:
            raise HTTPException(413, "The upload exceeds the size limit.")
        yield chunk


@router.post(
    "/open",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def open_file(
    request: Request,
    response: Response,
    separator: Literal["comma", "semicolon", "tab"] | None = None,
    buyerSchema: Literal["1", "2"] = "1",
    purpose: Literal[
        "open", "source", "attachment", "request", "draft", "delivery", "plant"
    ] = "open",
):
    response.headers["Cache-Control"] = "no-store"
    limit = {
        "open": MAX_TOTAL,
        "draft": 35 * MIB,
        "delivery": MAX_TOTAL + 2 * MIB,
        "source": MAX_FILE,
        "attachment": MAX_FILE,
        "plant": MAX_FILE,
        "request": MAX_REQUEST,
    }[purpose]
    limit = min(limit, get_settings().max_upload_size_mb * MIB)
    if (
        request.headers.get("content-type", "").split(";")[0].lower()
        != "multipart/form-data"
    ):
        raise HTTPException(415, "Choose one file to upload.")
    # FastAPI File parameters spool before the endpoint runs. Limit incoming
    # bytes first, including chunked uploads, then enforce the exact file limit.
    try:
        form = await MultiPartParser(
            request.headers, _limited_stream(request, limit), max_files=1, max_fields=0
        ).parse()
    except MultiPartException as exc:
        raise HTTPException(
            400, "Submit one file in a valid multipart request."
        ) from exc
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(422, "Choose one file to upload.")
        name = file.filename or ""
        data = await file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, "The file exceeds the size limit.")
    finally:
        await form.close()
    try:
        result = await run_in_threadpool(_upload, name, data, purpose, separator)
        # Older clients cannot display field rules or distinguish versions with
        # different guide selections. Require explicit support on all imports.
        if buyerSchema == "1" and purpose in {"request", "draft", "delivery"}:
            profile = (
                result
                if purpose == "request"
                else result.get("delivery", result).get("buyer")
            )
            if profile and profile.get("schemaVersion") == 2:
                raise StudioError(
                    "Open this buyer request in a v2-compatible Supplier Studio."
                )
        return result
    except releases.ReleaseMismatch as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except StudioError as exc:
        raise HTTPException(422, str(exc)) from exc


def _submit(data: bytes, kind: str, request: Request) -> dict:
    def check_connection() -> None:
        if from_thread.run(request.is_disconnected):
            raise HTTPException(499, "Catalogue review cancelled.")

    payload = read_json(data)
    peers = payload.get("otherIds", [])
    if isinstance(peers, list) and len(peers) > 5000:
        raise StudioError(
            "More than 5,000 catalogue identifiers were submitted. "
            "Check fewer products together or resolve duplicate identifiers."
        )
    if not isinstance(peers, list) or any(not isinstance(item, str) for item in peers):
        raise StudioError("Use a list of existing catalogue identifiers.")
    try:
        if kind == "delivery":
            return deliver(payload, set(peers))
        if kind == "batch":
            return batch(payload, set(peers), check_connection)
        return review(payload, set(peers))[0]
    except (KeyError, TypeError, AttributeError, UnicodeError, IndexError) as exc:
        raise StudioError(
            "The submitted model or buyer request has an unexpected structure."
        ) from exc


@router.post("/review")
async def check(
    request: Request,
    response: Response,
    kind: Literal["product", "batch", "delivery"] = "product",
):
    response.headers["Cache-Control"] = "no-store"
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "Submit the draft as JSON.")
    if kind == "batch" and not _batch_slots.acquire(blocking=False):
        raise HTTPException(
            429,
            "Other catalogue reviews are still running. Try again shortly.",
            headers={"Retry-After": "5"},
        )
    try:
        return await _review_request(request, kind)
    finally:
        if kind == "batch":
            _batch_slots.release()


async def _bounded_json(request: Request, limit: int, message: str) -> bytes:
    buffer = bytearray()
    async for chunk in request.stream():
        if len(buffer) + len(chunk) > limit:
            raise HTTPException(413, message)
        buffer.extend(chunk)
    return bytes(buffer)


async def _review_request(request: Request, kind: str) -> dict:
    limit = min(36 * MIB, get_settings().max_upload_size_mb * MIB)
    data = await _bounded_json(
        request, limit, "Request too large. Select fewer products or smaller files."
    )
    try:
        return await run_in_threadpool(_submit, data, kind, request)
    except releases.ReleaseMismatch as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except StudioError as exc:
        raise HTTPException(422, str(exc)) from exc
