"""Local, stateless Supplier Studio. No persistence or third-party requests."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.services.studio.backup import restore
from app.services.studio.delivery import batch, inspect, read_buyer, review
from app.services.studio.handoff import deliver, open_delivery
from app.services.studio.models import catalogue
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
from app.utils.upload_security import read_upload_file

router = APIRouter(prefix="/api/studio", tags=["supplier-studio"])


@router.get("/templates")
def templates():
    return catalogue()


def _upload(name: str, data: bytes, purpose: str) -> dict:
    fmt = Path(name).suffix.lower().removeprefix(".")
    if purpose == "delivery" and fmt == "zip":
        return open_delivery(data)
    if purpose == "draft" and fmt == "json":
        return restore(data)
    if purpose == "source" and fmt in ("csv", "xlsx", "pdf"):
        return source(data, fmt)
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


@router.post("/open")
async def open_file(
    response: Response,
    file: Annotated[UploadFile, File()],
    purpose: Literal[
        "open", "source", "attachment", "request", "draft", "delivery"
    ] = "open",
):
    response.headers["Cache-Control"] = "no-store"
    limit = {
        "open": MAX_TOTAL,
        "draft": 35 * MIB,
        "delivery": MAX_TOTAL + 2 * MIB,
        "source": MAX_FILE,
        "attachment": MAX_FILE,
        "request": 64 * 1024,
    }[purpose]
    data = await read_upload_file(
        file, min(limit, get_settings().max_upload_size_mb * MIB)
    )
    try:
        return await run_in_threadpool(_upload, file.filename or "", data, purpose)
    except StudioError as exc:
        raise HTTPException(422, str(exc)) from exc


def _submit(data: bytes, kind: str) -> dict:
    payload = read_json(data)
    peers = payload.get("otherIds", [])
    if (
        not isinstance(peers, list)
        or len(peers) > 5000
        or any(not isinstance(item, str) for item in peers)
    ):
        raise StudioError("Use a list of existing catalogue identifiers.")
    try:
        if kind == "delivery":
            return deliver(payload, set(peers))
        if kind == "batch":
            return batch(payload, set(peers))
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
    limit = min(36 * MIB, get_settings().max_upload_size_mb * MIB)
    buffer = bytearray()
    async for chunk in request.stream():
        if len(buffer) + len(chunk) > limit:
            raise HTTPException(
                413, "Request too large. Select fewer products or smaller files."
            )
        buffer.extend(chunk)
    try:
        return await run_in_threadpool(_submit, bytes(buffer), kind)
    except StudioError as exc:
        raise HTTPException(422, str(exc)) from exc
