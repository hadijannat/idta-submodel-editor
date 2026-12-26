# SPDX-License-Identifier: MPL-2.0
"""Record the buyer result for one synthetic first-use task without personal data."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

ORDER = Path(__file__).with_name("p402.request.json")
REQUEST = "c6f7dcd9c1cc178be94069bafeb30a9571c29834181ffde857b737c3feb83523"
PRODUCT = "2ff987490f5787052135debddcaaeaf34c30e048fd4e6bfe882e9891039da0f4"
LIMIT = 22 * 1024 * 1024


def digest(path: Path) -> str:
    if not path.is_file() or not 0 < path.stat().st_size <= LIMIT:
        raise ValueError("Provide a non-empty local file of at most 22 MiB.")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def classify(result: dict, delivery: str) -> dict:
    """Bind the saved result to the original, the ZIP and this exercise only."""
    product = result["sha256"]
    reader = result["reader"]
    if (
        result["passed"] is not True
        or result["requestMatch"] != "matched"
        or result["original"]["sha256"] != REQUEST
        or result["buyerSha256"] != REQUEST
        or result["input"]["kind"] != "zip"
        or result["input"]["sha256"] != delivery
        or not re.fullmatch(r"[a-f0-9]{64}", delivery)
        or not re.fullmatch(r"[a-f0-9]{64}", product)
        or result["target"] != "3.1"
        or result["format"] != "aasx-json"
        or reader["status"] != "passed"
        or reader["modelMatches"] is not True
        or reader["identifiersMatch"] is not True
        or reader["attachmentsMatch"] is not True
        or reader["attachments"] != 2
        or len(result["parts"]) != 2
    ):
        raise ValueError("Incomplete or inconsistent buyer result.")
    return {
        "exercise": "P-402-first-use-v1",
        "request": REQUEST,
        "delivery": delivery,
        "product": product,
        "outcome": "reference-match" if product == PRODUCT else "review-difference",
    }


def check(buyer_python: Path, delivery: Path) -> dict:
    if digest(ORDER) != REQUEST:
        raise ValueError("Restore the original first-use request.")
    before = digest(delivery)
    # Use a separate, verified wheel installation. Do not read the user's
    # environment or source checkout as an alternate module search path.
    response = subprocess.run(
        [
            str(buyer_python.absolute()),
            "-I",
            "-m",
            "idta_smt",
            "inspect",
            str(ORDER),
            str(delivery.absolute()),
        ],
        check=False,
        capture_output=True,
        timeout=120,
    )
    if response.returncode not in (0, 1):
        raise RuntimeError(
            "The buyer could not complete inspection. Check the original and the verifier."
        )
    if before != digest(delivery) or digest(ORDER) != REQUEST:
        raise ValueError("The ZIP or order changed during inspection.")
    result = json.loads(response.stdout)
    if response.returncode == 1 and result.get("passed") is False:
        return {
            "exercise": "P-402-first-use-v1",
            "request": REQUEST,
            "delivery": before,
            "product": None,
            "outcome": "buyer-rejected",
        }
    if response.returncode:
        raise ValueError("Inconsistent inspection exit status.")
    return classify(result, before)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--buyer-python", required=True, type=Path)
    parser.add_argument("--delivery", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new report path.")
    try:
        record = check(args.buyer_python, args.delivery)
    except (
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
    ):
        raise SystemExit(
            "No usable result. Check the local verifier, original and input files."
        ) from None
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(record, file, indent=2)
        file.write("\n")
    print(record["outcome"])
    if record["outcome"] != "reference-match":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
