# SPDX-License-Identifier: MPL-2.0
"""Build a private SQLite dictionary and replace a validated index atomically."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.services.semantic.dictionary_file import validate_entries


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
