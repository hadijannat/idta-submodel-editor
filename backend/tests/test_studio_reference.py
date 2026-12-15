"""The offline, public release index must describe the installed templates."""

import json
from collections import Counter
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
        assert unquote(row[1]).endswith(f"/blob/{snapshot['commit']}/{release['pdf']})")
        assert row[2].startswith(f"[{release['version']}](")
        assert unquote(row[2]).endswith(
            f"/tree/{snapshot['commit']}/{release['path']})"
        )
    assert Counter(row[3] for row in rows) == {"Opens": 74, "Blocked": 1}
    assert [row[0] for row in rows if row[3] == "Blocked"] == ["| 02035-6"]
    assert Counter(row[4] for row in rows) == {"Passed": 61, "Check": 14}
    assert Counter(row[5].removesuffix(" |") for row in rows) == {
        "Passed": 19,
        "Blocked": 52,
        "N/A": 4,
    }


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
