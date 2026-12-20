# SPDX-License-Identifier: MPL-2.0
import json

import pytest

from app.services.semantic.offline_provider import OfflineSemanticProvider

DEMO = [
    {
        "canonicalId": "urn:demo:torque",
        "kind": "property",
        "preferredName": {"en": "Torque"},
        "definition": {"en": "Fictional demo entry."},
        "synonyms": ["turning moment (demo)"],
    }
]


def _make(path, enabled=True):
    return OfflineSemanticProvider(
        provider_id="demo", label="Demo (fictional)", data_path=path, enabled=enabled
    )


@pytest.mark.asyncio
async def test_offline_provider_search_and_resolve(tmp_path):
    path = tmp_path / "demo.json"
    path.write_text(json.dumps(DEMO), encoding="utf-8")
    provider = _make(path)
    assert provider.status() == ("ready", None)

    results, total = await provider.search("Torque", "property", "en", 10, 0)
    assert total >= 1
    assert results[0].preferredName == "Torque"

    entry = await provider.resolve("urn:demo:torque", "en")
    assert entry is not None
    assert entry.preferredName == "Torque"


def test_offline_provider_missing_file_is_error(tmp_path):
    path = tmp_path / "missing.json"
    state, reason = _make(path).status()
    assert state == "error"
    assert reason and str(tmp_path) not in reason


def test_offline_provider_invalid_file_is_error(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    state, reason = _make(path).status()
    assert state == "error"
    assert reason and str(tmp_path) not in reason


def test_offline_provider_disabled(tmp_path):
    state, _ = _make(tmp_path / "missing.json", enabled=False).status()
    assert state == "disabled"
