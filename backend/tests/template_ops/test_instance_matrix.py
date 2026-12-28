# SPDX-License-Identifier: MPL-2.0
"""A dropped case, changed interpretation or missing verifier must fail CI."""

from itertools import pairwise

import pytest

from scripts.audit_instance_migrations import (
    FORMATS,
    MAJOR,
    PATCH,
    PROFILES,
    REVIEW,
    check_baseline,
)


def report():
    rows = []
    for kind, group in (("patch", PATCH), ("major", MAJOR)):
        for number, versions in group.items():
            for old, new in pairwise(versions):
                for profile in PROFILES:
                    reason = REVIEW.get((number, old, new, profile))
                    review = kind == "major" or reason
                    rows.append(
                        {
                            "number": number,
                            "transition": kind,
                            "older": old,
                            "newer": new,
                            "profile": profile,
                            "selectedFiles": 1,
                            "decision": "review" if review else "apply",
                            "warnings": [reason or "changed"] if review else [],
                            "exports": {}
                            if review
                            else {
                                fmt: {
                                    "http": 200,
                                    "identity": True,
                                    "selectedFiles": 1,
                                    "differences": [],
                                }
                                for fmt in FORMATS
                            },
                        }
                    )
    assert len(rows) == 26
    return {"rows": rows}


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.pop(),
        lambda r: r.append(r[0]),
        lambda r: r[0].update(newer="invented"),
        lambda r: r[0].update(decision="review"),
        lambda r: r[0].update(transition="major"),
        lambda r: r[0]["exports"].pop("aasx-xml"),
        lambda r: r[0]["exports"]["aasx"].update(selectedFiles=0),
        lambda r: r[0]["exports"]["aasx"].update(identity=False),
        lambda r: r[0]["exports"]["aasx"].update(differences=["Length"]),
        lambda r: r[2].update(warnings=["different reason"]),
        lambda r: r[-1].update(decision="apply"),
    ],
)
def test_requires_every_pinned_disposition(change):
    original = report()
    check_baseline(original)
    change(original["rows"])
    with pytest.raises(ValueError):
        check_baseline(original)
