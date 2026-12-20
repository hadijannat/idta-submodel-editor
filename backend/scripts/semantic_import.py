#!/usr/bin/env python
# SPDX-License-Identifier: MPL-2.0
"""Import semantic dictionary entries into a SQLite FTS index.

Supports JSON and CSV inputs with the following fields:
- canonicalId (required)
- canonicalIri
- kind (property|class|unit|value)
- preferredName (JSON map or string)
- definition (JSON map or string)
- datatypeHint
- unitHint
- synonyms (JSON list or comma-separated string)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if not __package__:  # run as a script: python backend/scripts/semantic_import.py
    _BACKEND_DIR = Path(__file__).resolve().parents[1]
    if str(_BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(_BACKEND_DIR))

from app.services.semantic.dictionary_file import load_entries  # noqa: E402
from app.services.semantic.index_builder import build_index  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build semantic SQLite index")
    parser.add_argument("--input", required=True, help="Path to JSON or CSV file")
    parser.add_argument("--output", required=True, help="Path to SQLite DB")
    parser.add_argument(
        "--provider",
        default="custom",
        help="Provider id metadata stored in index",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_path = Path(args.input)
    output_path = Path(args.output)
    entries = load_entries(input_path)
    build_index(output_path, entries)
    print(f"Built semantic index at {output_path}")


if __name__ == "__main__":
    main()
