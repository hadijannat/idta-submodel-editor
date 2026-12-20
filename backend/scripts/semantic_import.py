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
import json
import sqlite3
import sys
from pathlib import Path

if not __package__:  # run as a script: python backend/scripts/semantic_import.py
    _BACKEND_DIR = Path(__file__).resolve().parents[1]
    if str(_BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(_BACKEND_DIR))

from app.services.semantic.dictionary_file import load_entries, validate_entries  # noqa: E402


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


def build_index(output: Path, entries: list[dict]) -> None:
    import os
    import tempfile

    entries = validate_entries(entries)

    def _dump(value):
        return None if value is None else json.dumps(value, ensure_ascii=False)

    def _plain(values) -> str | None:
        parts = [v for v in values if v]
        return "\n".join(parts) if parts else None

    rows = []
    for e in entries:
        pref, defn, syns = e["preferredName"], e["definition"], e["synonyms"]
        rows.append(
            (
                (
                    e["canonicalId"],
                    e["canonicalIri"],
                    e["kind"],
                    _dump(pref),
                    _dump(defn),
                    e["datatypeHint"],
                    e["unitHint"],
                    _dump(syns),
                ),
                (
                    e["canonicalId"],
                    e["canonicalIri"],
                    _plain((pref or {}).values()),
                    _plain((defn or {}).values()),
                    _plain(syns or []),
                ),
            )
        )

    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(
        dir=output.parent, prefix=output.name + ".", suffix=".tmp", delete=False
    )
    tmp_path = Path(tmp.name)
    tmp.close()
    try:
        conn = sqlite3.connect(tmp_path)
        try:
            with conn:
                conn.execute(
                    "CREATE TABLE semantic_entries ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    "canonical_id TEXT UNIQUE NOT NULL,"
                    "canonical_iri TEXT,"
                    "kind TEXT,"
                    "preferred_name_json TEXT,"
                    "definition_json TEXT,"
                    "datatype_hint TEXT,"
                    "unit_hint TEXT,"
                    "synonyms_json TEXT"
                    ")"
                )
                conn.execute(
                    "CREATE VIRTUAL TABLE semantic_fts USING fts5("
                    "canonical_id, canonical_iri, preferred, definition, synonyms"
                    ")"
                )
                for entry_row, fts_row in rows:
                    cur = conn.execute(
                        "INSERT INTO semantic_entries (canonical_id, canonical_iri, kind, "
                        "preferred_name_json, definition_json, datatype_hint, unit_hint, "
                        "synonyms_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        entry_row,
                    )
                    conn.execute(
                        "INSERT INTO semantic_fts (rowid, canonical_id, canonical_iri, "
                        "preferred, definition, synonyms) VALUES (?, ?, ?, ?, ?, ?)",
                        (cur.lastrowid, *fts_row),
                    )
        finally:
            conn.close()
        if os.name == "posix":
            import stat as _stat

            try:
                st = os.stat(output, follow_symlinks=False)
            except FileNotFoundError:
                os.chmod(tmp_path, 0o600)  # first creation: explicit private mode
            else:
                if _stat.S_ISLNK(st.st_mode) or not _stat.S_ISREG(st.st_mode):
                    raise ValueError(f"Refusing to replace non-regular file: {output}")
                os.chown(tmp_path, st.st_uid, st.st_gid)
                os.chmod(tmp_path, _stat.S_IMODE(st.st_mode) & 0o666)
        os.replace(tmp_path, output)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def main() -> None:
    args = parse_args()
    input_path = Path(args.input)
    output_path = Path(args.output)
    entries = load_entries(input_path)
    build_index(output_path, entries)
    print(f"Built semantic index at {output_path}")


if __name__ == "__main__":
    main()
