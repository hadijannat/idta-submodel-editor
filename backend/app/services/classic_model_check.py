# SPDX-License-Identifier: MPL-2.0
"""Compare in-process Classic output with a complete independent AAS 3.1 read."""

from __future__ import annotations

import json
from itertools import islice

import aas_core3_1
from aas_core3_1 import jsonization, types

from app.utils.aas_verification import v31

MODEL_ENGINE = f"aas-core3.1 {aas_core3_1.__version__}"
PACKAGE_ENGINE = f"{MODEL_ENGINE} + BaSyx AASX read-back"


class ModelExportError(ValueError):
    """The selected model check did not establish a lossless, valid export."""


def _unique(items: list[tuple[str, object]]) -> dict:
    record = dict(items)
    if len(record) != len(items):
        raise ModelExportError("Duplicate JSON fields prevent a reliable comparison.")
    return record


def read_document(text: str) -> dict:
    document = json.loads(text, object_pairs_hook=_unique)
    if not isinstance(document, dict):
        raise ModelExportError("Expected a complete AAS environment.")
    return document


def _comparable(document: dict) -> str:
    # IDTA-01001 v3.1.2, HasKind. The BaSyx JSON writer omits this default.
    # No other differences are discarded, including array order and JSON types.
    for submodel in document.get("submodels", []):
        submodel.setdefault("kind", "Instance")
    return json.dumps(document, sort_keys=True, allow_nan=False, separators=(",", ":"))


def check_model(
    environment: types.Environment,
    expected: dict,
    encoding: str,
    *,
    reference_json: str | None = None,
) -> None:
    actual = _comparable(jsonization.to_jsonable(environment))
    if _comparable(expected) != actual or (
        reference_json is not None
        and _comparable(read_document(reference_json)) != actual
    ):
        raise ModelExportError(
            f"The {encoding} read-back differs from the original model. No file was exported."
        )
    errors = list(islice(v31.verify(environment), 5))
    if errors:
        guidance = ""
        if any(
            str(issue.path).endswith(".id_short") and "ID-short" in issue.cause
            for issue in errors
        ):
            guidance = (
                "Check the idShort names against AASd-002, including single letters. "
                "Use a corrected template if source identifiers are affected. "
            )
        details = " | ".join(f"{e.path} {e.cause[:240]}" for e in errors)
        raise ModelExportError("AAS 3.1 verification failed. " + guidance + details)
