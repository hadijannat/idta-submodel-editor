# SPDX-License-Identifier: MPL-2.0
"""Keep single, batch and form checks on the same Classic model writer."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.schemas.form_data import ModelFormat
from app.services.classic_model_check import MODEL_ENGINE, PACKAGE_ENGINE

if TYPE_CHECKING:
    from app.services.hydrator import HydratorService

CHECKED_FORMATS = {
    "aasx-xml": PACKAGE_ENGINE,
    "aasx-json-3.1": PACKAGE_ENGINE,
    "json-3.1": MODEL_ENGINE,
}
AASX_FORMATS = ("aasx", "aasx-json-3.1", "aasx-xml")


def render_model(
    hydrator: HydratorService, template: bytes, data: dict, fmt: ModelFormat
) -> bytes:
    if fmt == "json-3.1":
        return hydrator.hydrate_to_json(template, data, verify_json=True).encode(
            "utf-8"
        )
    if fmt == "json":
        return hydrator.hydrate_to_json(template, data).encode("utf-8")
    if fmt == "aasx-xml":
        return hydrator.hydrate_submodel(template, data, write_json=False)
    if fmt == "aasx-json-3.1":
        return hydrator.hydrate_submodel(template, data, verify_json=True)
    if fmt == "aasx":
        return hydrator.hydrate_submodel(template, data)
    raise ValueError("Unsupported model format.")
