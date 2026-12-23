# SPDX-License-Identifier: MPL-2.0
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "semantic_import.py"


def test_cli_runs_from_any_dir_without_pythonpath(tmp_path):
    src = tmp_path / "dict.json"
    src.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "canonical_id": "p1",
                        "preferredName": "Length",
                        "synonyms": "len, size",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out" / "index.db"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--input", src.name, "--output", str(out)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    with sqlite3.connect(out) as conn:
        row = conn.execute(
            "SELECT canonical_id, preferred_name_json, synonyms_json "
            "FROM semantic_entries"
        ).fetchone()
    assert row[0] == "p1"
    assert json.loads(row[1]) == {"en": "Length"}
    assert json.loads(row[2]) == ["len", "size"]


def test_cli_uses_shared_validation(tmp_path):
    src = tmp_path / "bad.json"
    src.write_text(json.dumps([{"canonicalId": " p1 "}]), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--input",
            str(src),
            "--output",
            str(tmp_path / "x.db"),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "surrounding whitespace" in proc.stderr
