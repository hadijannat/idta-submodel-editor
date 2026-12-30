# SPDX-License-Identifier: MPL-2.0
"""Keep source issues visible and offer only repairs a Classic attachment can make."""

from __future__ import annotations

import pytest
from app.schemas.ui_schema import SubmodelUISchema
from app.services.parser import ParserService

from tests.test_classic_xml import _change
from tests.test_hydrator_supplementary_files import (
    MIXED_CASE_PART,
    THUMBNAIL_PART,
    _build_aasx,
)


def test_shared_missing_path_counts_thumbnail_and_edited_file():
    path = "/new/shared.png"
    raw = _template(path, "image/png", other_path=path)
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    (issue,) = schema["fileIssues"]
    assert issue["fromEditedSubmodel"] and issue["referenceCount"] == 2
    typed = SubmodelUISchema.model_validate(schema)
    assert typed.fileIssues[0].referenceCount == 2


def test_editable_reference_reports_single_use_separately_from_an_alias():
    path = "/new/shared.png"
    raw = _template(path.upper(), "image/png", other_path=path)
    schema = ParserService().parse_aasx_to_ui_schema(raw)
    issue = next(item for item in schema["fileIssues"] if item["path"] == path)
    assert issue["referenceCount"] == 1
    assert issue["uploadBlock"] == "alias"


def _template(path: str, media: str, other_path: str = MIXED_CASE_PART) -> bytes:
    def replace(data: bytes) -> bytes:
        return (
            data.replace(MIXED_CASE_PART.encode(), other_path.encode())
            .replace(THUMBNAIL_PART.encode(), path.encode())
            .replace(b"image/png", media.encode(), 1)
        )

    return _change(_build_aasx(), "aasx/data.xml", replace)


@pytest.mark.parametrize(
    ("path", "media", "other", "block"),
    [
        ("/new/photo.png", "image/png", MIXED_CASE_PART, None),
        ("/new/photo.jpg", "image/jpeg", MIXED_CASE_PART, None),
        ("/new/part.aml", "application/mtp", MIXED_CASE_PART, "media"),
        ("/new/photo.svg", "application/pdf", MIXED_CASE_PART, "extension"),
        ("/new/photo.png", "image/jpeg", MIXED_CASE_PART, "media"),
        ("new/photo.png", "image/png", MIXED_CASE_PART, "path"),
        ("/aasx/data.json", "application/json", MIXED_CASE_PART, "path"),
        ("/new/folder name/photo.png", "image/png", MIXED_CASE_PART, "path"),
        ("/" + "abc/" * 127 + "long.png", "image/png", MIXED_CASE_PART, "path"),
        ("/new/a.png", "image/png", "/new/Ａ.png", "alias"),
        ("/new/a.png", "image/png", "/new/%61.png", "alias"),
        ("/new/a.png", "image/png", "/new/A.png", "alias"),
        ("/new/a.png", "image/jpeg", "/new/a.png", "conflict"),
        ("/new/a.png", "image/png", "/new/a.png", None),
    ],
)
def test_missing_source_upload_restriction(path, media, other, block):
    schema = ParserService().parse_aasx_to_ui_schema(_template(path, media, other))
    parsed = SubmodelUISchema.model_validate(schema)
    issue = next(item for item in parsed.fileIssues if item.path == path)
    assert issue.storedType is None
    assert issue.uploadBlock == block
    assert media in issue.expectedTypes
