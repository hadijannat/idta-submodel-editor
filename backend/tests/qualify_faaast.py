# SPDX-License-Identifier: MPL-2.0
"""Opt-in FA³ST Service 2.0.0 AASX startup import, one fresh instance per case."""

import json
import os
from pathlib import Path

import pytest
from app.services.studio.safety import digest

from . import faaast_lab as lab
from . import studio_pilot as pilot
from .pilot_reference import reference

pytestmark = pytest.mark.skipif(
    os.environ.get("STUDIO_TEST_LOCAL_FAAAST") != "1",
    reason="Set STUDIO_TEST_LOCAL_FAAAST=1 for the isolated FA³ST lab.",
)


@pytest.mark.parametrize("case", pilot.CASES, ids=lambda c: c.name)
def test_pilot(case, record_property):
    downloads = os.environ.get("STUDIO_TEST_PILOT_DOWNLOADS")
    data, order = reference(case, Path(downloads) if downloads else None)
    image = os.environ.get("STUDIO_TEST_VERIFIER_IMAGE", "")
    result = lab.exercise(image, data, order)
    report = result["report"]
    assert report["passed"] and report["restoredExact"]
    assert report["referenceSha256"] == digest(data) == report["rebuiltSha256"]
    assert report["orderSha256"] == digest(order)
    assert (
        report["records"]
        == report["restoredExactRecords"]
        == sum(result["inventory"].values())
    )
    assert report["movedFiles"] == report["restoredQualifierDefaults"] == 0
    # Freeze the largest observed adjustment, allowing improved preservation.
    # Only the single submodel record may need its named children realigned.
    limits = {"P03": 1, "P04": 2, "P07": 1, "P08": 1, "P11": 2, "P12": 4}
    assert report["alignedNamedArrays"] <= limits.get(case.name, 0)
    changed = report["records"] - report["rawExactRecords"]
    assert changed == int(report["alignedNamedArrays"] > 0)
    assert report["rawExact"] is (changed == 0)
    result.update(
        image=lab.IMAGE,
        verifier=image,
        case=case.name,
        browserDownload=bool(downloads),
        method="startup",
        extent="withBlobValue",
    )
    record_property("trial", json.dumps(result, sort_keys=True))
