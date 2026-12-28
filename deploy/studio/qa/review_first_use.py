# SPDX-License-Identifier: MPL-2.0
"""Recheck a pinned P-402 worksheet and all handoffs. Never authorise a release."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

# With -I, allow only the reviewed scorer next to this file beyond the stdlib.
if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import first_use

SHA = re.compile(r"[a-f0-9]{64}")
CODE = re.compile(r"(?:[a-zA-Z0-9][a-zA-Z0-9._/-]{0,62})?")
LANGUAGES = ("en", "de")
SLOTS = range(1, 11)
OLD = "studio-P402-study-v1"
CURRENT = "studio-P402-study-v2"


def require(condition):
    if not condition:
        raise ValueError("Incomplete or inconsistent first-use evidence.")


def read(path: Path, limit: int) -> bytes:
    require(not path.is_symlink())
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit)
        data = file.read(limit + 1)
        require(len(data) == info.st_size)
        return data


def unique(entries):
    data = {}
    for key, value in entries:
        require(key not in data)
        data[key] = value
    return data


def worksheet(data: bytes, image: str) -> tuple[dict, list, str]:
    record = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    require(
        isinstance(record, dict) and set(record) == {"version", "fields", "receipts"}
    )
    version, fields, receipts = record["version"], record["fields"], record["receipts"]
    require(version in (OLD, CURRENT) and isinstance(fields, dict))
    require(isinstance(receipts, list) and len(receipts) == len(SLOTS))
    require(
        SHA.fullmatch(image.removeprefix("sha256:")) and image.startswith("sha256:")
    )
    require(fields["digest"] in (image, image[7:]) and type(fields["start"]) is bool)
    expected = {"start", "digest"}

    def text(key, allowed=CODE):
        expected.add(key)
        value = fields[key]
        require(isinstance(value, str))
        if isinstance(allowed, tuple):
            require(value in allowed)
        else:
            require(allowed.fullmatch(value))

    for key in ("study", "moderator", "inspector"):
        text(key)
    if version == CURRENT:
        text("repeatReview")
    for language in LANGUAGES:
        for task in range(4):
            text(f"{language}{task}ref")
            for mode in range(3):
                text(f"{language}{task}m{mode}", ("", "pass", "fail", "pending"))
    for number, item in zip(SLOTS, receipts, strict=True):
        prefix = f"s{number:02}"
        text(prefix + "lang", ("", *LANGUAGES))
        text(prefix + "out", ("", "solo", "help", "stop"))
        text(prefix + "sec", re.compile(r"(?:[1-9][0-9]{0,5})?"))
        text(prefix + "ref")
        text(prefix + "block", ("", "yes", "no"))
        text(prefix + "dec", ("", "equivalent", "different"))
        text(prefix + "adj")
        if item is not None:
            require(isinstance(item, dict) and fields[prefix + "out"] != "stop")
            require(
                set(item) == {"exercise", "request", "delivery", "outcome", "product"}
            )
            require(
                item["exercise"] == "P-402-first-use-v1"
                and item["request"] == first_use.REQUEST
            )
            require(
                isinstance(item["delivery"], str) and SHA.fullmatch(item["delivery"])
            )
            product = item["product"]
            if product is None:
                require(item["outcome"] == "buyer-rejected")
            else:
                require(isinstance(product, str) and SHA.fullmatch(product))
                kind = (
                    "reference-match"
                    if product == first_use.PRODUCT
                    else "review-difference"
                )
                require(item["outcome"] == kind)
        if item is None or item["outcome"] != "review-difference":
            require(not fields[prefix + "dec"] and not fields[prefix + "adj"])
    require(set(fields) == expected)
    if fields.get("repeatReview"):
        deliveries = [item["delivery"] for item in receipts if item is not None]
        require(len(deliveries) > len(set(deliveries)))
    return fields, receipts, version


def verify_files(folder: Path, python: Path, receipts: list) -> None:
    require(folder.is_dir() and not folder.is_symlink())
    entries = {
        f"{n:02}.buyer.zip": item
        for n, item in zip(SLOTS, receipts, strict=True)
        if item is not None
    }
    require({p.name for p in folder.iterdir()} == set(entries))
    # Take a bounded private snapshot. The worksheet cannot provide a path or
    # select the Python installation. Never execute a verifier from the delivery.
    with tempfile.TemporaryDirectory() as temp:
        for name, item in entries.items():
            source = folder / name
            copy = Path(temp) / name
            content = read(source, first_use.LIMIT)
            require(hashlib.sha256(content).hexdigest() == item["delivery"])
            copy.write_bytes(content)
            require(first_use.check(python, copy) == item)
            copy.unlink()
    require({p.name for p in folder.iterdir()} == set(entries))
    for name, item in entries.items():
        require(
            hashlib.sha256(read(folder / name, first_use.LIMIT)).hexdigest()
            == item["delivery"]
        )


def score(fields: dict, receipts: list) -> dict:
    by_language = {lang: {"observations": 0, "unaidedValid": 0} for lang in LANGUAGES}
    passed = barriers = 0
    for language in LANGUAGES:
        for task in range(4):
            name = f"{language}{task}"
            for mode in range(3):
                mark = fields[f"{name}m{mode}"]
                passed += int(mark == "pass" and bool(fields[name + "ref"]))
                barriers += int(mark == "fail")
    refs, deliveries = [], []
    for n, item in zip(SLOTS, receipts, strict=True):
        key = f"s{n:02}"
        barriers += int(fields[key + "block"] == "yes")
        if item is not None:
            deliveries.append(item["delivery"])
        ref = fields[key + "ref"]
        if ref:
            refs.append(ref.casefold())
        if not all(
            fields[key + suffix] for suffix in ("lang", "out", "sec", "ref", "block")
        ):
            continue
        outcome = fields[key + "out"]
        if outcome != "stop" and item is None:
            continue
        if (
            item
            and item["outcome"] == "review-difference"
            and not (fields[key + "dec"] and fields[key + "adj"])
        ):
            continue
        counts = by_language[fields[key + "lang"]]
        counts["observations"] += 1
        if outcome == "solo" and (
            item["outcome"] == "reference-match" or fields[key + "dec"] == "equivalent"
        ):
            counts["unaidedValid"] += 1

    total = sum(v["observations"] for v in by_language.values())
    valid = sum(v["unaidedValid"] for v in by_language.values())
    repeats = len(deliveries) - len(set(deliveries))
    checks = {
        "registrationRecorded": all(
            fields[k] for k in ("study", "moderator", "inspector", "start")
        ),
        "distinctObservationCodes": len(refs) == len(set(refs)),
        "allFirstAttempts": total == len(SLOTS),
        "bothLanguages": all(x["observations"] for x in by_language.values()),
        "unaidedTarget": valid >= 8,
        "allAccessibilityChecks": passed == 24,
        "noBlockingIssues": barriers == 0,
        "repeatReviewRecorded": not repeats or bool(fields.get("repeatReview")),
    }
    decision = "review" if all(checks.values()) else "hold"
    if barriers or (total == len(SLOTS) and valid < 8):
        decision = "stop"
    return {
        "decision": decision,
        "humanReviewRequired": True,
        "observations": total,
        "unaidedValid": valid,
        "accessibilityPassed": passed,
        "blockingIssues": barriers,
        "verifiedReceipts": len(deliveries),
        "repeatCount": repeats,
        "languages": by_language,
        "checks": checks,
    }


def review(args) -> dict:
    data = read(args.study, 80000)
    require(hashlib.sha256(data).hexdigest() == args.study_sha256)
    fields, receipts, version = worksheet(data, args.image)
    verify_files(args.deliveries, args.buyer_python, receipts)
    require(read(args.study, 80000) == data)
    return {
        "version": version,
        "studySha256": args.study_sha256,
        "image": args.image,
        "synthetic": args.synthetic,
        **score(fields, receipts),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument(
        "--study-sha256",
        required=True,
        help="Independent digest of the saved worksheet.",
    )
    parser.add_argument(
        "--image",
        required=True,
        help="Expected sha256: ID from the trial installation.",
    )
    parser.add_argument(
        "--deliveries",
        type=Path,
        required=True,
        help="Dedicated folder of first attempts.",
    )
    parser.add_argument(
        "--buyer-python",
        type=Path,
        required=True,
        help="Interpreter of a separately verified installation.",
    )
    parser.add_argument(
        "--synthetic",
        action="store_true",
        help="Mark a rehearsal with no participants.",
    )
    args = parser.parse_args(argv)
    try:
        result = review(args)
    except (
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
    ):
        print(
            "Study review refused. Check the trusted inputs, ZIP set and buyer installation.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["decision"] == "review" else 1


if __name__ == "__main__":
    raise SystemExit(main())
