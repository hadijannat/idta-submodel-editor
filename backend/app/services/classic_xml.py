# SPDX-License-Identifier: MPL-2.0
"""Check an XML package produced in this process against its hydrated stores.

The Classic JSON writer and the XML writer receive the same BaSyx objects.
Compare the whole environment using a separate SDK. Use the actual AASX
relationships to reopen the package and read the files, including thumbnails.
This module is deliberately limited to the writer's own output.
"""

from __future__ import annotations

from io import BytesIO
from zipfile import BadZipFile, ZipFile

from aas_core3_1 import xmlization
from basyx.aas import model
from basyx.aas.adapter import aasx

from app.services.classic_files import PackageFileError, check_package_files
from app.services.classic_model_check import PACKAGE_ENGINE as ENGINE  # noqa: F401 - existing module API
from app.services.classic_model_check import (
    ModelExportError,
    check_model,
    read_document,
)


class XmlExportError(ModelExportError):
    """The selected encoding cannot preserve or validate the requested model."""


def check_xml_output(
    package: bytes,
    reference_json: str,
    objects: model.DictObjectStore,
    files: aasx.DictSupplementaryFileContainer,
) -> None:
    """Refuse a non-verifiable export before sending any bytes to the caller."""
    try:
        with ZipFile(BytesIO(package)) as archive:
            xml = archive.read("aasx/data.xml").decode("utf-8-sig")
        environment = xmlization.environment_from_str(xml)
        check_model(environment, read_document(reference_json), "XML")
        check_package_files(package, objects, files)
    except (PackageFileError, ModelExportError) as exc:
        raise XmlExportError(str(exc)) from exc
    except xmlization.DeserializationException as exc:
        raise XmlExportError(
            f"AAS 3.1 XML could not be read at {exc.path}. {exc.cause[:240]}"
        ) from exc
    except (
        BadZipFile,
        LookupError,
        TypeError,
        ValueError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise XmlExportError(
            "The generated AAS 3.1 XML or its files could not be verified. No package was exported."
        ) from exc
