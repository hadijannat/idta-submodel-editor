"""The offline, public release index must describe the installed templates."""

import csv
import json
import re
from collections import Counter
from html import escape
from urllib.parse import unquote

import pytest

from app.services.studio.models import RESOURCES
from scripts import build_studio_reference as reference


def test_published_reference_is_current_and_links_each_release():
    text = reference.TARGET.read_text(encoding="utf-8")
    assert text == reference.render(), "Run python -m scripts.build_studio_reference"
    snapshot = json.loads((RESOURCES / "idta-catalogue.json").read_bytes())
    published = [e for e in snapshot["entries"] if e["status"] == "published"]
    rows = [line.split(" | ") for line in text.splitlines() if line.startswith("| 02")]
    assert len(rows) == len(published) == 75
    for entry, row in zip(published, rows, strict=True):
        release = entry["releases"][0]
        assert row[0] == "| " + entry["number"]
        pdf, title = row[1].rsplit(' "', 1)
        assert unquote(pdf).endswith(f"/blob/{snapshot['commit']}/{release['pdf']}")
        assert title == escape(entry["title"]).replace("|", "&#124;") + '")'
        assert row[2].startswith(f"[{release['version']}](")
        assert unquote(row[2]).endswith(
            f"/tree/{snapshot['commit']}/{release['path']})"
        )
    assert Counter(row[3] for row in rows) == {"Opens": 74, "Blocked": 1}
    assert [row[0] for row in rows if row[3] == "Blocked"] == ["| 02035-6"]
    assert Counter(row[4] for row in rows) == {"Passed": 46, "Check": 29}
    assert Counter(row[5].removesuffix(" |") for row in rows) == {
        "Passed": 21,
        "Blocked": 39,
        "N/A": 15,
    }
    # Neither source can be exported faithfully, so buyer review cannot start.
    assert {
        row[0]: row[3:] for row in rows if row[0] in {"| 02035-5", "| 02035-6"}
    } == {
        "| 02035-5": ["Opens", "Check", "N/A |"],
        "| 02035-6": ["Blocked", "Check", "N/A |"],
    }
    readme = (reference.TARGET.parents[2] / "README.md").read_text(encoding="utf-8")
    classic = sum(row[4] == "Passed" for row in rows)
    assert f"**{classic}** passed the classic editor checks" in readme
    assert {row[0] for row in rows if row[0] in {"| 02062", "| 02076"} and row[4] == "Passed"} == {
        "| 02062", "| 02076"
    }
    passed = sum(row[5] == "Passed |" for row in rows)
    assert f"**{passed}** passed a separate buyer ZIP test" in readme
    feature = (reference.TARGET.parents[1] / "features/supplier-studio.md").read_text(
        encoding="utf-8"
    )
    common = sum(row[3:] == ["Opens", "Passed", "Passed |"] for row in rows)
    assert f"{classic} passed the combined classic checks" in feature
    assert f"{passed} could be delivered and reopened" in feature
    assert f"intersection contains {common} published lines" in feature


def test_guide_reproduction_checks_missing_and_stale_files(tmp_path, monkeypatch):
    target = tmp_path / "guide-index.md"
    monkeypatch.setattr(reference, "TARGET", target)
    monkeypatch.setattr("sys.argv", ["build_studio_reference", "--check"])
    with pytest.raises(SystemExit, match="update the guide index"):
        reference.main()
    assert not target.exists()
    target.write_text("obsolete", encoding="utf-8")
    with pytest.raises(SystemExit, match="update the guide index"):
        reference.main()
    assert target.read_text(encoding="utf-8") == "obsolete"
    monkeypatch.setattr("sys.argv", ["build_studio_reference"])
    reference.main()
    assert target.read_text(encoding="utf-8") == reference.render()


def test_receiver_snapshot_agrees_with_published_counts():
    # Historical observations, independent of later catalogue additions.
    path = reference.TARGET.with_name("studio-receivers-2026-12-15.csv")
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len({row["aasx_sha256"] for row in rows}) == 146
    assert all(re.fullmatch(r"[a-f0-9]{64}", row["aasx_sha256"]) for row in rows)
    assert Counter(row["basyx_python"] for row in rows) == {
        "passed": 124,
        "different": 22,
    }
    by_format = {
        fmt: [row for row in rows if row["format"] == fmt] for fmt in ("json", "xml")
    }
    assert {row["case"] for row in by_format["json"]} == {
        row["case"] for row in by_format["xml"]
    }
    for fmt, samples in by_format.items():
        assert len(samples) == len({row["case"] for row in samples}) == 73
        assert sum(int(row["records"]) for row in samples) == 4392
        for row in samples:
            assert row["java_upload"] == "Accepted"
            assert row["java_found"] == row["records"]
            for prefix in ("java", "demo"):
                found = int(row[f"{prefix}_found"])
                exact = int(row[f"{prefix}_exact"])
                assert 0 <= exact <= found <= int(row["records"])
                assert (row[f"{prefix}_result"] == "Exact") == (
                    exact == int(row["records"])
                )
        expected = 47 if fmt == "json" else 11
        assert sum(row["java_result"] == "Exact" for row in samples) == expected
    assert all(
        row["demo_result"] == "Skipped" and row["demo_found"] == "0"
        for row in by_format["json"]
    )
    assert {
        row["case"]: row["demo_result"]
        for row in by_format["xml"]
        if row["demo_result"] != "Different"
    } == {"02021@1.0.3": "Shared control ID", "02060@1.0.2": "Read error"}
