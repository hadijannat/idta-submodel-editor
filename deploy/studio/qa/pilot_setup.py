# SPDX-License-Identifier: MPL-2.0
"""Compare a partner's agreed setup with a workbook, before checking any orders."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import file_receipt
import pilot_matrix
import site_records

SCOPE = tuple(pilot_matrix.SCOPE.split())


def compare(agreed, workbook):
    """Reuse the workbook parser. The reference contains only the scope fields."""
    reference = pilot_matrix._workbook(agreed)
    current = pilot_matrix._workbook(workbook)
    site_records.require(
        all(bool(value) == (key in SCOPE) for key, value in reference.items()),
        "The reference needs eight setup values and no observations.",
    )
    missing = [key for key in SCOPE if not current[key]]
    conflicts = [
        key for key in SCOPE if current[key] and current[key] != reference[key]
    ]
    return {
        "status": "conflict" if conflicts else "incomplete" if missing else "aligned",
        "matchingFields": len(SCOPE) - len(missing) - len(conflicts),
        "missing": missing,
        "conflicts": conflicts,
        "observationsPresent": any(v for k, v in current.items() if k not in SCOPE),
        "ordersAuthorised": False,
        "siteAccepted": False,
        "releaseApproved": False,
        "scope": (
            "Setup references only. Verify approval, data rights, the installation and "
            "receiver independently. The contents of observations receive no credit."
        ),
    }


def _read(path, pin):
    raw = file_receipt.bound(path, 300_000, site_records.digest(pin))
    return site_records._load(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("--agreed", "--workbook"):
        parser.add_argument(name, nargs=2, metavar=("FILE", "SHA256"), required=True)
    args = parser.parse_args()
    source, expected = args.agreed
    current, observed = args.workbook
    try:
        site_records.require(
            not Path(source).samefile(current), "Supply independently retained inputs."
        )
        result = compare(_read(Path(source), expected), _read(Path(current), observed))
        result.update(agreedSha256=expected, workbookSha256=observed)
    except (OSError, ValueError, TypeError, RecursionError, OverflowError):
        result = {
            "status": "invalid",
            "reason": (
                "Check the separate files, digest pins and workbook revision. "
                "The agreed copy must contain all eight setup values and no observations."
            ),
        }
    print(json.dumps(result, sort_keys=True))
    return {"aligned": 0, "conflict": 1, "incomplete": 1, "invalid": 2}[
        result["status"]
    ]


if __name__ == "__main__":
    raise SystemExit(main())
