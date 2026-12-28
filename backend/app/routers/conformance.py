"""
Conformance API endpoints for exported AAS artifacts.
"""

from __future__ import annotations

import json
import logging
import tempfile
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.config import get_settings
from app.dependencies import get_current_user, get_fetcher, get_hydrator, get_parser
from app.errors import APIError, ErrorCode
from app.routers.classic_forms import ClassicFormRoute
from app.schemas.conformance import ConformanceCheckResponse, ConformanceIssue
from app.schemas.form_data import SubmodelFormData
from app.services.classic_files import PackageFileError
from app.services.classic_xml import ENGINE, XmlExportError
from app.services.conformance import run_conformance_check
from app.services.export_validation import validate_export
from app.services.fetcher import TemplateFetcherService
from app.services.hydrator import HydratorService
from app.services.parser import ParserService, schema_for_submission
from app.utils.upload_security import FileType, UploadValidator, read_upload_file

router = APIRouter(route_class=ClassicFormRoute, prefix="/api/conformance", tags=["conformance"])
logger = logging.getLogger(__name__)


class ConformanceTemplateRequest(BaseModel):
    """Run conformance check directly from template + form payload."""

    template_name: str = Field(description="Template name")
    form_data: SubmodelFormData = Field(description="Filled form payload")
    format_name: Literal["aasx", "aasx-xml", "json"] = Field(
        default="aasx",
        description="Artifact format used for conformance",
    )
    template_status: Literal["published", "deprecated"] = Field(
        default="published",
        description="Template status filter",
    )
    template_version: str | None = Field(
        default=None,
        description="Optional template version",
    )


def _infer_format(filename: str | None) -> Literal["aasx", "json"]:
    if not filename or "." not in filename:
        raise APIError(
            code=ErrorCode.INVALID_FILE_TYPE,
            message="Could not infer artifact format from filename",
            detail={"filename": filename},
        )
    ext = filename.rsplit(".", 1)[-1].lower()
    if ext == "aasx":
        return "aasx"
    if ext == "json":
        return "json"
    raise APIError(
        code=ErrorCode.INVALID_FILE_TYPE,
        message="Unsupported conformance file type",
        detail={"filename": filename, "supported": [".aasx", ".json"]},
    )


def _to_response(
    format_name: Literal["aasx", "json"],
    content: bytes,
) -> ConformanceCheckResponse:
    if format_name == "aasx":
        suffix = ".aasx"
    elif format_name == "json":
        suffix = ".json"
    else:
        raise APIError(
            code=ErrorCode.INVALID_FILE_TYPE,
            message="Unsupported conformance file type",
        )
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            temp_path = Path(tmp.name)
            tmp.write(content)

        try:
            result = run_conformance_check(temp_path, format_name)
        except APIError:
            raise
        except Exception as exc:
            logger.exception("Unexpected error running conformance check")
            raise APIError(
                code=ErrorCode.INTERNAL_ERROR,
                message="Conformance check failed",
            ) from exc
        return ConformanceCheckResponse(
            passed=result.passed,
            errors=result.errors,
            warnings=result.warnings,
            engine_version=result.engine_version,
            duration_ms=result.duration_ms,
            format=result.format,
        )
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


@router.post("/check", response_model=ConformanceCheckResponse)
async def check_conformance(
    file: Annotated[UploadFile, File(...)],
    format_name: Annotated[Literal["aasx", "json"] | None, Form()] = None,
    user: Annotated[dict | None, Depends(get_current_user)] = None,
) -> ConformanceCheckResponse:
    """
    Validate exported AASX/JSON artifacts using aas-test-engines.
    """
    settings = get_settings()
    content = await read_upload_file(file, settings.max_upload_size_mb * 1024 * 1024)

    resolved_format = format_name or _infer_format(file.filename)
    if resolved_format == "aasx":
        validator = UploadValidator(
            allowed_types=[FileType.AASX],
            max_size_bytes=settings.max_upload_size_mb * 1024 * 1024,
        )
        validator.validate_and_raise(content, file.filename)
    else:
        # JSON validation for conformance input.
        try:
            json.loads(content)
        except Exception as exc:
            raise APIError(
                code=ErrorCode.INVALID_FILE_TYPE,
                message="Uploaded JSON artifact is invalid",
                detail={"filename": file.filename},
            ) from exc

    return await run_in_threadpool(_to_response, resolved_format, content)


def _check_form(
    request: ConformanceTemplateRequest,
    template_bytes: bytes,
    hydrator: HydratorService,
    parser: ParserService,
) -> ConformanceCheckResponse:
    if request.form_data.attachments and request.format_name == "json":
        raise APIError(ErrorCode.VALIDATION_FAILED, "Use AASX to include attachments.")
    form_payload = request.form_data.for_hydration()
    schema = schema_for_submission(parser, template_bytes, form_payload)
    validate_export(schema, form_payload)
    if request.format_name == "json":
        content = hydrator.hydrate_to_json(template_bytes, form_payload).encode("utf-8")
    else:
        # The installed aas-test-engines CLI checks 3.0. Use the XML writer’s
        # independent 3.1 SDK and strict package read-back for this format.
        started = time.perf_counter()
        problems = []
        use_xml = request.format_name == "aasx-xml"
        try:
            if use_xml:
                hydrator.hydrate_submodel(template_bytes, form_payload, write_json=False)
            else:
                content = hydrator.hydrate_submodel(template_bytes, form_payload)
        except (XmlExportError, PackageFileError) as exc:
            problems.append(ConformanceIssue(level="error", message=str(exc)))
        if problems or use_xml:
            return ConformanceCheckResponse(
                passed=not problems,
                errors=problems,
                engine_version=ENGINE if use_xml else "BaSyx AASX file check",
                duration_ms=int(1000 * (time.perf_counter() - started)),
                format=request.format_name,
            )
    return _to_response(request.format_name, content)


@router.post("/check/form", response_model=ConformanceCheckResponse)
async def check_conformance_for_form(
    request: ConformanceTemplateRequest,
    user: Annotated[dict | None, Depends(get_current_user)] = None,
    fetcher: Annotated[TemplateFetcherService, Depends(get_fetcher)] = None,
    hydrator: Annotated[HydratorService, Depends(get_hydrator)] = None,
    parser: Annotated[ParserService, Depends(get_parser)] = None,
) -> ConformanceCheckResponse:
    """Run conformance check without artifact round-tripping through the client."""
    try:
        template_path = f"{request.template_status}/{request.template_name}"
        if request.template_version:
            template_path = f"{template_path}/{request.template_version}"
        template_bytes = await fetcher.fetch_template_aasx(template_path)

        return await run_in_threadpool(_check_form, request, template_bytes, hydrator, parser)
    except APIError:
        raise
    except ValueError as exc:
        raise APIError(
            code=ErrorCode.BAD_REQUEST,
            message=str(exc),
            detail={"template_name": request.template_name},
        ) from exc
    except Exception as exc:
        logger.exception("Failed to run conformance check for template payload")
        raise APIError(
            code=ErrorCode.INTERNAL_ERROR,
            message="Failed to run conformance check",
        ) from exc
