"""
Pydantic models for form submission data.

These models define the structure of data submitted from the frontend
when saving or exporting a submodel.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from app.schemas.ui_schema import PackageFileIssue


class ElementFormData(BaseModel):
    """
    Form data for a single SubmodelElement.

    The structure mirrors the UI schema but only contains
    user-editable values.
    """

    # Common value field for simple types
    value: Any = None
    semanticId: str | None = None
    valueId: str | None = None

    # For SubmodelElementCollection
    elements: dict[str, "ElementFormData"] | None = None

    # For SubmodelElementList
    items: list["ElementFormData"] | None = None
    sourceItem: StrictInt | Literal["new"] | None = None
    semanticIdListElement: str | None = None

    # For Range
    min: Any = None
    max: Any = None

    # For Entity
    globalAssetId: str | None = None
    statements: dict[str, "ElementFormData"] | None = None

    # For File
    contentType: str | None = None
    valueEncoding: str | None = None

    # Sparse declarative edits. An empty string explicitly clears an optional field.
    capability: dict[str, dict[str, str]] | None = None
    event: dict[str, str] | None = None

    # For Relationship
    first: str | None = None
    second: str | None = None
    annotations: list["ElementFormData"] | None = None

    # Further occurrences of a repeatable element; the element itself is the first
    occurrences: list["ElementFormData"] | None = None

    class Config:
        extra = "allow"


# Enable forward references
ElementFormData.model_rebuild()


MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024
MAX_ATTACHMENT_TOTAL = 20 * 1024 * 1024
MAX_ATTACHMENTS = 256
MAX_ATTACHMENT_PATH = 512


class PackageAttachment(BaseModel):
    """Bytes for one referenced part of a Classic AASX. Never persisted as a draft."""

    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=2, max_length=MAX_ATTACHMENT_PATH)
    contentType: str = Field(min_length=3, max_length=100)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    dataBase64: str = Field(
        min_length=4, max_length=(MAX_ATTACHMENT_BYTES + 2) // 3 * 4, repr=False
    )


class SubmodelFormData(BaseModel):
    """
    Complete form submission data for a Submodel.

    This is the top-level structure submitted when saving or exporting.
    """

    elements: dict[str, ElementFormData] = Field(default_factory=dict)
    metadata: dict[str, Any] | None = None
    # Request precondition only. The digest is never written to the AAS.
    templateSha256: str | None = Field(
        default=None, pattern=r"^[a-f0-9]{64}$", strict=True, exclude_if=lambda value: value is None
    )
    attachments: list[PackageAttachment] = Field(
        default_factory=list,
        max_length=MAX_ATTACHMENTS,
        exclude_if=lambda files: not files,
        repr=False,
    )

    def for_hydration(self) -> dict[str, Any]:
        """Keep omitted properties distinct from a deliberate null (clear)."""
        return self.model_dump(exclude_unset=True)


    @field_validator("elements", mode="before")
    @classmethod
    def ensure_elements_dict(cls, v):
        if v is None:
            return {}
        return v


ModelFormat = Literal["aasx", "aasx-xml", "json", "aasx-json-3.1", "json-3.1"]
ExportFormat = Literal[ModelFormat, "pdf"]


class ExportRequest(BaseModel):
    """Request for exporting a filled submodel."""

    template_name: str
    form_data: SubmodelFormData
    format: ExportFormat = "aasx"
    filename: str | None = None


class UploadResponse(BaseModel):
    """Response after uploading an AASX file."""

    success: bool
    schema_: dict[str, Any] | None = Field(default=None, alias="schema")
    error: str | None = None
    filename: str | None = None

    model_config = {
        "populate_by_name": True,
    }


class HydrateResponse(BaseModel):
    """Response after hydrating a template."""

    success: bool
    download_url: str | None = None
    error: str | None = None


class ValidationError(BaseModel):
    """Validation error detail."""

    field: str
    message: str
    code: str | None = None


class FileReferenceReview(BaseModel):
    """Missing or inconsistent parts before adding any user-selected files."""

    templateSha256: str
    issues: list[PackageFileIssue]


class ValidationResult(BaseModel):
    """Result of form validation."""

    valid: bool
    errors: list[ValidationError] = Field(default_factory=list)
    warnings: list[ValidationError] = Field(default_factory=list)
    fileReview: FileReferenceReview | None = Field(default=None, exclude_if=lambda v: v is None)


class LocalTemplateInfo(BaseModel):
    """Metadata for a local template."""

    name: str
    path: str
    idta_number: str | None = None
    title: str | None = None
    status: str = "local"
    source: str = "local"
    file_path: str | None = None


class LocalTemplateUploadResponse(BaseModel):
    """Response after uploading a local template."""

    success: bool
    template: LocalTemplateInfo | None = None
    error: str | None = None
