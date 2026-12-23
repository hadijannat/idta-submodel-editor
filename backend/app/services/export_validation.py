# SPDX-License-Identifier: MPL-2.0
"""One export gate for single exports, bulk exports and migration previews."""

from app.errors import APIError, ErrorCode
from app.schemas.form_data import ValidationError
from app.schemas.pcf import PCFValidateRequest
from app.services.pcf import is_pcf_template, validate_pcf
from app.services.validation import validate_form_data


def validate_export(
    schema: dict, data: dict, *, template_name: str | None = None
) -> tuple[list[ValidationError], list[ValidationError]]:
    context = {"template_name": template_name} if template_name is not None else {}
    errors, warnings = validate_form_data(schema, data)
    if errors:
        raise APIError(
            code=ErrorCode.VALIDATION_FAILED,
            message="Validation failed",
            detail={
                **context,
                "errors": [e.model_dump() for e in errors],
                "warnings": [w.model_dump() for w in warnings],
            },
        )

    # PCF-specific validation for Carbon Footprint templates
    if is_pcf_template(schema):
        pcf_result = validate_pcf(
            PCFValidateRequest(
                form_data=data,
                template_schema=schema,
            )
        )
        if not pcf_result.valid:
            raise APIError(
                code=ErrorCode.VALIDATION_FAILED,
                message="PCF validation failed",
                detail={
                    **context,
                    "errors": [e.model_dump() for e in pcf_result.errors],
                    "warnings": [w.model_dump() for w in pcf_result.warnings],
                    "completeness_score": pcf_result.completeness_score,
                },
            )
    return errors, warnings
