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
from app.services.studio import plant, published
from app.services.studio.backup import restore
from app.services.studio.delivery import batch, inspect, read_buyer, review
from app.services.studio.handoff import deliver, open_delivery
from app.services.studio.models import RESOURCES, catalogue
from app.services.studio.package import Part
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


# Each Studio client has labels and editors for a fixed set of guides. A cached
# client predating guide negotiation expects exactly the original three.
_V1_GUIDES = ("02006", "02003", "02004")
_V2_GUIDES = (*_V1_GUIDES, "02034", "02066")
# Keep the release sets stable for older browser tabs during staged updates.
_V3_PLANS = (
    "02002@1.0.4",
    "02007@1.0.3",
    "02013@1.0.3",
    "02014@1.0.3",
    "02019@1.0.4",
    "02022@1.0.3",
    "02029-1@1.0.2",
    "02031-1@1.0",
    "02031-2@1.0",
    "02038-1@1.0.3",
    "02046@1.0.2",
    "02099-1@1.0.2",
)


_V4_PLANS = (
    "02002@1.0.4",
    "02004@2.0.4",
    "02005@1.0.2",
    "02005@1.1.2",
    "02006@3.0.3",
    "02007@1.0.3",
    "02008@1.1.3",
    "02009@1.0.2",
    "02013@1.0.3",
    "02014@1.0.3",
    "02019@1.0.4",
    "02022@1.0.3",
    "02023@1.0.3",
    "02029-1@1.0.2",
    "02031-1@1.0",
    "02031-2@1.0",
    "02032@1.0.1",
    "02035-1@1.0.1",
    "02035-2@1.0.2",
    "02035-3@1.0.2",
    "02035-4@1.0.2",
    "02035-5@1.0.2",
    "02035-6@1.0.2",
    "02035-7@1.0.2",
    "02038-1@1.0.3",
    "02046@1.0.2",
    "02047@1.0.3",
    "02080@1.0.2",
    "02097@1.0",
    "02099-1@1.0.2",
)


_V5_PLANS = (
    *_V4_PLANS,
    "02001@1.0.3",
    "02001@1.0.3~pea",
    "02010@1.0.3",
    "02011@1.1.4",
    "02011@1.0.3",
    "02012@1.0.2",
    "02015@2.0.3",
    "02016@2.0.2",
    "02018@1.0.2",
    "02020@1.0.3",
    "02021@1.0.3",
    "02026@1.0.3",
    "02027@1.0.2",
    "02027@2.0.1",
    "02036@1.0.1",
    "02037-1@1.0",
    "02045@1.0.2",
    "02048@1.0.1",
    "02053@1.0.3",
    "02056@1.0.3",
    "02058@1.0.2",
    "02059@1.0.2",
    "02060@1.0.2",
)


@router.get("/templates")
def templates(
    guides: Literal["v1", "v2", "v3", "v4", "v5", "v6"] = "v1",
) -> dict[str, dict]:
    """Return only the guides supported by the requested client version."""
    available = catalogue()
    codes = _V1_GUIDES if guides == "v1" else _V2_GUIDES
    result = {code: available[code] for code in codes}
    if guides == "v3":
        result.update({k: published.summaries()[k] for k in _V3_PLANS})
    if guides == "v4":
        result.update({k: published.summaries()[k] for k in _V4_PLANS})
    if guides == "v5":
        result.update({k: published.summaries()[k] for k in _V5_PLANS})
    if guides == "v6":
        result.update(published.summaries())
    return result


@router.get("/guides/{code}", response_class=Response)
def published_guide(code: str) -> Response:
    """Load one release on demand. Only installed plans are addressable."""
    if code not in published.summaries():
        raise HTTPException(404, "This published guide is not installed.")
    return Response(content=published.plan_bytes(code), media_type="application/json")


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
        "request": 64 * 1024,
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
        return await run_in_threadpool(_upload, name, data, purpose, separator)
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


async def _review_request(request: Request, kind: str) -> dict:
    limit = min(36 * MIB, get_settings().max_upload_size_mb * MIB)
    buffer = bytearray()
    async for chunk in request.stream():
        if len(buffer) + len(chunk) > limit:
            raise HTTPException(
                413, "Request too large. Select fewer products or smaller files."
            )
        buffer.extend(chunk)
    try:
        return await run_in_threadpool(_submit, bytes(buffer), kind, request)
    except StudioError as exc:
        raise HTTPException(422, str(exc)) from exc
