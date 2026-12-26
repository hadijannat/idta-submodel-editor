"""
Export endpoints for generating various output formats.

Supports AASX, JSON, and PDF export formats.
"""

import io
import logging
import re
import unicodedata
import zipfile
from typing import Annotated, Literal
from urllib.parse import quote

from basyx.aas import model
from fastapi import APIRouter, Body, Depends, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from app.config import get_settings
from app.dependencies import get_fetcher, get_hydrator, get_parser, get_pdf_service
from app.errors import APIError, ErrorCode
from app.routers.classic_forms import ClassicFormRoute
from app.schemas.form_data import ExportFormat, ExportRequest, SubmodelFormData
from app.services.classic_files import PackageFileError
from app.services.classic_xml import XmlExportError
from app.services.export_validation import validate_export
from app.services.fetcher import TemplateFetcherService
from app.services.hydrator import HydratorService, PDFExportService
from app.services.parser import ParserService, schema_for_submission

logger = logging.getLogger(__name__)

router = APIRouter(route_class=ClassicFormRoute, prefix="/api/export", tags=["export"])


MAX_BATCH_BYTES = 50 * 1024 * 1024
_UNSAFE_NAME = re.compile(r'[<>:"/\\|?*]')
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])", re.IGNORECASE)


def _extension(fmt: ExportFormat) -> str:
    return "aasx" if fmt == "aasx-xml" else fmt


def _component(value: str) -> bool:
    return (
        bool(value)
        and value.isprintable()
        and value == value.strip()
        and value[0] != "."
        and not value.endswith(".")
        and not _UNSAFE_NAME.search(value)
    )


def _disposition(template_name: str, ext: str) -> str:
    name = f"{template_name}.{ext}"
    if name.isascii() and _component(name):
        return f'attachment; filename="{name}"'
    return "attachment; filename*=UTF-8''" + quote(name, safe="")


def _filenames(requests: list[ExportRequest]) -> list[str]:
    """Resolve the whole ZIP's names before fetching a template or building a row."""
    seen: dict[str, int] = {}
    files = []
    for index, row in enumerate(requests):
        name = row.filename
        if name is None:
            name = f"{row.template_name}_{index}.{_extension(row.format)}"
        name = unicodedata.normalize("NFC", name)
        if (
            not _component(row.template_name)
            or not _component(name)
            or len(name.encode("utf-8")) > 255
            or _DEVICE.fullmatch(name.split(".", 1)[0].rstrip())
            or not name.casefold().endswith("." + _extension(row.format))
        ):
            raise APIError(
                ErrorCode.VALIDATION_FAILED,
                "Use a template name and one portable filename with the selected extension.",
                detail={"row": index + 1},
            )
        key = name.casefold()
        if key in seen:
            raise APIError(
                ErrorCode.VALIDATION_FAILED,
                "Every file in a batch needs a distinct name.",
                detail={"row": index + 1, "conflicts_with": seen[key]},
            )
        seen[key] = index + 1
        files.append(name)
    return files


def _render(
    template: bytes,
    template_name: str,
    form: SubmodelFormData,
    fmt: ExportFormat,
    parser: ParserService,
    hydrator: HydratorService,
    pdf_service: PDFExportService | None,
    include_conformance: bool,
) -> bytes:
    """Single and batch exports pass through the same validation, including PCF."""
    if form.attachments and fmt not in ("aasx", "aasx-xml"):
        raise APIError(ErrorCode.VALIDATION_FAILED, "Use AASX to include attachments.")
    data = form.for_hydration()
    schema = schema_for_submission(parser, template, data)
    errors, warnings = validate_export(schema, data)
    if fmt in ("aasx", "aasx-xml"):
        try:
            if fmt == "aasx":
                return hydrator.hydrate_submodel(template, data)
            return hydrator.hydrate_submodel(template, data, write_json=False)
        except (PackageFileError, XmlExportError) as exc:
            raise APIError(
                ErrorCode.VALIDATION_FAILED,
                str(exc),
                detail={"format": fmt, "template_name": template_name},
            ) from exc
    if fmt == "json":
        return hydrator.hydrate_to_json(template, data).encode("utf-8")
    if fmt != "pdf":
        raise APIError(ErrorCode.BAD_REQUEST, "Unsupported export format.")
    if not get_settings().pdf_enabled or pdf_service is None:
        raise APIError(ErrorCode.FEATURE_DISABLED, "PDF export is not enabled")
    return pdf_service.generate_pdf_from_form(
        template,
        data,
        include_conformance=include_conformance,
        errors=errors,
        warnings=warnings,
        display_template_name=template_name,
    )


