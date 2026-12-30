# SPDX-License-Identifier: MPL-2.0
"""Opt-in AAS 3.1 checks on the Classic writer's own JSON and AASX bytes."""

from io import BytesIO
from zipfile import BadZipFile, ZipFile

from aas_core3_1 import jsonization
from basyx.aas import model
from basyx.aas.adapter import aasx

from app.services.classic_files import PackageFileError, check_package_files
from app.services.classic_model_check import (
    ModelExportError,
    check_model,
    read_document,
)


class JsonExportError(ModelExportError):
    """The generated JSON model or package failed a requested check."""


def check_json_output(text: str, *, reference_json: str | None = None) -> None:
    """Check both SDK round-trip integrity and the hydrated store when available."""
    try:
        doc = read_document(text)
        environment = jsonization.environment_from_jsonable(doc)
        check_model(environment, doc, "JSON", reference_json=reference_json)
    except ModelExportError as exc:
        raise JsonExportError(str(exc)) from exc
    except jsonization.DeserializationException as exc:
        raise JsonExportError(
            f"AAS 3.1 JSON could not be read at {exc.path}. {exc.cause[:240]}"
        ) from exc
    except (LookupError, TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise JsonExportError(
            "The generated AAS 3.1 JSON could not be verified."
        ) from exc


def check_json_package(
    package: bytes,
    reference_json: str,
    objects: model.DictObjectStore,
    files: aasx.DictSupplementaryFileContainer,
) -> None:
    """Check the actual model part, then reopen the package through its relationships."""
    try:
        with ZipFile(BytesIO(package)) as archive:
            if archive.namelist().count("aasx/data.json") != 1:
                raise JsonExportError("Expected one generated JSON model part.")
            text = archive.read("aasx/data.json").decode("utf-8-sig")
        check_json_output(text, reference_json=reference_json)
        check_package_files(package, objects, files)
    except JsonExportError:
        raise
    except PackageFileError as exc:
        raise JsonExportError(str(exc)) from exc
    except (
        BadZipFile,
        LookupError,
        TypeError,
        ValueError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise JsonExportError(
            "The generated AASX or its files could not be verified."
        ) from exc
