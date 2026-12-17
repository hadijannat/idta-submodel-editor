"""Read unfinished work. A restored draft carries no previous delivery verdict."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .buyer import read_buyer
from .models import compact, parse_model
from .package import decode_files
from .safety import StudioError, digest, read_json

Checksum = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
SourceName = Annotated[str, Field(min_length=1, max_length=1024)]
Cell = Annotated[str, Field(max_length=4000)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SourceRow(Record):
    name: SourceName
    sha256: Checksum
    row: int = Field(ge=2, le=101)
    columns: list[Cell] = Field(min_length=1, max_length=60)
    cells: list[Cell] = Field(min_length=1, max_length=60)

    @model_validator(mode="after")
    def check_shape(self) -> SourceRow:
        if len(self.columns) != len(self.cells):
            raise ValueError("Missing or extra source cells.")
        return self


class SourceNote(Record):
    key: str = Field(
        pattern=r"^[A-Za-z][A-Za-z0-9_]*\.[a-z]{2,3}(-[A-Z]{2})?$", max_length=120
    )
    value: str = Field(max_length=250_000)
    text: str = Field(max_length=250_000)
    file: SourceName
    page: int | None = Field(default=None, ge=1, le=40)
    row: int | None = Field(default=None, ge=2, le=101)
    sha256: Checksum
    restored: bool = True

    @model_validator(mode="after")
    def require_locator(self) -> SourceNote:
        if (self.page is None) == (self.row is None):
            raise ValueError("Expected one page or row.")
        self.restored = True
        return self


class Activity(Record):
    at: int = Field(ge=0, le=8_640_000_000_000_000)
    action: str = Field(max_length=8192)


class Backup(Record):
    studioDraft: Literal[1]
    label: str = Field(max_length=4000)
    environment: dict
    files: list[dict] = Field(max_length=128)
    buyer: dict | None
    format: Literal["aasx-json", "aasx-xml", "json", "xml"]
    target: Literal["3.1", "3.0"]
    example: bool = False
    sourceRow: SourceRow | None = None
    citations: list[SourceNote] = Field(max_length=100)
    importIssues: list[Annotated[str, Field(max_length=8192)]] | None = Field(
        default=None, max_length=100
    )
    history: list[Activity] = Field(max_length=150)


def restore(data: bytes) -> dict:
    try:
        draft = Backup.model_validate(read_json(data))
    except ValidationError as exc:
        raise StudioError("Choose a complete Supplier Studio v1 draft backup.") from exc

    buyer = read_buyer(draft.buyer)

    # Decode structure only. Incomplete values and a pending 3.0 conversion are
    # expected here. Delivery must run the full checks for the chosen target.
    raw = compact(draft.environment)
    try:
        obj, _ = parse_model(raw, "json", "3.1")
    except StudioError as exc:
        try:
            obj, _ = parse_model(raw, "json", "3.0")
        except StudioError:
            raise exc from None
    if (
        obj != draft.environment
        or len(obj.get("assetAdministrationShells", [])) > 1
        or not (obj.get("submodels") or obj.get("assetAdministrationShells"))
        or any(sm.get("kind") == "Template" for sm in obj.get("submodels", []))
    ):
        raise StudioError("A draft must contain one editable product or its submodels.")
    parts = decode_files(draft.files)
    if any(
        entry.get("sha256") != digest(part.content)
        or entry.get("size") != len(part.content)
        for entry, part in zip(draft.files, parts, strict=True)
    ):
        raise StudioError("An attachment is missing its original size or checksum.")
    metadata = draft.model_dump(
        exclude={"studioDraft", "files", "environment"}, exclude_none=True
    )
    metadata["buyer"] = buyer.model_dump() if buyer else None
    return {
        **metadata,
        "environment": obj,
        "files": [p.as_json() for p in parts],
        "backupSha256": digest(data),
    }
