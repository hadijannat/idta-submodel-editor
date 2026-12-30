# SPDX-License-Identifier: MPL-2.0
"""Check the real export before allowing a migrated form to replace the editor state."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator
from io import BytesIO
from typing import Any

from basyx.aas import model
from basyx.aas.adapter import aasx

from app.errors import APIError
from app.schemas.form_data import PackageAttachment, SubmodelFormData
from app.services.export_validation import validate_export
from app.services.hydrator import HydratorService
from app.services.instance_identity import KINDS
from app.services.parser import ParserService, schema_for_submission
from app.services.template_ops.form_projection import named_children, row_schema
from app.utils.aasx_reader import SafeAASXReader
from app.utils.description_lines import PreservedDescriptionNotice
from app.utils.exact_numbers import exact_number
from app.utils.xsd_mapping import get_integer_bounds

logger = logging.getLogger(__name__)


def same_value(submitted: Any, parsed: Any, value_type: str | None) -> bool:
    if submitted in ("", None) and parsed in ("", None):
        return True
    # The SDK returns subclasses of str (e.g. AnyURI).
    if isinstance(submitted, str) and isinstance(parsed, str) and submitted == parsed:
        return True
    if type(submitted) is type(parsed) and submitted == parsed:
        return True
    if value_type == "xs:boolean" and isinstance(parsed, bool):
        return str(submitted) in (("true", "1") if parsed else ("false", "0"))
    if value_type in ("xs:decimal", "xs:float", "xs:double") or get_integer_bounds(
        value_type
    ):
        expected = exact_number(submitted)
        return expected is not None and exact_number(parsed) == expected
    return False


def _metadata_issues(values: dict, reopened: dict) -> Iterator[str]:
    aas = reopened.get("aas") or {}
    asset = aas.get("assetInformation") or {}
    for field, expected in values.items():
        if field == "administration" and isinstance(expected, dict):
            for name, value in expected.items():
                if not same_value(value, (reopened.get(field) or {}).get(name), None):
                    yield f"metadata.administration.{name}"
            continue
        if field == "aasId":
            actual = aas.get("id")
        elif field == "globalAssetId":
            actual = asset.get("globalAssetId")
        elif field == "assetKind":
            kind = KINDS.get(expected) if isinstance(expected, str) else None
            if kind is not None and asset.get("assetKind") == kind.name:
                continue
            yield "metadata.assetKind"
            continue
        elif field in ("submodelId", "idShort"):
            actual = reopened.get(field)
            if (
                field == "submodelId"
                and "aasId" in values
                and expected not in (aas.get("submodelRefs") or [])
            ):
                yield "metadata.submodelReference"
        else:
            # Unknown metadata and source-specific approvals always need review.
            yield f"metadata.{field}"
            continue
        if actual != expected:
            yield f"metadata.{field}"


def _retarget(
    paths: dict | None, identities: dict[tuple[str, str], str]
) -> dict | None:
    """Only the typed root key may change when an instance gets fresh IDs."""
    if not paths or not identities:
        return paths
    result = {}
    for name, chain in paths.items():
        if not chain:
            result[name] = chain
            continue
        kind, value = chain[0]
        replacement = identities.get((kind, value))
        result[name] = [(kind, replacement), *chain[1:]] if replacement else chain
    return result


def readback_issues(
    form: dict,
    reopened: dict,
    prefix: str = "",
    *,
    target: dict | None = None,
    identities: dict[tuple[str, str], str] | None = None,
) -> Iterator[str]:
    """The parser returns named arrays. Compare each submitted field and each row."""
    if identities is None:
        identities = {}
        metadata = form.get("metadata") or {}
        if target and metadata.get("submodelId") and target.get("submodelId"):
            identities[("SUBMODEL", target["submodelId"])] = metadata["submodelId"]
        shell = (target or {}).get("aas") or {}
        if shell.get("id") and metadata.get("aasId"):
            identities[("ASSET_ADMINISTRATION_SHELL", shell["id"])] = metadata["aasId"]
    if target is not None and prefix:
        for field in (
            "modelType",
            "valueType",
            "unit",
            "referencePaths",
            "supplementalSemanticIds",
        ):
            expected = target.get(field)
            if field == "referencePaths":
                expected = _retarget(expected, identities)
            if expected != reopened.get(field):
                yield f"{prefix}.{field}"
    if form.get("elements") is not None:
        actual = reopened.get("elements")
        if not isinstance(actual, list):
            yield f"{prefix or 'draft'}.elements"
            return
        expected_children = named_children(target or {})
        by_name = {e["idShort"]: e for e in actual}
        if len(by_name) != len(actual):
            yield f"{prefix or 'draft'}.elements (ambiguous names)"
        for name, child in form["elements"].items():
            path = f"{prefix}.{name}" if prefix else name
            if name not in by_name:
                yield path
            else:
                yield from readback_issues(
                    child,
                    by_name[name],
                    path,
                    target=expected_children.get(name),
                    identities=identities,
                )
    if form.get("items") is not None:
        rows = reopened.get("items")
        if not isinstance(rows, list) or len(form["items"]) != len(rows):
            yield f"{prefix}.items (row count)"
        for i, (row, actual_row) in enumerate(zip(form["items"], rows or [])):
            yield from readback_issues(
                row,
                actual_row,
                f"{prefix}[{i}]",
                target=row_schema(target or {}, i, row),
                identities=identities,
            )

    for key, value in form.items():
        if key in ("elements", "items") or (
            value is None
            and key
            not in (
                "value",
                "min",
                "max",
                "semanticId",
                "semanticIdListElement",
                "valueId",
            )
        ):
            continue
        if key == "metadata" and not prefix:
            yield from _metadata_issues(value, reopened)
            continue
        if key == "sourceItem" and prefix.endswith("]") and target is not None:
            # The input index selected the definition compared above. AASX
            # contains its typed row and values, not the editor's tracking key.
            continue
        if key in ("occurrences", "statements", "annotations") and not value:
            continue
        if (
            key == "value"
            and reopened.get("modelType") == "MultiLanguageProperty"
            and isinstance(value, dict)
        ):
            # The editor renders blank inputs for untranslated languages.
            # A populated language must survive verbatim, including whitespace.
            value = {
                lang: text for lang, text in value.items() if text not in ("", None)
            }
        value_type = (
            reopened.get("valueType") if key in ("value", "min", "max") else None
        )
        if key not in (
            "value",
            "min",
            "max",
            "contentType",
            "valueEncoding",
            "semanticId",
            "semanticIdListElement",
            "valueId",
            "globalAssetId",
            "first",
            "second",
        ) or not same_value(value, reopened.get(key), value_type):
            yield f"{prefix or 'draft'}.{key}"


def has_unresolved_issues(issues: Iterable[str] | None) -> bool:
    """Only trust a preservation notice produced by the in-process reader."""
    return any(
        not isinstance(issue, PreservedDescriptionNotice) for issue in issues or ()
    )


def _files(data: bytes) -> dict[str, tuple[bytes, str]]:
    files = aasx.DictSupplementaryFileContainer()
    with SafeAASXReader(BytesIO(data)) as reader:
        reader.read_into(model.DictObjectStore(), files)
        if reader.incomplete or has_unresolved_issues(reader.read_issues):
            raise ValueError("Incomplete package read")
    return {
        path: (files.get_sha256(path), files.get_content_type(path)) for path in files
    }


def check_export(
    candidate: dict,
    target_schema: dict,
    template: bytes,
    parser: ParserService,
    *,
    source: bytes,
    source_schema: dict,
    attachments: list[PackageAttachment] | None = None,
) -> list[str]:
    """Return blockers without exposing supplier values in errors or reports."""
    try:
        data = SubmodelFormData.model_validate(
            {**candidate, "attachments": attachments or []}
        ).for_hydration()
        if (data.get("metadata") or {}).get("conceptSelections") is not None:
            target_schema = schema_for_submission(parser, template, data)
        validate_export(target_schema, data)
        content = HydratorService().hydrate_submodel(template, data)
        reopened = parser.parse_aasx_to_ui_schema(content)
        issues = [
            f"Export differs at {path}."
            for path in readback_issues(candidate, reopened, target=target_schema)
        ]
        if (
            attachments
            or source_schema.get("supplementaryFiles")
            or target_schema.get("supplementaryFiles")
        ):
            before, after = _files(source), _files(content)
            for item in attachments or ():
                if after.get(item.path) != (
                    bytes.fromhex(item.sha256),
                    item.contentType,
                ):
                    issues.append(
                        "A selected attachment did not survive target export."
                    )
            for name, descriptor in before.items():
                if after.get(name) != descriptor:
                    issues.append(f"Missing or changed supplementary file {name}.")
        if reopened.get("incompleteSource") or has_unresolved_issues(
            reopened.get("readWarnings")
        ):
            issues.append("The exported package has unresolved reader warnings.")
        if target_schema.get("semanticId") != reopened.get("semanticId"):
            issues.append("The exported submodel identity changed.")
        return issues
    except model.AASConstraintViolation as exc:
        return [f"Target export violates AAS constraint {exc.constraint_id}."]
    except APIError as exc:
        fields = [
            e.get("field") or e.get("path")
            for e in (exc.detail or {}).get("errors", [])
        ]
        return [
            f"Target validation failed at {field}." for field in fields if field
        ] or ["The migrated form did not pass target validation."]
    except Exception as exc:
        # A codec or SDK failure must leave the preview and original recoverable.
        logger.warning("Migration export check failed (%s)", type(exc).__name__)
        return ["The migrated form could not be exported and reopened."]
