"""
The stored Dataspace Publishing switch reaches a running backend.

The switch is stored by whichever process handles the request, in a settings
folder that all backend processes share. These tests store it from a second
process and check that a backend that was already running follows it, in both
directions, without a restart.
"""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_application
from app.routers import dataspace as dataspace_router
from app.services import settings_service
from app.services.settings_service import FeatureFlags
from app.services.tools.context import ToolContext
from app.services.tools.registry import ToolRegistry

BACKEND_ROOT = Path(__file__).resolve().parents[1]

# Every module that resolves settings on a request the switch decides.
SETTINGS_READERS = (
    "app.main.get_settings",
    "app.routers.dataspace.get_settings",
    "app.routers.settings.get_settings",
    "app.services.settings_service.get_settings",
    "app.services.tools.context.get_settings",
)


def _settings(tmp_path: Path, *, dataspace_enabled: bool) -> Settings:
    return Settings(
        dataspace_enabled=dataspace_enabled,
        cache_dir=tmp_path / "cache" / "templates",
        settings_storage_dir=tmp_path / "cache" / "settings",
        dataspace_cache_dir=tmp_path / "cache" / "dataspace",
    )


@contextmanager
def running_backend(settings: Settings):
    """Start a backend on the given settings and keep it running."""
    with ExitStack() as stack:
        for reader in SETTINGS_READERS:
            stack.enter_context(patch(reader, return_value=settings))
        client = stack.enter_context(TestClient(create_application()))
        yield client


def store_from_another_process(settings: Settings, enabled: bool) -> None:
    """Store the switch as a second backend process would, then let it exit."""
    env = {
        **os.environ,
        "PYTHONPATH": str(BACKEND_ROOT),
        "SETTINGS_STORAGE_DIR": str(settings.settings_storage_dir),
    }
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from app.services import settings_service; "
            "settings_service.update_feature_flags("
            "dataspace_enabled=sys.argv[1] == 'on')",
            "on" if enabled else "off",
        ],
        env=env,
        check=True,
        timeout=120,
    )


def _dataspace_tool(client: TestClient) -> dict:
    manifest = client.get("/api/tools/manifest")
    assert manifest.status_code == 200
    return next(
        entry for entry in manifest.json() if entry["id"] == "dataspace-connector"
    )


def _assert_open(client: TestClient) -> None:
    assert client.get("/api/dataspace/environments").status_code == 200
    assert client.get("/api/settings/features").json()["dataspace_enabled"] is True
    tool = _dataspace_tool(client)
    assert tool["enabled"] is True
    assert tool["initialized"] is True
    assert tool["disabled_reason"] is None


def _assert_closed(client: TestClient) -> None:
    refused = client.get("/api/dataspace/environments")
    assert refused.status_code == 503
    assert refused.json()["code"] == "FEATURE_DISABLED"
    assert client.get("/api/settings/features").json()["dataspace_enabled"] is False
    tool = _dataspace_tool(client)
    assert tool["enabled"] is False
    assert tool["disabled_reason"] == "Feature flag 'dataspace_enabled' is disabled."


class TestSwitchStoredByAnotherProcess:
    """One process stores the switch, another one is already running."""

    def test_running_backend_closes_after_switch_off(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=True)

        with running_backend(settings) as client:
            _assert_open(client)

            store_from_another_process(settings, enabled=False)

            _assert_closed(client)

    def test_backend_started_off_opens_after_switch_on(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=False)

        with running_backend(settings) as client:
            _assert_closed(client)

            store_from_another_process(settings, enabled=True)

            _assert_open(client)

    def test_running_backend_follows_every_later_change(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=False)

        with running_backend(settings) as client:
            for enabled in (True, False, True, False):
                store_from_another_process(settings, enabled=enabled)
                if enabled:
                    _assert_open(client)
                else:
                    _assert_closed(client)

    def test_storing_process_follows_its_own_change(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=False)

        with running_backend(settings) as client:
            _assert_closed(client)

            stored = client.put(
                "/api/settings/features", json={"dataspace_enabled": True}
            )
            assert stored.json() == {"dataspace_enabled": True, "source": "settings"}
            _assert_open(client)

            client.put("/api/settings/features", json={"dataspace_enabled": False})
            _assert_closed(client)


