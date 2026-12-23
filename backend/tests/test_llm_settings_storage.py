"""What nobody saved keeps following the server configuration.

The settings page sends only the value that was changed. A save used to fill
the rest of the file with fixed values, among them the provider "openai".
"""

import json
import os

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.dependencies import get_current_user
from app.main import app
from app.services import settings_service
from app.services.magic_import.llm import factory
from app.services.magic_import.llm.local_provider import LocalProvider

SERVER = {
    "magic_import_llm_provider": "local",
    "magic_import_llm_model": "chosen-model",
    "magic_import_confidence_threshold": 0.95,
    "magic_import_ocr_enabled": False,
}


@pytest.fixture
def server(monkeypatch, tmp_path):
    settings = Settings(
        env="development",
        settings_storage_dir=tmp_path,
        openai_api_key="sk-not-a-real-key",
        **SERVER,
    )
    for module in ("app.services.settings_service", "app.routers.settings"):
        monkeypatch.setattr(f"{module}.get_settings", lambda: settings)
    monkeypatch.setattr(factory, "get_settings", lambda: settings)
    monkeypatch.setattr(LocalProvider, "is_available", lambda self: True)
    return settings


@pytest.fixture
def client(server):
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def in_use(client):
    shown = client.get("/api/settings/llm").json()
    provider = factory.get_provider()
    assert (provider.name, provider.model) == (shown["provider"], shown["model"])
    return {
        "magic_import_llm_provider": shown["provider"],
        "magic_import_llm_model": shown["model"],
        "magic_import_confidence_threshold": shown["confidence_threshold"],
        "magic_import_ocr_enabled": shown["ocr_enabled"],
    }


@pytest.mark.parametrize(
    ("change", "changed"),
    [
        ({"confidence_threshold": 0.7}, {"magic_import_confidence_threshold": 0.7}),
        ({"ocr_enabled": True}, {"magic_import_ocr_enabled": True}),
        ({"model": "other-model"}, {"magic_import_llm_model": "other-model"}),
        ({"provider": "local"}, {}),
    ],
)
def test_a_save_changes_only_what_was_sent(client, change, changed):
    assert in_use(client) == SERVER

    assert client.put("/api/settings/llm", json=change).status_code == 200

    assert in_use(client) == SERVER | changed


def test_selecting_a_provider_keeps_the_other_values(client):
    response = client.post("/api/magic-import/providers/select?provider=local")

    assert response.json()["active_provider"] == "local"
    assert in_use(client) == SERVER


def test_selecting_the_local_ai_never_saves_a_cloud_provider(client, monkeypatch):
    monkeypatch.setattr(LocalProvider, "is_available", lambda self: False)

    response = client.post("/api/magic-import/providers/select?provider=local")

    assert response.json()["success"] is False
    assert response.json()["fallback_reason"] == "Provider local not available"
    assert in_use(client) == SERVER


def test_a_later_change_of_the_server_still_applies(client, server):
    client.put("/api/settings/llm", json={"confidence_threshold": 0.7})

    server.magic_import_llm_model = "newer-model"
    server.magic_import_ocr_enabled = True

    assert in_use(client) == SERVER | {
        "magic_import_llm_model": "newer-model",
        "magic_import_ocr_enabled": True,
        "magic_import_confidence_threshold": 0.7,
    }


def test_a_saved_key_and_provider_stay_saved(client, monkeypatch):
    async def valid(*args, **kwargs):
        return True, "valid"

    monkeypatch.setattr("app.routers.settings._validate_provider_key", valid)
    key = {"provider": "anthropic", "api_key": "not-a-real-key", "model": "their-model"}
    client.put("/api/settings/llm", json=key)
    client.put("/api/settings/llm", json={"confidence_threshold": 0.7})

    assert settings_service.get_decrypted_api_key("anthropic") == "not-a-real-key"
    assert in_use(client) == SERVER | {
        "magic_import_llm_provider": "anthropic",
        "magic_import_llm_model": "their-model",
        "magic_import_confidence_threshold": 0.7,
    }


@pytest.mark.parametrize("content", ["", "{broken", "[]", "{}"])
def test_an_unusable_file_does_not_replace_the_server_values(client, server, content):
    (server.settings_storage_dir / "llm_settings.json").write_text(content)

    assert in_use(client) == SERVER


def test_a_file_from_an_older_version_keeps_its_values(client, server):
    stored = {
        "active_provider": "openai",
        "providers": {},
        "confidence_threshold": 0.8,
        "ocr_enabled": True,
    }
    path = server.settings_storage_dir / "llm_settings.json"
    path.write_text(json.dumps(stored))

    client.put("/api/settings/llm", json={"confidence_threshold": 0.7})

    assert json.loads(path.read_text()) == stored | {"confidence_threshold": 0.7}


