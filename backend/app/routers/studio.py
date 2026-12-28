"""Local, stateless Supplier Studio. No persistence or third-party requests."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from hashlib import sha256
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated, Literal

from anyio import from_thread
from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.config import get_settings
from app.services.studio import plant, published, releases, requirement_fields
from app.services.studio.backup import restore
from app.services.studio.buyer import read_buyer
from app.services.studio.buyer_schema import MAX_REQUEST, BuyerV2
from app.services.studio.delivery import batch, inspect, review
from app.services.studio.handoff import deliver, open_delivery
from app.services.studio.inspection import inspect_receipt
from app.services.studio.models import RESOURCES, catalogue
from app.services.studio.package import Part
from app.services.studio.part_type import part_type
from app.services.studio.product_checks import read_product
from app.services.studio.quantities import inspect_quantities
from app.services.studio.requirements import validate_for_issue, validate_requirements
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


def read_model_file(data: bytes, fmt: str, target: str):
    """Read an AASX/XML/JSON model for other routers; Studio errors become ValueError."""
    try:
        return read_product(data, fmt, target)
    except StudioError:
        raise ValueError("The file could not be read as a supported model.") from None


def inspect_for_exchange(data: bytes, original: bytes) -> tuple[dict, list[str]]:
    """The receipt check of a product, and its shells; for the exchange routes."""
    try:
        report = inspect_receipt(data, "aasx", original)
        found = read_product(data, "aasx", report["target"]).environment
    except StudioError as exc:
        raise ValueError(str(exc)) from None
    return report, [s["id"] for s in found["assetAdministrationShells"]]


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
    return await _checked_request(request, response, validate_requirements)


@router.post("/requirements/issue")
async def issue_profile(request: Request, response: Response) -> BuyerV2:
    """Check a new request against the reader available on this installation."""
    return await _checked_request(request, response, validate_for_issue)


async def _checked_request(
    request: Request, response: Response, check: Callable[[dict], BuyerV2]
) -> BuyerV2:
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
        return await run_in_threadpool(check, read_json(data))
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


_ENVELOPE = 16 * 1024


async def _limited_stream(request: Request, limit: int) -> AsyncGenerator[bytes, None]:
    # The envelope has its own small allowance for boundaries and part headers.
    remaining = limit + _ENVELOPE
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


def _file_schema(*fields: str) -> dict:
    return {
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": list(fields),
                        "properties": {
                            key: {"type": "string", "format": "binary"}
                            for key in fields
                        },
                    }
                }
            },
        }
    }


class _StudioFiles(MultiPartParser):
    """Stop oversized file parts before Starlette spools them to disk."""

    def __init__(self, request: Request, maximum: int, limits: dict[str, int]):
        super().__init__(
            request.headers,
            _limited_stream(request, maximum),
            max_files=len(limits),
            max_fields=0,
        )
        self.limits = limits
        self.header_bytes = _ENVELOPE
        self.remaining = 0

    def _count_header(self, size: int) -> None:
        self.header_bytes -= size
        if self.header_bytes < 0:
            raise HTTPException(413, "The file headers exceed the size limit.")

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._count_header(end - start)
        super().on_header_field(data, start, end)

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._count_header(end - start)
        super().on_header_value(data, start, end)

    def on_headers_finished(self) -> None:
        super().on_headers_finished()
        key = self._current_part.field_name
        if key not in self.limits:
            raise HTTPException(422, "Unexpected file input.")
        self.remaining = self.limits[key]

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.remaining -= end - start
        if self.remaining < 0:
            raise HTTPException(413, "The file exceeds the size limit.")
        super().on_part_data(data, start, end)


async def _uploads(
    request: Request, limits: dict[str, int]
) -> dict[str, tuple[str, bytes]]:
    if (
        request.headers.get("content-type", "").split(";")[0].lower()
        != "multipart/form-data"
    ):
        raise HTTPException(415, "Choose files to upload.")
    # File parameters spool before the endpoint runs. Bound the full stream
    # (including chunked requests) and enforce an independent limit per file.
    maximum = min(sum(limits.values()), get_settings().max_upload_size_mb * MIB)
    try:
        form = await _StudioFiles(request, maximum, limits).parse()
    except MultiPartException as exc:
        raise HTTPException(
            400, "Submit the files in a valid multipart request."
        ) from exc
    try:
        if len(form.multi_items()) != len(limits) or form.keys() != limits.keys():
            raise HTTPException(422, "Choose exactly one file for each required input.")
        files = {}
        for key, limit in limits.items():
            f = form[key]
            if not isinstance(f, UploadFile):
                raise HTTPException(422, "Choose a file for each required input.")
            limit = min(limit, maximum)
            data = await f.read(limit + 1)
            if len(data) > limit:
                raise HTTPException(413, "The file exceeds the size limit.")
            files[key] = (f.filename or "", data)
        return files
    finally:
        await form.close()


@router.post("/inspect", openapi_extra=_file_schema("original", "file"))
async def inspect_delivery(request: Request, response: Response) -> dict:
    """Check a received product against the buyer's separately selected original."""
    response.headers["Cache-Control"] = "no-store"
    uploads = await _uploads(
        request, {"original": MAX_REQUEST, "file": MAX_TOTAL + 2 * MIB}
    )
    original_name, original = uploads["original"]
    name, data = uploads["file"]
    if Path(original_name).suffix.lower() != ".json":
        raise HTTPException(422, "Choose the original JSON buyer request.")
    try:
        return await run_in_threadpool(
            inspect_receipt, data, Path(name).suffix.lower().removeprefix("."), original
        )
    except releases.ReleaseMismatch as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except StudioError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post(
    "/inspect-quantities",
    openapi_extra=_file_schema("original", "file", "agreement"),
)
async def inspect_agreed_quantities(request: Request, response: Response) -> dict:
    """Inspect a buyer ZIP and the separately retained quantity agreement together."""
    response.headers["Cache-Control"] = "no-store"
    uploads = await _uploads(
        request,
        {
            "original": MAX_REQUEST,
            "file": MAX_TOTAL + 2 * MIB,
            "agreement": MAX_REQUEST,
        },
    )
    for key, suffix in (
        ("original", ".json"),
        ("file", ".zip"),
        ("agreement", ".json"),
    ):
        if Path(uploads[key][0]).suffix.lower() != suffix:
            raise HTTPException(
                422, "Choose the request JSON, buyer ZIP and quantity agreement JSON."
            )
    try:
        return await run_in_threadpool(
            inspect_quantities,
            uploads["original"][1],
            uploads["file"][1],
            uploads["agreement"][1],
        )
    except releases.ReleaseMismatch as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except StudioError as exc:
        raise HTTPException(422, str(exc)) from exc