def _route_calls() -> list[tuple[str, str]]:
    return sorted(
        (method, route.path.replace("{", "").replace("}", ""))
        for route in dataspace_router.router.routes
        for method in route.methods
    )


class TestEveryDataspaceRouteChecksTheSwitch:
    """The routes are always mounted, so each one has to refuse while off."""

    def test_all_routes_are_listed(self):
        assert len(_route_calls()) == 32

    @pytest.mark.parametrize(("method", "path"), _route_calls())
    def test_route_refuses_while_off(self, tmp_path, method, path):
        settings = _settings(tmp_path, dataspace_enabled=True)

        with running_backend(settings) as client:
            settings_service.update_feature_flags(dataspace_enabled=False)

            response = client.request(method, path)

        assert response.status_code == 503, response.text
        assert response.json()["code"] == "FEATURE_DISABLED"
        # Refused before a route's own dependencies could create their folders.
        assert not (tmp_path / "cache" / "dataspace" / "policies").exists()


class TestToolManifestFollowsTheSwitch:
    """The editor's card and wizard step read the tool manifest."""

    def _registry(self, settings: Settings) -> ToolRegistry:
        registry = ToolRegistry(context=ToolContext(settings))
        registry.discover_tools("app.services.tools.builtin")
        return registry

    def _entry(self, registry: ToolRegistry, tool_id: str) -> dict:
        return next(
            entry for entry in registry.get_tool_manifest() if entry["id"] == tool_id
        )

    def test_manifest_reports_a_switch_stored_after_the_first_read(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=False)
        registry = self._registry(settings)
        assert self._entry(registry, "dataspace-connector")["enabled"] is False

        settings_service.save_feature_flags(
            FeatureFlags(dataspace_enabled=True), settings
        )
        entry = self._entry(registry, "dataspace-connector")
        assert entry["enabled"] is True
        assert entry["disabled_reason"] is None

        settings_service.save_feature_flags(
            FeatureFlags(dataspace_enabled=False), settings
        )
        entry = self._entry(registry, "dataspace-connector")
        assert entry["enabled"] is False
        assert entry["disabled_reason"] == (
            "Feature flag 'dataspace_enabled' is disabled."
        )

    @pytest.mark.asyncio
    async def test_tool_started_off_is_ready_when_switched_on(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=False)
        registry = self._registry(settings)

        with patch(
            "app.services.dataspace.connection_manager.get_settings",
            return_value=settings,
        ):
            await registry.initialize_all()
        try:
            assert registry.get("dataspace-connector").is_initialized is True
            # A tool whose flag is fixed at startup still stays off.
            assert registry.get("magic-import").can_change_at_runtime() is False
        finally:
            await registry.shutdown_all()

    def test_dpp_capability_follows_the_switch(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=False)
        registry = self._registry(settings)
        dpp = registry.get("dpp-builder")

        with patch("app.config.get_settings", return_value=settings):
            assert dpp.get_capabilities()["dataspace_publish"] is False
            settings_service.save_feature_flags(
                FeatureFlags(dataspace_enabled=True), settings
            )
            assert dpp.get_capabilities()["dataspace_publish"] is True


