# SPDX-License-Identifier: MPL-2.0
"""A narrowly scoped correction to the declared type of an existing thumbnail."""

from __future__ import annotations

import hashlib
from io import BytesIO

from basyx.aas import model
from basyx.aas.adapter import aasx

from app.schemas.form_data import MAX_ATTACHMENT_BYTES, MAX_ATTACHMENT_PATH
from app.schemas.ui_schema import ThumbnailProposal
from app.services.classic_files import PackageFileError, package_references
from app.services.classic_uploads import attachment_suffix, part_key, verify_media

_IMAGE_TYPES = {"image/png", "image/jpeg"}


class _ThumbnailBuffer(BytesIO):
    def write(self, data, /) -> int:
        if self.tell() + len(data) > MAX_ATTACHMENT_BYTES:
            raise PackageFileError("The thumbnail is too large to review.")
        return super().write(data)


def reviewed_thumbnail(
    objects: model.DictObjectStore, files: aasx.DictSupplementaryFileContainer
) -> tuple[model.Resource, ThumbnailProposal] | None:
    """Only an unshared part of a single shell can be corrected this way."""
    shells = [obj for obj in objects if isinstance(obj, model.AssetAdministrationShell)]
    if len(shells) != 1:
        return None
    image = shells[0].asset_information.default_thumbnail
    if (
        not image
        or not image.content_type
        or image.content_type.lower() not in _IMAGE_TYPES
    ):
        return None
    path = image.path
    if not path or len(path) > MAX_ATTACHMENT_PATH or path not in files:
        return None
    stored = files.get_content_type(path)
    if (
        not stored
        or stored.lower() not in _IMAGE_TYPES
        or stored.lower() == image.content_type.lower()
    ):
        return None
    key = part_key(path)
    if sum(part_key(name) == key for name in files) != 1:
        return None
    if sum(part_key(name) == key for name, _ in package_references(objects)) != 1:
        return None
    try:
        suffix = attachment_suffix(path)
        with _ThumbnailBuffer() as buffer:
            files.write_file(path, buffer)
            data = buffer.getvalue()
        verify_media(data, suffix, stored.lower())
    except PackageFileError:
        return None
    return image, ThumbnailProposal(
        path=path,
        expectedType=image.content_type,
        storedType=stored,
        sha256=hashlib.sha256(data).hexdigest(),
        bytes=len(data),
    )


def apply_thumbnail_review(
    objects: model.DictObjectStore,
    files: aasx.DictSupplementaryFileContainer,
    source: bytes,
    decision: object,
) -> None:
    """Recheck the source and image in this request, then edit only the output model."""
    if decision is None:
        return
    if decision == hashlib.sha256(source).hexdigest() and (
        target := reviewed_thumbnail(objects, files)
    ):
        image, proposal = target
        image.content_type = proposal.storedType
        return
    raise PackageFileError(
        "Clear the old thumbnail decision and review the current source."
    )
