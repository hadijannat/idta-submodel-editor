# SPDX-License-Identifier: MPL-2.0
"""A thumbnail can be re-labelled only for one reviewed, unambiguous source."""

from __future__ import annotations

import hashlib
import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from basyx.aas import model
from basyx.aas.adapter import aasx
from fastapi.testclient import TestClient

from app.dependencies import get_fetcher
from app.main import app
from app.schemas.ui_schema import SubmodelUISchema
from app.services.hydrator import HydratorService
from app.services.parser import ParserService
from app.services.validation import validate_form_data
from tests.test_classic_files import ORIGINAL, _image
from tests.test_classic_repair import _template
from tests.test_classic_xml import _change
from tests.test_hydrator_supplementary_files import (
    MIXED_CASE_PART,
    PNG_BYTES,
    THUMBNAIL_PART,
    _build_aasx,
)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _mismatch(*, picture=None, other=MIXED_CASE_PART, declared="image/jpeg"):
    data = _template(THUMBNAIL_PART, declared, other)
    return _change(
        data, THUMBNAIL_PART[1:], lambda _: _image() if picture is None else picture
    )


def _form(choice):
    return {**ORIGINAL, "metadata": {"acceptThumbnailTypeFor": choice}}


@pytest.mark.parametrize("fmt", ["aasx", "aasx-xml"])
def test_thumbnail_correction_requires_review_and_keeps_all_bytes(monkeypatch, fmt):
    data = _mismatch()

    class Source:
        async def fetch_template_aasx(self, path):
            return data

    monkeypatch.setitem(app.dependency_overrides, get_fetcher, Source)
    client = TestClient(app)
    schema = ParserService().parse_aasx_to_ui_schema(data)
    parsed = SubmodelUISchema.model_validate(schema)
    assert parsed.templateSha256 == _sha(data)
    assert parsed.thumbnailProposal.model_dump() == {
        "path": THUMBNAIL_PART,
        "expectedType": "image/jpeg",
        "storedType": "image/png",
        "sha256": _sha(_image()),
        "bytes": len(_image()),
    }
    assert schema["fileIssues"][0]["storedType"] == "image/png"
    url = f"/api/export/Thumbnail?format={fmt}"
    assert client.post(url, json=ORIGINAL).status_code == 422
    assert client.post(url, json=_form("0" * 64)).status_code == 422
    reviewed = _form(_sha(data))
    assert not validate_form_data(schema, reviewed)[0]
    accepted = client.post(url, json=reviewed)
    assert accepted.status_code == 200, accepted.text[:300]
    reopened = ParserService().parse_aasx_to_ui_schema(accepted.content)
    assert not reopened["fileIssues"]
    assert not reopened.get("thumbnailProposal")
    with ZipFile(BytesIO(accepted.content)) as archive:
        assert archive.read(THUMBNAIL_PART[1:]) == _image()
        assert archive.read(MIXED_CASE_PART[1:]) == PNG_BYTES
    # Another request must still see the original declaration and require review.
    assert client.post(url, json=ORIGINAL).status_code == 422
    assert ParserService().parse_aasx_to_ui_schema(data) == schema


def test_correction_edits_only_one_declaration_in_the_derived_model():
    data = _mismatch()
    hydrate = HydratorService().hydrate_to_json
    original = {**ORIGINAL, "metadata": {"submodelId": "urn:test:edited"}}
    approved = _form(_sha(data))
    approved["metadata"].update(original["metadata"])
    before = json.loads(hydrate(data, original))
    after = json.loads(hydrate(data, approved))
    resource = before["assetAdministrationShells"][0]["assetInformation"][
        "defaultThumbnail"
    ]
    assert resource["contentType"] == "image/jpeg"
    resource["contentType"] = "image/png"
    assert after == before


@pytest.mark.parametrize("answer", ["", False, 1, [], {}, "0" * 64, "accept"])
def test_refuse_a_stale_or_invalid_thumbnail_decision_at_both_boundaries(answer):
    data = _mismatch()
    schema = ParserService().parse_aasx_to_ui_schema(data)
    errors, _ = validate_form_data(schema, _form(answer))
    assert "metadata.acceptThumbnailTypeFor" in {item.field for item in errors}
    with pytest.raises(ValueError, match="thumbnail"):
        HydratorService().hydrate_to_stores(data, _form(answer))


@pytest.mark.parametrize(
    "source",
    [
        _build_aasx(),
        _mismatch(picture=b"bad payload"),
        _mismatch(picture=_image("JPEG")),
        _mismatch(other=THUMBNAIL_PART),
        _mismatch(declared="application/pdf"),
        _template("/missing.png", "image/jpeg"),
    ],
    ids=["ordinary", "invalid-bytes", "wrong-bytes", "shared", "non-image", "missing"],
)
def test_no_proposal_cannot_be_overridden_by_a_matching_digest(source):
    schema = ParserService().parse_aasx_to_ui_schema(source)
    assert not schema.get("thumbnailProposal")
    form = _form(_sha(source))
    schema["templateSha256"] = _sha(source)
    errors, _ = validate_form_data(schema, form)
    assert "metadata.acceptThumbnailTypeFor" in {item.field for item in errors}
    with pytest.raises(ValueError, match="thumbnail"):
        HydratorService().hydrate_to_stores(source, form)


def test_same_image_in_a_different_package_needs_a_new_decision():
    data = _mismatch()
    changed = _change(data, MIXED_CASE_PART[1:], lambda b: b + b"x")
    parsed = ParserService().parse_aasx_to_ui_schema(changed)
    assert parsed["thumbnailProposal"]["sha256"] == _sha(_image())
    assert parsed["templateSha256"] != _sha(data)
    with pytest.raises(ValueError, match="thumbnail"):
        HydratorService().hydrate_to_stores(changed, _form(_sha(data)))


def test_oversized_thumbnail_gets_no_proposal(monkeypatch):
    from app.services import classic_thumbnail

    data = _mismatch()
    monkeypatch.setattr(classic_thumbnail, "MAX_ATTACHMENT_BYTES", len(_image()) - 1)
    assert not ParserService().parse_aasx_to_ui_schema(data).get("thumbnailProposal")
    with pytest.raises(ValueError, match="thumbnail"):
        HydratorService().hydrate_to_stores(data, _form(_sha(data)))


def test_repeated_shell_or_aliased_reference_cannot_pick_a_target():
    from app.services.classic_thumbnail import reviewed_thumbnail

    data = _mismatch()
    objects = model.DictIdentifiableStore()
    files = aasx.DictSupplementaryFileContainer()
    with aasx.AASXReader(BytesIO(data), failsafe=False) as reader:
        reader.read_into(objects, files)
    assert reviewed_thumbnail(objects, files)
    files.add_file(THUMBNAIL_PART.lower(), BytesIO(_image()), "image/png")
    assert not reviewed_thumbnail(objects, files)
    files.delete_file(THUMBNAIL_PART.lower())
    assert reviewed_thumbnail(objects, files)
    objects.add(
        model.AssetAdministrationShell(
            model.AssetInformation(
                model.AssetKind.INSTANCE, global_asset_id="urn:test:other"
            ),
            id_="urn:test:shell2",
        )
    )
    assert not reviewed_thumbnail(objects, files)
