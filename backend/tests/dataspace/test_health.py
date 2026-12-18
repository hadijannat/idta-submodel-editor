"""
Tests for the dataspace health checker.

The EDC stub answers like the Tractus-X EDC 0.7.3 control plane answers on
its management port: the asset query needs the API key, and every other
path is 404.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services.dataspace.health import DataspaceHealthChecker
from app.services.dataspace.models import ConnectionState, DataspaceType

EDC_KEY = "fictional-edc-key"


class _EdcStub(ThreadingHTTPServer):
    """A local stand-in for the EDC management port."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _EdcStubHandler)
        self.requests: list[dict] = []
        self.query_status = 200

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _EdcStubHandler(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: object) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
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
        self._reply(404, {"message": "Not Found"})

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
def settings_key():
    """Set the EDC API key of the settings for one test (None by default)."""
    settings = SimpleNamespace(edc_api_key=None)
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
