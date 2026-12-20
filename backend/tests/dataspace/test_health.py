"""
Tests for the dataspace health checker.

The EDC stub answers like the Tractus-X EDC 0.7.3 control plane answers on
its management port: the asset query needs the API key, and every other
path is 404.
"""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services.dataspace.health import DataspaceHealthChecker
from app.services.dataspace.models import (
    ConnectionState,
    ConnectionStatus,
    DataspaceType,
    HealthCheckResult,
)

EDC_KEY = "fictional-edc-key"


class _EdcStub(ThreadingHTTPServer):
    """A local stand-in for the EDC management port."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _EdcStubHandler)
        self.requests: list[dict] = []
        self.query_status = 200
        self.get_status = 404

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _EdcStubHandler(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: object) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        if 300 <= status < 400:
            self.send_header("Location", f"{self.server.url}/elsewhere")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _record(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        request = {
            "method": self.command,
            "path": self.path,
            "api_key": self.headers.get("X-Api-Key"),
            "body": self.rfile.read(length).decode() if length else "",
        }
        self.server.requests.append(request)
        return request

    def do_GET(self) -> None:
        self._record()
        status = 200 if self.path == "/elsewhere" else self.server.get_status
        self._reply(status, {"message": "health"})

    def do_POST(self) -> None:
        request = self._record()
        if request["path"] != "/management/v3/assets/request":
            self._reply(404, {"message": "Not Found"})
        elif request["api_key"] != EDC_KEY:
            self._reply(401, [{"type": "AuthenticationFailed"}])
        elif self.server.query_status != 200:
            self._reply(self.server.query_status, {"message": "error"})
        else:
            self._reply(200, [])

    def log_message(self, format, *args) -> None:
        pass


@pytest.fixture
def edc():
    server = _EdcStub()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


@pytest.fixture
def settings_key(edc):
    """Set the EDC API key of the settings for one test (None by default)."""
    settings = SimpleNamespace(edc_api_key=None, edc_control_plane_url=edc.url + "/")
    with patch("app.services.dataspace.health.get_settings", return_value=settings):
        yield settings


def _connection(edc_url: str, **metadata) -> ConnectionState:
    return ConnectionState(
        connection_id="fictional-connection",
        dataspace_type=DataspaceType.SANDBOX,
        edc_url=edc_url,
        metadata=metadata,
    )


def _check_edc(connection: ConnectionState, secrets: dict | None = None):
    results = DataspaceHealthChecker().check_connection(connection, secrets=secrets)
    assert [result.component for result in results] == ["edc"]
    return results[0]


class TestEdcCheck:
    def test_healthy_when_the_asset_query_is_answered(self, edc, settings_key):
        result = _check_edc(_connection(edc.url), {"edc_api_key": EDC_KEY})

        assert result.healthy is True
        assert result.message == "OK (200)"

    def test_sends_one_asset_query_with_the_api_key(self, edc, settings_key):
        _check_edc(_connection(edc.url), {"edc_api_key": EDC_KEY})

        assert len(edc.requests) == 1
        request = edc.requests[0]
        assert request["method"] == "POST"
        assert request["path"] == "/management/v3/assets/request"
        assert request["api_key"] == EDC_KEY
        body = json.loads(request["body"])
        assert body["@type"] == "QuerySpec"
        assert body["limit"] == 1

    def test_trailing_slash_in_the_url(self, edc, settings_key):
        result = _check_edc(_connection(edc.url + "/"), {"edc_api_key": EDC_KEY})

        assert result.healthy is True
        assert edc.requests[0]["path"] == "/management/v3/assets/request"

    @pytest.mark.parametrize("edc_mode", ["tractus-x", "aas-extension"])
    @pytest.mark.parametrize("change", ["server", "scheme", "path", "unset"])
    def test_rotated_endpoint_never_receives_current_key(
        self, edc, settings_key, edc_mode, change, caplog
    ):
        settings_key.edc_api_key = EDC_KEY
        settings_key.edc_control_plane_url = {
            "server": "http://current.invalid",
            "scheme": edc.url.replace("http:", "https:"),
            "path": edc.url + "/new-base",
            "unset": "",
        }[change]
        edc.get_status = 204
        result = _check_edc(_connection(edc.url, edc_mode=edc_mode))
        assert not result.healthy and not edc.requests
        assert EDC_KEY not in str(result.to_dict()) + caplog.text

    @pytest.mark.parametrize("edc_mode", ["tractus-x", "aas-extension"])
    def test_connection_key_is_independent_of_current_deployment(
        self, edc, settings_key, edc_mode
    ):
        settings_key.edc_control_plane_url = "https://current.invalid"
        settings_key.edc_api_key = "current-fictional-key"
        edc.get_status = 204
        result = _check_edc(_connection(edc.url, edc_mode=edc_mode), {"edc_api_key": EDC_KEY})
        assert result.healthy
        assert [r["api_key"] for r in edc.requests] == [EDC_KEY]

    def test_api_key_from_the_settings(self, edc, settings_key):
        settings_key.edc_api_key = EDC_KEY

        result = _check_edc(_connection(edc.url))

        assert result.healthy is True

    def test_stored_api_key_goes_before_the_settings(self, edc, settings_key):
        settings_key.edc_api_key = "another-fictional-key"

        result = _check_edc(_connection(edc.url), {"edc_api_key": EDC_KEY})

        assert result.healthy is True
        assert edc.requests[0]["api_key"] == EDC_KEY

    def test_wrong_api_key(self, edc, settings_key):
        result = _check_edc(_connection(edc.url), {"edc_api_key": "wrong-fictional-key"})

        assert result.healthy is False
        assert result.message == "The EDC rejected the API key (HTTP 401)"

    def test_no_api_key(self, edc, settings_key):
        result = _check_edc(_connection(edc.url))

        assert result.healthy is False
        assert result.message == "The EDC asks for an API key and none is set (HTTP 401)"
        assert edc.requests[0]["api_key"] is None

    def test_edc_error(self, edc, settings_key):
        edc.query_status = 500

        result = _check_edc(_connection(edc.url), {"edc_api_key": EDC_KEY})

        assert result.healthy is False
        assert result.message == "HTTP 500"

    def test_redirect_is_not_healthy_and_not_followed(self, edc, settings_key):
        edc.query_status = 307

        result = _check_edc(_connection(edc.url), {"edc_api_key": EDC_KEY})

        assert result.healthy is False
        assert result.message == "HTTP 307"
        assert [request["path"] for request in edc.requests] == [
            "/management/v3/assets/request"
        ]

    def test_extension_refuses_redirects_with_credentials(self, edc, settings_key):
        settings_key.edc_api_key = EDC_KEY
        edc.get_status = 307
        result = _check_edc(_connection(edc.url, edc_mode="aas-extension"))
        assert not result.healthy and result.message == "HTTP 307"
        assert edc.requests and all(r["api_key"] == EDC_KEY for r in edc.requests)
        assert "/elsewhere" not in {r["path"] for r in edc.requests}

    def test_extension_accepts_a_direct_success(self, edc, settings_key):
        settings_key.edc_api_key = EDC_KEY
        edc.get_status = 204
        result = _check_edc(_connection(edc.url, edc_mode="aas-extension"))
        assert result.healthy and [r["path"] for r in edc.requests] == ["/health"]

    def test_edc_unreachable(self, edc, settings_key):
        url = edc.url
        edc.shutdown()
        edc.server_close()

        result = _check_edc(_connection(url), {"edc_api_key": EDC_KEY})

        assert result.healthy is False
        assert result.message

    def test_aas_extension_keeps_the_health_paths(self, edc, settings_key):
        result = _check_edc(
            _connection(edc.url, edc_mode="aas-extension"),
            {"edc_api_key": EDC_KEY},
        )

        assert result.healthy is False
        assert [(request["method"], request["path"]) for request in edc.requests] == [
            ("GET", "/health"),
            ("GET", "/actuator/health"),
            ("GET", "/"),
        ]


class TestCatenaXPreflight:
    def _connect(self, edc, secrets):
        from app.services.dataspace.providers import CatenaXProvider

        connection = ConnectionState(
            connection_id="fictional-connection",
            dataspace_type=DataspaceType.CATENA_X,
            dtr_url="http://dtr.invalid",
            edc_url=edc.url,
            bpn="BPNL00000001TEST",
        )
        dtr_result = HealthCheckResult(component="dtr", healthy=True, message="OK")
        with patch.object(DataspaceHealthChecker, "_check_dtr", return_value=dtr_result):
            return asyncio.run(CatenaXProvider().connect(connection, secrets=secrets))

    def test_connect_checks_the_edc_with_the_key_of_the_connection(self, edc, settings_key):
        connection = self._connect(edc, {"edc_api_key": EDC_KEY})

        assert connection.status == ConnectionStatus.CONNECTED
        assert [request["api_key"] for request in edc.requests] == [EDC_KEY]

    def test_connect_fails_without_a_key(self, edc, settings_key):
        from app.services.dataspace.providers.provider_base import DataspaceConnectionError

        with pytest.raises(DataspaceConnectionError, match="edc"):
            self._connect(edc, None)


@pytest.mark.parametrize("edc_mode", ["tractus-x", "aas-extension"])
@pytest.mark.parametrize("suffix", ["\n", " ", "\N{EURO SIGN}"])
def test_malformed_key_is_not_in_health_results_or_logs(
    edc, settings_key, edc_mode, suffix, caplog
):
    settings_key.edc_api_key = EDC_KEY + suffix
    result = _check_edc(_connection(edc.url, edc_mode=edc_mode))
    assert not result.healthy and result.message
    assert EDC_KEY not in str(result.to_dict())
    assert EDC_KEY not in caplog.text
    assert not edc.requests


def test_unexpected_probe_errors_are_safe(edc, settings_key, caplog):
    checker = DataspaceHealthChecker()
    connection = _connection(edc.url)
    connection.dtr_url = edc.url
    connection.provider_url = edc.url
    with (
        patch.object(checker, "_probe_endpoint", side_effect=ValueError(EDC_KEY)),
        patch.object(checker, "_probe_edc_management", side_effect=ValueError(EDC_KEY)),
    ):
        results = checker.check_connection(connection)
    with patch.object(checker, "check_connection", side_effect=ValueError(EDC_KEY)):
        results.extend(checker.check_all([connection])[connection.connection_id])
    assert len(results) == 4
    assert all(not result.healthy and result.message for result in results)
    assert EDC_KEY not in repr(results) + caplog.text


@pytest.mark.parametrize("task", ["periodic", "targeted"])
@pytest.mark.parametrize("fail", [False, True])
def test_probe_cannot_settle_newer_onboarding(
    mock_connection_manager, task, fail, caplog
):
    from app.services.dataspace import tasks

    manager = mock_connection_manager
    key = manager.create_connection(DataspaceType.SANDBOX).connection_id
    manager.update_connection(key, status=ConnectionStatus.CONNECTED)

    def start_retry(*args, **kwargs):
        manager.update_connection(key, status=ConnectionStatus.CONNECTING, onboarding_id="new")
        if fail:
            raise RuntimeError(EDC_KEY)
        return [HealthCheckResult(component="dtr", healthy=True)]

    with (
        patch("app.services.dataspace.connection_manager.ConnectionManager", return_value=manager),
        patch("app.services.dataspace.identity.vault_client.VaultClient") as vault,
        patch("app.services.settings_service.get_effective_feature_flag", return_value=True),
        patch.object(DataspaceHealthChecker, "check_connection", side_effect=start_retry) as probe,
    ):
        vault.return_value.is_configured = False
        result = tasks.health_check_all.run() if task == "periodic" else tasks.health_check_task.run(key)
        current = manager.get_connection(key)
        assert current.status == ConnectionStatus.CONNECTING
        assert current.onboarding_id == "new"
        assert not current.error_message
        assert EDC_KEY not in repr(result) + caplog.text
        assert tasks.health_check_task.run(key)["skipped"]
        assert tasks.health_check_all.run()["connections_checked"] == 0
        probe.assert_called_once()
