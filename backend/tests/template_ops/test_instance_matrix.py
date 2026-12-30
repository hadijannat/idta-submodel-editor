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
                    warnings = (
                        [reason or "changed"] if kind == "major" or reason else []
                    )
                    if reason == "orderRelevant":
                        warnings = [
                            "Markings could not be migrated (changed orderRelevant)."
                        ]
                    if (number, old, new) == ("02003", "2.0", "2.0.1"):
                        warnings = [
                            "A selected package has unresolved reader warnings.",
                            "Target validation failed at source.",
                        ]
                    rows.append(
                        {
                            "number": number,
                            "transition": kind,
                            "older": old,
                            "newer": new,
                            "profile": profile,
                            "selectedFiles": 1,
                            "unmapped": ["Markings"]
                            if reason == "orderRelevant"
                            else [],
                            "decision": "review" if warnings else "apply",
                            "warnings": warnings,
                            "exports": {}
                            if warnings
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
        lambda r: r[0].update(transition="major"),
        lambda r: r[0].update(decision="apply"),
        lambda r: r[1]["warnings"].pop(),
        lambda r: r[0]["warnings"].pop(0),
        lambda r: r[1].update(exports=r[4]["exports"]),
        # The first eligible Technical Data pair is 2.0.2 to 2.0.3.
        lambda r: r[4].update(decision="review"),
        lambda r: r[4]["exports"].pop("aasx-xml"),
        lambda r: r[4]["exports"]["aasx"].update(selectedFiles=0),
        lambda r: r[4]["exports"]["aasx"].update(identity=False),
        lambda r: r[4]["exports"]["aasx"].update(differences=["Length"]),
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


@pytest.mark.parametrize("profile", ["required", "expanded"])
@pytest.mark.parametrize("change", ["apply", "another list", "missing path", "export"])
def test_nameplate_markings_need_review_in_both_profiles(profile, change):
    original = report()
    (row,) = (
        item
        for item in original["rows"]
        if item["number"] == "02006"
        and item["older"] == "3.0.2"
        and item["profile"] == profile
    )
    assert row["decision"] == "review"
    check_baseline(original)
    if change == "apply":
        row.update(
            decision="apply", warnings=[], exports=original["rows"][4]["exports"]
        )
    elif change == "another list":
        row.update(warnings=["Other could not be migrated (changed orderRelevant)."])
    elif change == "missing path":
        row.update(unmapped=[])
    else:
        row.update(exports=original["rows"][4]["exports"])
    with pytest.raises(ValueError):
        check_baseline(original)