def _part_type(data: bytes, fmt: str, target: str, language: str | None) -> dict:
    found = part_type(read_product(data, fmt, target).environment, language)
    return {"sha256": sha256(data).hexdigest(), **found}


@router.post("/part-type", openapi_extra=_file_schema("file"))
async def catena_x_part_type(
    request: Request,
    response: Response,
    target: Literal["3.0", "3.1"] = "3.1",
    language: Annotated[str | None, Query(max_length=40)] = None,
) -> dict:
    """The Catena-X part type of a finished file, and every value it leaves out."""
    response.headers["Cache-Control"] = "no-store"
    name, data = (await _uploads(request, {"file": MAX_TOTAL}))["file"]
    fmt = Path(name).suffix.lower().removeprefix(".")
    if fmt not in ("aasx", "json", "xml"):
        raise HTTPException(422, "Choose an AASX, JSON or XML file.")
    try:
        return await run_in_threadpool(_part_type, data, fmt, target, language)
    except StudioError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/open", openapi_extra=_file_schema("file"))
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
    name, data = (await _uploads(request, {"file": limit}))["file"]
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
        report, _ = review(payload, set(peers))
        if not report["ready"]:
            # A refusal has no output file to identify the attempted review.
            # Pair it with the original HTTP body, including JSON whitespace.
            report["reviewInputSha256"] = sha256(data).hexdigest()
        return report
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