class TestStoredFlagFreshness:
    """How the settings service notices a value stored by someone else."""

    def test_rewritten_file_is_read_again(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=False)
        settings_service.save_feature_flags(
            FeatureFlags(dataspace_enabled=True), settings
        )
        assert settings_service.load_feature_flags(settings).dataspace_enabled is True

        path = settings.settings_storage_dir / "feature_flags.json"
        replacement = path.with_name("replacement.json")
        replacement.write_text('{"dataspace_enabled": false}')
        os.replace(replacement, path)

        assert settings_service.load_feature_flags(settings).dataspace_enabled is False

    def test_removed_file_falls_back_to_environment(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=True)
        settings_service.save_feature_flags(
            FeatureFlags(dataspace_enabled=False), settings
        )
        assert not settings_service.get_effective_feature_flag(
            "dataspace_enabled", settings=settings
        )

        (settings.settings_storage_dir / "feature_flags.json").unlink()

        assert settings_service.get_effective_feature_flag(
            "dataspace_enabled", settings=settings
        )

    def test_unchanged_file_is_not_read_again(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=False)
        settings_service.save_feature_flags(
            FeatureFlags(dataspace_enabled=True), settings
        )
        settings_service.load_feature_flags(settings)

        with patch.object(
            settings_service,
            "_read_feature_flags",
            wraps=settings_service._read_feature_flags,
        ) as read:
            for _ in range(5):
                flags = settings_service.load_feature_flags(settings)

        assert flags.dataspace_enabled is True
        read.assert_not_called()

    def test_old_value_expires_when_the_volume_reports_no_change(
        self, tmp_path, monkeypatch
    ):
        """A mount that serves cached file attributes must not pin a value."""
        settings = _settings(tmp_path, dataspace_enabled=False)
        settings_service.save_feature_flags(
            FeatureFlags(dataspace_enabled=True), settings
        )
        now = [1000.0]
        monkeypatch.setattr(settings_service.time, "monotonic", lambda: now[0])
        monkeypatch.setattr(
            settings_service, "_feature_flags_signature", lambda stat: (0, 0, 0)
        )
        assert settings_service.load_feature_flags(settings).dataspace_enabled is True

        path = settings.settings_storage_dir / "feature_flags.json"
        path.write_text('{"dataspace_enabled": false}')

        now[0] += settings_service._FEATURE_FLAGS_MAX_AGE_SECONDS - 0.1
        assert settings_service.load_feature_flags(settings).dataspace_enabled is True

        now[0] += 0.2
        assert settings_service.load_feature_flags(settings).dataspace_enabled is False

    def test_unreadable_content_falls_back_until_it_is_replaced(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=True)
        path = settings.settings_storage_dir / "feature_flags.json"
        path.parent.mkdir(parents=True)
        path.write_text("{not json")

        assert settings_service.load_feature_flags(settings) == FeatureFlags()

        settings_service.save_feature_flags(
            FeatureFlags(dataspace_enabled=False), settings
        )
        assert settings_service.load_feature_flags(settings).dataspace_enabled is False


class TestStoredFlagIsReplacedWhole:
    """A reader in another process never sees a partly written file."""

    def test_save_leaves_one_private_file(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=False)

        settings_service.save_feature_flags(
            FeatureFlags(dataspace_enabled=True), settings
        )
        settings_service.save_feature_flags(
            FeatureFlags(dataspace_enabled=False), settings
        )

        stored = list(settings.settings_storage_dir.iterdir())
        assert [path.name for path in stored] == ["feature_flags.json"]
        assert stored[0].stat().st_mode & 0o777 == 0o600

    def test_failed_save_keeps_the_stored_value(self, tmp_path):
        settings = _settings(tmp_path, dataspace_enabled=False)
        settings_service.save_feature_flags(
            FeatureFlags(dataspace_enabled=True), settings
        )

        with (
            patch.object(
                settings_service.os, "replace", side_effect=OSError("volume full")
            ),
            pytest.raises(OSError, match="volume full"),
        ):
            settings_service.save_feature_flags(
                FeatureFlags(dataspace_enabled=False), settings
            )

        stored = list(settings.settings_storage_dir.iterdir())
        assert [path.name for path in stored] == ["feature_flags.json"]
        assert settings_service.load_feature_flags(settings).dataspace_enabled is True


def test_worker_sees_only_switch_and_preserves_earlier_value(tmp_path):
    api = _settings(tmp_path, dataspace_enabled=True)
    settings_service.save_feature_flags(FeatureFlags(dataspace_enabled=False), api)
    (api.settings_storage_dir / "llm_settings.json").write_text("private")
    shared = api.dataspace_cache_dir / "runtime"
    api = api.model_copy(update={"feature_flags_dir": shared})
    worker = api.model_copy(update={"settings_storage_dir": tmp_path / "worker-private"})
    with running_backend(api) as client:
        _assert_closed(client)
        assert not settings_service.get_effective_feature_flag("dataspace_enabled", worker)
        assert [f.name for f in shared.iterdir()] == ["feature_flags.json"]
        assert client.put("/api/settings/features", json={"dataspace_enabled": True}).status_code == 200
        assert settings_service.get_effective_feature_flag("dataspace_enabled", worker)
    with running_backend(api) as client:
        _assert_open(client)
    assert (api.settings_storage_dir / "llm_settings.json").read_text() == "private"
