# SPDX-License-Identifier: MPL-2.0
"""Check an XML package produced in this process against its hydrated stores.

The Classic JSON writer and the XML writer receive the same BaSyx objects.
Compare the whole environment using a separate SDK. Use the actual AASX
relationships to reopen the package and read the files, including thumbnails.
This module is deliberately limited to the writer's own output.
"""

from __future__ import annotations

import json
from io import BytesIO
from itertools import islice
from zipfile import BadZipFile, ZipFile

import aas_core3_1
from aas_core3_1 import jsonization, xmlization
from basyx.aas import model
from basyx.aas.adapter import aasx

from app.services.submodel_elements import iterate_all_elements
from app.utils.aas_verification import v31

ENGINE = f"aas-core3.1 {aas_core3_1.__version__} + BaSyx AASX read-back"


class XmlExportError(ValueError):
    """The selected encoding cannot preserve or validate the requested model."""


def _instance_defaults(document: dict) -> dict:
    # IDTA-01001 v3.1.2, HasKind. The BaSyx JSON writer omits this default.
    # No other differences are discarded, including array order.
    for submodel in document.get("submodels", []):
        submodel.setdefault("kind", "Instance")
    return document


def local_parts(objects: model.DictObjectStore) -> set[str]:
    """Collect only package-local references. External resources are never fetched."""
    names = set()
    for obj in objects:
        if isinstance(obj, model.AssetAdministrationShell):
            image = obj.asset_information.default_thumbnail
            paths = [image.path] if image else []
        elif isinstance(obj, model.Submodel):
            paths = [
                elem.value
                for elem in iterate_all_elements(obj.submodel_element)
                if isinstance(elem, model.File)
            ]
        else:
            continue
        for path in paths:
            if path and not path.startswith("//") and ":" not in path.split("/")[0]:
                names.add(path)
    return names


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
        expected = _instance_defaults(json.loads(reference_json))
        actual = _instance_defaults(jsonization.to_jsonable(environment))
        if expected != actual:
            raise XmlExportError(
                "The XML read-back differs from the original model. No package was exported."
            )
        errors = [
            f"{issue.path} {issue.cause[:240]}"
            for issue in islice(v31.verify(environment), 5)
        ]
        if errors:
            raise XmlExportError("AAS 3.1 verification failed. " + " | ".join(errors))

        restored = model.DictIdentifiableStore()
        attachments = aasx.DictSupplementaryFileContainer()
        with aasx.AASXReader(BytesIO(package), failsafe=False) as reader:
            reader.read_into(restored, attachments)
        if {obj.id for obj in objects} != {obj.id for obj in restored}:
            raise XmlExportError(
                "The AASX reader could not recover all model identifiers."
            )
        required = local_parts(objects)
        if required != local_parts(restored) or required != set(attachments):
            raise XmlExportError(
                "The AASX reader could not recover every file reference."
            )
        for path in required:
            if files.get_sha256(path) != attachments.get_sha256(path) or (
                files.get_content_type(path) != attachments.get_content_type(path)
            ):
                raise XmlExportError(
                    "The XML export changed an attachment or its media type."
                )
    except XmlExportError:
        raise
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