# Static routes must precede /{template_name}. Otherwise FastAPI interprets
# "batch" as a template and validates the array as a single form.
@router.post("/batch")
async def batch_export(
    requests: Annotated[list[ExportRequest], Body(min_length=1, max_length=100)],
    fetcher: Annotated[TemplateFetcherService, Depends(get_fetcher)],
    hydrator: Annotated[HydratorService, Depends(get_hydrator)],
    parser: Annotated[ParserService, Depends(get_parser)],
    status: Annotated[
        Literal["published", "deprecated"],
        Query(description="Template status filter"),
    ] = "published",
    version: Annotated[str | None, Query(description="Template version")] = None,
    pdf_service: Annotated[PDFExportService | None, Depends(get_pdf_service)] = None,
) -> Response:
    """Return one file per input, or report a failed row without a partial ZIP."""
    filenames = _filenames(requests)
    buffer = io.BytesIO()
    total = 0
    last_path = None
    template = b""
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for index, (req, name) in enumerate(zip(requests, filenames, strict=True), 1):
            context = {"row": index, "template_name": req.template_name}
            try:
                path = f"{status}/{req.template_name}"
                if version:
                    path += f"/{version}"
                if last_path != path:
                    template = await fetcher.fetch_template_aasx(path)
                    last_path = path
                content = await run_in_threadpool(
                    _render,
                    template,
                    req.template_name,
                    req.form_data,
                    req.format,
                    parser,
                    hydrator,
                    pdf_service,
                    True,
                )
                total += len(content)
                if total > MAX_BATCH_BYTES:
                    raise APIError(
                        ErrorCode.FILE_TOO_LARGE,
                        "The batch exceeds 50 MiB before ZIP compression. Split it into smaller batches.",
                    )
                await run_in_threadpool(archive.writestr, name, content)
            except APIError as exc:
                raise APIError(
                    exc.code,
                    exc.message,
                    {**(exc.detail or {}), **context},
                    exc.status_code,
                ) from exc
            except model.AASConstraintViolation as exc:
                raise APIError(
                    ErrorCode.VALIDATION_FAILED,
                    "The submitted values violate an AAS constraint.",
                    detail={**context, "constraint_id": exc.constraint_id},
                ) from exc
            except ValueError as exc:
                raise APIError(ErrorCode.BAD_REQUEST, str(exc), detail=context) from exc
            except Exception as exc:
                logger.exception("Batch export failed on row %d", index)
                raise APIError(
                    ErrorCode.INTERNAL_ERROR,
                    "Failed to create batch export",
                    detail=context,
                ) from exc

    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="submodels.zip"'},
    )


