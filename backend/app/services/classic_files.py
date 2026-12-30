# SPDX-License-Identifier: MPL-2.0
"""Package-local files in the Classic editor.

Read the references from every model, including related submodels and thumbnails.
Only inspect in-memory AASX stores. A file value is never a host path or a request
to resolve a remote resource.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from io import BytesIO
from zipfile import BadZipFile

from basyx.aas import model
from basyx.aas.adapter import aasx

from app.services.submodel_elements import iterate_all_elements
from app.utils.aasx_reader import SafeAASXReader


class PackageFileError(ValueError):
    """The package would lose or misrepresent a local file."""


def package_references(objects: model.DictObjectStore) -> Iterator[tuple[str, str | None]]:
    for obj in objects:
        if isinstance(obj, model.AssetAdministrationShell):
            image = obj.asset_information.default_thumbnail
            if image and image.path:
                yield image.path, image.content_type
        elif isinstance(obj, model.Submodel):
            for elem in iterate_all_elements(obj.submodel_element):
                if isinstance(elem, model.File) and elem.value:
                    yield elem.value, elem.content_type


def local_parts(objects: model.DictObjectStore) -> dict[str, set[str]]:
    """Include every declared type so conflicting uses of one path cannot pass."""
    paths: dict[str, set[str]] = {}
    for path, media in package_references(objects):
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", path):
            continue
        kinds = paths.setdefault(path, set())
        if media:
            kinds.add(media.lower())
    return paths


def file_issues(
    objects: model.DictObjectStore, files: aasx.DictSupplementaryFileContainer
) -> list[dict]:
    """Show inherited problems on opening a template without blocking repairs."""
    available = set(files)
    issues = []
    for path, kinds in sorted(local_parts(objects).items()):
        actual = files.get_content_type(path) if path in available else None
        if not actual or (kinds and kinds != {actual.lower()}):
            issues.append(
                {
                    "path": path,
                    "expectedTypes": sorted(kinds),
                    "storedType": actual,
                }
            )
    return issues


def require_local_files(
    objects: model.DictObjectStore, files: aasx.DictSupplementaryFileContainer
) -> None:
    issues = file_issues(objects, files)
    if not issues:
        return
    first = issues[0]
    message = (
        "The stored media type differs from the file reference."
        if first["storedType"]
        else "A referenced file is missing. Attach the file or change its reference."
    )
    raise PackageFileError(
        f"{message} {first['path'][:240]} ({len(issues)} file issues)"
    )


def check_package_files(
    package: bytes,
    objects: model.DictObjectStore,
    files: aasx.DictSupplementaryFileContainer,
    *,
    template: bool = False,
) -> None:
    """Reopen the writer's own output via its relationships and compare actual bytes."""
    try:
        restored = model.DictIdentifiableStore()
        attachments = aasx.DictSupplementaryFileContainer()
        # Templates can have empty self-managed entity identifiers. The template
        # reader keeps these placeholders. A delivered instance gets the strict SDK.
        source = (
            SafeAASXReader(BytesIO(package))
            if template
            else aasx.AASXReader(BytesIO(package), failsafe=False)
        )
        with source as reader:
            reader.read_into(restored, attachments)
        if {obj.id for obj in objects} != {obj.id for obj in restored}:
            raise PackageFileError(
                "The AASX reader could not recover all model identifiers."
            )
        required = local_parts(objects)
        if required != local_parts(restored) or set(required) != set(attachments):
            raise PackageFileError(
                "The AASX reader could not recover every file reference."
            )
        for path in required:
            if files.get_sha256(path) != attachments.get_sha256(path) or (
                files.get_content_type(path) != attachments.get_content_type(path)
            ):
                raise PackageFileError(
                    "The AASX export changed an attachment or its media type."
                )
    except PackageFileError:
        raise
    except (
        BadZipFile,
        LookupError,
        TypeError,
        ValueError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise PackageFileError(
            "The AASX reader could not verify the model and its files. No package was exported."
        ) from exc
