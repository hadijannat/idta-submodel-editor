# SPDX-License-Identifier: MPL-2.0
"""Check the service responses for the six narrowly defined pilot controls."""

from __future__ import annotations

import json

import site_records as records
from site_records import counter, digest, require, utc

# The pilot is limited to one required-profile request per guide and encoding.
NAMEPLATE = (
    "02006",
    "4.0",
    "24b42340b56e6cd98967ef10549eaff7c3eb68d38dc6ddf7426954aa0749a222",
)
HANDOVER = (
    "02004@2.0.4",
    "2.0.4",
    "c99862b18780588996525bf7046659203d1400d150c6eaab1a6a58018966185c",
)
TECHNICAL = (
    "02003",
    "2.0.4",
    "674a050af3fe9bf3c5cf811e7981d33fd4587d1fcd80a023e01018062871eae7",
)
GUIDES = {
    "N01": NAMEPLATE,
    "N02": NAMEPLATE,
    "N03": HANDOVER,
    "N04": HANDOVER,
    "N05": TECHNICAL,
    "N06": TECHNICAL,
}
CODES = tuple(f"{case}-{fmt}" for case in GUIDES for fmt in ("JSON", "XML"))
REVIEW_CASES = ("N02", "N03", "N04")


def _same(left, right):
    # JSON booleans must not compare equal to integers.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _error(report, group, path=None, message=None):
    return any(
        item["severity"] == "error"
        and item["group"] == group
        and (path is None or item["path"] == path)
        and (message is None or item["message"].startswith(message))
        for item in report["issues"]
    )


def _review(case, original, attempted, result):
    if (
        result["ready"] is not False
        or result.get("data")
        or result["roundtrip"] is not False
        or not _same(attempted["buyer"], original)
    ):
        return False
    if case == "N02":
        return _error(result, "identity", "asset", "Replace the inherited template ID")
    if case == "N03":
        return _error(result, "files", message="Select the missing file ")
    return result["templates"] == ["02004"] and _error(result, "buyer", HANDOVER[0])


def _report_time(record):
    value = record["checkedAt"]
    require(isinstance(value, str), "Invalid service timestamp.")
    return utc(value[:-6] + "Z" if value.endswith("+00:00") else value)


def _bound(report, row, start, observed):
    return (
        counter(report["studioInspection"]) == 1
        and counter(report["omittedIssues"]) == 0
        and report["input"]["kind"] == "zip"
        and report["input"]["sha256"] == row["inputSha256"]
        and report["original"]["sha256"] == row["originalSha256"]
        and start <= _report_time(report) <= observed
    )


def _quantity(result, row, agreement, start, observed):
    check = result["quantity"]
    inspection = result["inspection"]
    count = counter(check["expected"], 1)
    errors = check["failures"]
    return (
        counter(result["studioQuantityInspection"])
        == counter(check["quantityCheck"])
        == 1
        and result["passed"] is False
        and inspection["passed"] is True
        and inspection["reader"]["status"] == "passed"
        and check["passed"] is False
        and check["requestSha256"]
        == agreement["requestSha256"]
        == row["originalSha256"]
        and check["agreementSha256"] == row["agreementSha256"]
        and check["inputSha256"] == row["inputSha256"]
        and check["productSha256"] == digest(inspection["sha256"])
        and start <= _report_time(check) <= observed
        and counter(agreement["quantityAgreement"]) == 1
        and isinstance(agreement["quantities"], list)
        and count == len(agreement["quantities"])
        and isinstance(errors, list)
        and len(errors) == 1
        and counter(errors[0]["index"]) < count
        and errors[0]["reason"] == "unit-mismatch"
    )


def _restored(failed, recovered, row, start, observed):
    return (
        _bound(recovered, row, start, observed)
        and _report_time(recovered) >= utc(row["observedUTC"])
        and recovered["format"] == failed["format"]
        and _same(recovered["templateSources"], failed["templateSources"])
        and recovered["sha256"] == digest(failed["sha256"])
        and recovered["passed"] is True
        and recovered["requestMatch"] == "matched"
        and _same(recovered["enclosed"], failed["enclosed"])
        and recovered["reader"]["status"] == "passed"
        and not any(i["severity"] == "error" for i in recovered["issues"])
    )


def expected(code, row, files, start, *, result):
    """Return a conflict for a different control, reason, acceptance or recovery."""
    case, enc = code.split("-")
    original = records._load(files["original"])
    (guide,) = original["guides"]
    report = result["inspection"] if case == "N05" else result
    (requirement,) = report["requirements"]
    (source,) = report["templateSources"]
    if not (
        original["format"] == report["format"] == "aasx-" + enc.lower()
        and (guide["guide"], guide["version"], guide["releaseHash"]) == GUIDES[case]
        and source["number"] == guide["guide"].split("@")[0]
        and source["version"] == ("2.0.3" if case == "N04" else guide["version"])
        and requirement["guide"] == guide["guide"]
        and counter(requirement["matches"]) == (0 if case == "N04" else 1)
    ):
        return False
    if case in REVIEW_CASES:
        if (
            "reviewInputSha256" in report
            and report["reviewInputSha256"] != row["inputSha256"]
        ):
            return False
        return _review(case, original, records._load(files["input"]), report)
    observed = utc(row["observedUTC"])
    if not _bound(report, row, start, observed):
        return False
    if case == "N01":
        return (
            report["passed"] is False
            and report["requestMatch"] == "different"
            and isinstance(report["enclosed"], dict)
            and report["enclosed"].get("format") == original["format"]
            and report["enclosed"].get("guides")
            and not _same(report["enclosed"], original)
            and _error(report, "buyer", "request")
        )
    if report["requestMatch"] != "matched" or not _same(report["enclosed"], original):
        return False
    if case == "N05":
        return _quantity(
            result, row, records._load(files["agreement"]), start, observed
        )
    if not (
        isinstance(original["require"], list)
        and "reader" in original["require"]
        and report["passed"] is False
        and report["reader"]["status"] == "unreadable"
        and report["reader"]["reason"] == "ReaderUnavailable"
        and _error(report, "buyer", "reader")
    ):
        return False
    # A missing recovery remains incomplete in the caller, even after a correct refusal.
    return "restored" not in files or _restored(
        report, records._load(files["restored"]), row, start, utc(row["restoredUTC"])
    )
