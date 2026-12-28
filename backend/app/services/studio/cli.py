# SPDX-License-Identifier: MPL-2.0
"""Offline receipt inspection. Reports contain private buyer data and are unsigned."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def _refuse(code: str, message: str) -> int:
    print(json.dumps({"inspection": "refused", "code": code, "message": message}))
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="idta-smt", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser(
        "inspect", help="Check a delivery against the original buyer request."
    )
    inspect.add_argument("original", type=Path, help="original buyer request JSON")
    inspect.add_argument(
        "product", type=Path, help="AASX, JSON, XML or single-product buyer ZIP"
    )
    quantities = commands.add_parser(
        "check-quantities",
        help="Check exact decimal values and units against a buyer-held agreement.",
    )
    quantities.add_argument("original", type=Path, help="original buyer request JSON")
    quantities.add_argument("product", type=Path, help="single-product AASX buyer ZIP")
    quantities.add_argument(
        "agreement", type=Path, help="buyer-held quantity agreement JSON"
    )
    args = parser.parse_args(argv)
    try:
        # Keep help and a structured refusal available on a broken installation.
        from .verifier import (
            ReleaseMismatch,
            StudioError,
            check_quantity_files,
            inspect_files,
        )

        try:
            if args.command == "check-quantities":
                report = check_quantity_files(
                    args.original, args.product, args.agreement
                )
            else:
                report = inspect_files(args.original, args.product)
        except ReleaseMismatch as exc:
            return _refuse("guide-unavailable", str(exc))
        except StudioError as exc:
            return _refuse("invalid-input", str(exc))
        except OSError:
            return _refuse("file-unavailable", "A required file could not be read.")
    except ImportError as exc:
        if (exc.name or "").split(".")[0] == "basyx":
            return _refuse(
                "reader-unavailable", "The independent BaSyx reader is unavailable."
            )
        return _refuse(
            "dependency-unavailable", "Check the installed verifier dependencies."
        )
    print(json.dumps(report, allow_nan=False, separators=(",", ":")))
    return 0 if report["passed"] else 1