@router.post("/{template_name}")
async def export_submodel(
    template_name: str,
    form_data: SubmodelFormData,
    format: Annotated[
        ExportFormat,
        Query(description="Export format"),
    ] = "aasx",
    status: Annotated[
        Literal["published", "deprecated"],
        Query(description="Template status filter"),
    ] = "published",
    version: Annotated[str | None, Query(description="Template version")] = None,
    include_conformance: Annotated[
        bool,
        Query(description="Include conformance summary in PDF export"),
    ] = True,
    fetcher: Annotated[TemplateFetcherService, Depends(get_fetcher)] = None,
    hydrator: Annotated[HydratorService, Depends(get_hydrator)] = None,
    parser: Annotated[ParserService, Depends(get_parser)] = None,
    pdf_service: Annotated[PDFExportService | None, Depends(get_pdf_service)] = None,
) -> Response:
    """
    Export a filled submodel in the specified format.

    Formats:
    - aasx: AASX package with a JSON model (default)
    - aasx-xml: AASX package with a checked AAS 3.1 XML model
    - json: JSON serialization
    - pdf: PDF report
    """
    try:
        template_path = f"{status}/{template_name}"
        if version:
            template_path = f"{template_path}/{version}"
        template_bytes = await fetcher.fetch_template_aasx(template_path)
        content = await run_in_threadpool(
            _render,
            template_bytes,
            template_name,
            form_data,
            format,
            parser,
            hydrator,
            pdf_service,
            include_conformance,
        )
        media_type = {
            "aasx": "application/asset-administration-shell-package+xml",
            "json": "application/json",
            "pdf": "application/pdf",
        }[_extension(format)]
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": _disposition(template_name, _extension(format))},
        )

    except APIError:
        raise
    except model.AASConstraintViolation as exc:
        raise APIError(
            code=ErrorCode.VALIDATION_FAILED,
            message="The submitted values violate an AAS constraint.",
            detail={"constraint_id": exc.constraint_id},
        ) from exc
    except ValueError as e:
        raise APIError(
            code=ErrorCode.BAD_REQUEST,
            message=str(e),
            detail={"template_name": template_name},
        )
    except Exception as e:
        logger.exception(f"Failed to export {template_name}")
        raise APIError(
            code=ErrorCode.INTERNAL_ERROR,
            message="Failed to export submodel",
            detail={"template_name": template_name, "error": str(e)},
        )


@router.get("/{template_name}/preview")
async def preview_submodel(
    template_name: str,
    fetcher: Annotated[TemplateFetcherService, Depends(get_fetcher)],
    parser: Annotated[ParserService, Depends(get_parser)],
    status: Annotated[
        Literal["published", "deprecated"],
        Query(description="Template status filter"),
    ] = "published",
    version: Annotated[str | None, Query(description="Template version")] = None,
) -> dict:
    """
    Get a preview of the template structure without form data.

    Useful for displaying template information before editing.
    """
    try:
        template_path = f"{status}/{template_name}"
        if version:
            template_path = f"{template_path}/{version}"
        aasx_bytes = await fetcher.fetch_template_aasx(template_path)
        schema = parser.parse_aasx_to_ui_schema(aasx_bytes)

        # Return summary information
        return {
            "submodelId": schema["submodelId"],
            "idShort": schema["idShort"],
            "semanticId": schema.get("semanticId"),
            "description": schema.get("description"),
            "elementCount": len(schema.get("elements", [])),
            "elements": _summarize_elements(schema.get("elements", [])),
        }
    except APIError:
        raise
    except Exception as e:
        logger.exception(f"Failed to preview {template_name}")
        raise APIError(
            code=ErrorCode.INTERNAL_ERROR,
            message="Failed to preview template",
            detail={"template_name": template_name, "error": str(e)},
        )


def _summarize_elements(
    elements: list[dict], depth: int = 0, max_depth: int = 2
) -> list[dict]:
    """Create a summary of elements for preview."""
    if depth > max_depth:
        return []

    summary = []
    for elem in elements:
        elem_summary = {
            "idShort": elem["idShort"],
            "modelType": elem["modelType"],
            "semanticLabel": elem.get("semanticLabel"),
            "cardinality": elem.get("cardinality", "[1]"),
        }

        # Include nested elements for collections
        if elem["modelType"] == "SubmodelElementCollection":
            nested = elem.get("elements", [])
            elem_summary["childCount"] = len(nested)
            if depth < max_depth:
                elem_summary["children"] = _summarize_elements(
                    nested, depth + 1, max_depth
                )

        elif elem["modelType"] == "SubmodelElementList":
            elem_summary["listType"] = elem.get("typeValueListElement")
            elem_summary["itemCount"] = len(elem.get("items", []))

        summary.append(elem_summary)

    return summary