@pytest.mark.parametrize("damage", ["no access", "one invalid value"])
def test_a_save_keeps_a_copy_of_a_file_it_cannot_read(client, server, damage):
    """It may hold API keys."""
    settings_service.update_provider_config("anthropic", api_key="not-a-real-key")
    path = server.settings_storage_dir / "llm_settings.json"
    if damage == "no access":
        path.chmod(0)
        if os.access(path, os.R_OK):
            pytest.skip("this user can read every file")
    else:
        stored = json.loads(path.read_text()) | {"confidence_threshold": "high"}
        path.write_text(json.dumps(stored))

    client.put("/api/settings/llm", json={"confidence_threshold": 0.7})

    assert in_use(client) == SERVER | {"magic_import_confidence_threshold": 0.7}
    (copy,) = path.parent.glob("llm_settings.json.damaged-*")
    copy.chmod(0o600)
    assert json.loads(copy.read_text())["providers"]["anthropic"]["api_key_encrypted"]

    # A second damaged file does not replace the first copy.
    path.write_text("{broken")
    client.put("/api/settings/llm", json={"confidence_threshold": 0.7})
    assert len(list(path.parent.glob("llm_settings.json.damaged-*"))) == 2
    assert "anthropic" in copy.read_text()


@pytest.mark.parametrize(
    ("provider", "model"), [("local", "chosen-model"), ("openrouter", "anthropic/claude-sonnet-5.6")]
)
def test_the_page_can_save_a_key_without_a_model(provider, model, client, monkeypatch):
    async def accept(*args, **kwargs):
        return True, "API key is valid"

    monkeypatch.setattr("app.routers.settings._validate_provider_key", accept)
    key = {"provider": provider, "api_key": "not-a-real-key"}

    assert client.put("/api/settings/llm", json=key).json()["model"] == model
    client.put("/api/settings/llm", json={"model": "their-model"})
    assert client.put("/api/settings/llm", json=key).json()["model"] == "their-model"


def test_saving_only_a_key_keeps_the_model(client, server):
    server.magic_import_llm_provider = "anthropic"

    settings_service.update_provider_config("anthropic", api_key="not-a-real-key")

    assert settings_service.get_effective_model("anthropic") == "chosen-model"


@pytest.mark.parametrize("saved", [False, True])
@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("openai", "gpt-5.5"),
        ("anthropic", "claude-sonnet-5-6"),
        ("local", "llama3.1:8b"),
    ],
)
def test_the_openai_preset_is_not_used_for_another_provider(
    client, server, provider, model, saved
):
    """MAGIC_IMPORT_LLM_MODEL has this value when only the provider was set."""
    server.anthropic_api_key = "not-a-real-key"
    server.magic_import_llm_provider = provider
    server.magic_import_llm_model = Settings.model_fields[
        "magic_import_llm_model"
    ].default
    if saved:
        client.put("/api/settings/llm", json={"confidence_threshold": 0.95})

    assert in_use(client)["magic_import_llm_model"] == model


def test_a_failed_save_leaves_the_old_file(client, server, monkeypatch):
    client.put("/api/settings/llm", json={"confidence_threshold": 0.7})
    path = server.settings_storage_dir / "llm_settings.json"
    before = path.read_text()
    assert path.stat().st_mode & 0o777 == 0o600

    def full_disk(*args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", full_disk)
    with pytest.raises(OSError, match="disk full"):
        settings_service.set_active_provider("openai")

    assert path.read_text() == before
    assert [item.name for item in path.parent.glob("*.tmp")] == []
    assert [item.name for item in path.parent.glob(".*.tmp")] == []


@pytest.mark.parametrize(
    ("user", "status"),
    [(None, 401), ({"permissions": []}, 403), ({"permissions": ["admin"]}, 200)],
)
def test_only_an_admin_selects_the_provider_outside_development(
    client, server, user, status
):
    server.env = "production"
    app.dependency_overrides[get_current_user] = lambda: user

    response = client.post("/api/magic-import/providers/select?provider=openai")

    assert response.status_code == status, response.text
    chosen = "openai" if status == 200 else "local"
    assert settings_service.get_effective_provider() == chosen


def test_the_health_check_shows_the_model_in_use(client, server):
    server.magic_import_llm_provider = "anthropic"
    server.magic_import_llm_model = "claude-3-haiku-20240307"

    health = client.post("/api/magic-import/health").json()

    assert (health["llm_provider"], health["llm_model"]) == ("anthropic", "claude-haiku-5-5")
