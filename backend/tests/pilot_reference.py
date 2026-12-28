# SPDX-License-Identifier: MPL-2.0
"""Only known synthetic pilot deliveries may enter a local receiver trial."""

import json
from pathlib import Path

from app.services.studio.buyer_schema import MAX_REQUEST
from app.services.studio.delivery import review
from app.services.studio.inspection import inspect_receipt
from app.services.studio.safety import MAX_TOTAL, MIB, digest

from . import studio_pilot as pilot


def _read(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The test input exceeds its size limit.")
    return data


def reference(case: pilot.Case, folder: Path | None = None) -> tuple[bytes, bytes]:
    """Bind the product, original order and optional browser ZIP to one public case."""
    if case not in pilot.CASES:
        raise ValueError("Choose a pinned pilot case.")
    pins = json.loads((pilot.FIXTURES / "phase-a/expected.json").read_bytes())[
        case.name
    ]
    body = pilot.build(case) | {"writerProfile": pilot.WRITER}
    report, data = review(body, set())
    order = case.original()
    if (
        not report["ready"]
        or not data
        or digest(order) != pins["order"]
        or digest(data) != pins["product"]
        or len(body["files"]) != pins["files"]
    ):
        raise ValueError("The generated pilot case differs from the reviewed inputs.")
    if folder is not None:
        original = _read(folder / f"{case.name}.request.json", MAX_REQUEST)
        package = _read(folder / f"{case.name}.aasx", MAX_TOTAL)
        if original != order or package != data:
            raise ValueError("Only pinned synthetic downloads may be replayed.")
        archive = _read(folder / f"{case.name}.buyer.zip", MAX_TOTAL + 2 * MIB)
        receipt = inspect_receipt(archive, "zip", original)
        if (
            receipt.get("passed") is not True
            or receipt.get("requestMatch") != "matched"
            or pilot.handoff.unwrap_delivery(archive).product != package
        ):
            raise ValueError(
                "The browser delivery must match its package and original order."
            )
        return package, original
    return data, order
