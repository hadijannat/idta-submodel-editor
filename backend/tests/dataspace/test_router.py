"""
Tests for the dataspace API router.

Tests all REST API endpoints using FastAPI TestClient with dependency overrides.
"""

import ast
import asyncio
import inspect
import threading
from datetime import datetime
from pathlib import Path
from unittest.mock import ANY, MagicMock, patch

import pytest
from celery import Task
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError

from app.routers import dataspace as dataspace_router
from app.services.dataspace.models import (
    AssetRegistration,
    ConnectionState,
    ConnectionStatus,
    DataspaceType,
    HealthCheckResult,
    RegistrationStatus,
)


# ---------------------------------------------------------------------------
# Test Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_settings():
    """Create mock settings for testing."""
    settings = MagicMock()
    settings.dataspace_enabled = True
    settings.dataspace_default_environment = "sandbox"
    settings.dataspace_default_edc_mode = "tractus-x"
    settings.dtr_url = "http://dtr:4003"
    settings.edc_control_plane_url = "http://edc:8080"
    settings.edc_data_plane_url = "http://edc:8081"
    settings.basyx_aas_server_url = "http://basyx:4001"
    settings.vault_url = None
    settings.vault_token = None
    return settings


@pytest.fixture
def mock_connection():
    """Create a sample connection for testing."""
    return ConnectionState(
        connection_id="test-conn-12345",
        dataspace_type=DataspaceType.SANDBOX,
        status=ConnectionStatus.CONNECTED,
        dtr_url="http://dtr:4003",
        edc_url="http://edc:8080",
        bpn="BPNL00000001TEST",
        created_at=datetime(2024, 1, 1, 12, 0, 0),
        updated_at=datetime(2024, 1, 1, 12, 30, 0),
        metadata={"environment": "sandbox", "edc_mode": "tractus-x"},
    )


@pytest.fixture
def mock_registration():
    """Create a sample registration for testing."""
    return AssetRegistration(
        registration_id="reg-12345",
        connection_id="test-conn-12345",
        aas_id="urn:example:aas:1",
        submodel_id="urn:example:submodel:1",
        status=RegistrationStatus.REGISTERED,
        dtr_asset_id="dtr-asset-001",
        edc_asset_id="edc-asset-001",
        created_at=datetime(2024, 1, 1, 13, 0, 0),
        updated_at=datetime(2024, 1, 1, 13, 5, 0),
        metadata={"template_name": "Nameplate"},
    )


@pytest.fixture
def mock_health_results():
    """Create mock health check results."""
    return [
        HealthCheckResult(
            component="dtr",
            healthy=True,
            latency_ms=25.5,
            message="DTR is healthy",
            checked_at=datetime(2024, 1, 1, 12, 30, 0),
        ),
        HealthCheckResult(
            component="edc",
            healthy=True,
            latency_ms=35.2,
            message="EDC is healthy",
            checked_at=datetime(2024, 1, 1, 12, 30, 0),
        ),
    ]


def create_test_app(
    mock_settings,
    mock_manager=None,
    mock_checker=None,
    mock_engine=None,
):
    """
    Create a FastAPI test application with mocked dependencies.

    Uses dependency_overrides for proper FastAPI dependency injection.
    """
    from app.errors import APIError, ErrorCode, ErrorResponse
    from app.middleware.correlation import get_correlation_id
    from app.routers.dataspace import (
        router,
        get_connection_manager,
        get_health_checker,
        get_policy_engine,
    )
    from fastapi import HTTPException, Request
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse

    app = FastAPI()
    app.include_router(router)

    @app.exception_handler(APIError)
    async def api_error_handler(request: Request, exc: APIError):
        correlation_id = getattr(request.state, "correlation_id", get_correlation_id()) or "unknown"
        response = exc.to_response(correlation_id)
        return JSONResponse(
            status_code=exc.status_code,
            content=response.model_dump(mode="json"),
            headers={"X-Correlation-ID": correlation_id},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        correlation_id = getattr(request.state, "correlation_id", get_correlation_id()) or "unknown"
        response = ErrorResponse(
            code=ErrorCode.VALIDATION_FAILED,
            message="Request validation failed",
            detail={"errors": exc.errors()},
            correlation_id=correlation_id,
        )
        return JSONResponse(
            status_code=422,
            content=response.model_dump(mode="json"),
            headers={"X-Correlation-ID": correlation_id},
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        correlation_id = getattr(request.state, "correlation_id", get_correlation_id()) or "unknown"
        code_map = {
            400: ErrorCode.BAD_REQUEST,
            404: ErrorCode.RESOURCE_NOT_FOUND,
            409: ErrorCode.RESOURCE_CONFLICT,
            413: ErrorCode.FILE_TOO_LARGE,
            422: ErrorCode.VALIDATION_FAILED,
            429: ErrorCode.UPSTREAM_RATE_LIMITED,
            502: ErrorCode.UPSTREAM_ERROR,
            503: ErrorCode.UPSTREAM_UNAVAILABLE,
        }
        error_code = code_map.get(exc.status_code, ErrorCode.INTERNAL_ERROR)
        response = ErrorResponse(
            code=error_code,
            message=exc.detail if isinstance(exc.detail, str) else str(exc.detail),
            detail=exc.detail if isinstance(exc.detail, dict) else None,
            correlation_id=correlation_id,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=response.model_dump(mode="json"),
            headers={"X-Correlation-ID": correlation_id},
        )

    # Override dependencies
    if mock_manager is not None:
        app.dependency_overrides[get_connection_manager] = lambda: mock_manager

    if mock_checker is not None:
        app.dependency_overrides[get_health_checker] = lambda: mock_checker

    if mock_engine is not None:
        app.dependency_overrides[get_policy_engine] = lambda: mock_engine

    return app


# ---------------------------------------------------------------------------
# Dataspace Disabled Tests
# ---------------------------------------------------------------------------


class TestDataspaceDisabled:
    """Tests when dataspace feature is disabled."""

    def test_endpoints_return_503_when_disabled(self):
        """Test that endpoints return 503 when dataspace is disabled."""
        mock_settings = MagicMock()
        mock_settings.dataspace_enabled = False

        mock_manager = MagicMock()
        mock_manager.list_connections.return_value = []

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app, raise_server_exceptions=False)

            # Test various endpoints
            response = client.get("/api/dataspace/connections")
            assert response.status_code == 503
            assert "disabled" in response.json()["message"].lower()

            response = client.get("/api/dataspace/publications")
            assert response.status_code == 503

            response = client.get("/api/dataspace/health")
            assert response.status_code == 503


# ---------------------------------------------------------------------------
# Connection Endpoints Tests
# ---------------------------------------------------------------------------


class TestConnectionEndpoints:
    """Tests for connection lifecycle endpoints."""

    def test_create_connection_success(self, mock_settings, mock_connection):
        """Test creating a new connection."""
        mock_manager = MagicMock()
        mock_manager.create_connection.return_value = mock_connection
        mock_manager.update_connection.return_value = mock_connection

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.post(
                "/api/dataspace/connections",
                json={
                    "environment": "sandbox",
                    "edc_mode": "tractus-x",
                    "bpn": "BPNL00000001TEST",
                },
            )

            assert response.status_code == 201
            data = response.json()
            assert "connection" in data
            assert data["connection"]["connection_id"] == mock_connection.connection_id

    def test_list_connections(self, mock_settings, mock_connection):
        """Test listing connections."""
        mock_manager = MagicMock()
        mock_manager.list_connections.return_value = [mock_connection]

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.get("/api/dataspace/connections")

            assert response.status_code == 200
            data = response.json()
            assert "connections" in data
            assert data["total"] == 1

    def test_get_connection_success(
        self, mock_settings, mock_connection, mock_health_results
    ):
        """Test getting a specific connection."""
        mock_manager = MagicMock()
        mock_manager.get_connection.return_value = mock_connection

        mock_checker = MagicMock()
        mock_checker.check_connection.return_value = mock_health_results

        app = create_test_app(
            mock_settings, mock_manager=mock_manager, mock_checker=mock_checker
        )

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.get(
                f"/api/dataspace/connections/{mock_connection.connection_id}"
            )

            assert response.status_code == 200
            data = response.json()
            assert data["connection"]["connection_id"] == mock_connection.connection_id
            assert len(data["health_checks"]) == 2

    def test_get_connection_not_found(self, mock_settings):
        """Test getting a non-existent connection."""
        mock_manager = MagicMock()
        mock_manager.get_connection.return_value = None

        mock_checker = MagicMock()

        app = create_test_app(
            mock_settings, mock_manager=mock_manager, mock_checker=mock_checker
        )

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.get("/api/dataspace/connections/nonexistent-id")

            assert response.status_code == 404

    def test_disconnect_success(self, mock_settings, mock_connection):
        """Test disconnecting from a dataspace."""
        mock_manager = MagicMock()
        mock_manager.get_connection.return_value = mock_connection
        mock_manager.iter_registrations.return_value = []
        mock_manager.delete_connection.return_value = True

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.request(
                "DELETE",
                f"/api/dataspace/connections/{mock_connection.connection_id}",
                json={"force": False},
            )

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "disconnected"

    def test_disconnect_with_active_publications(
        self, mock_settings, mock_connection, mock_registration
    ):
        """Test disconnect fails when active publications exist."""
        mock_manager = MagicMock()
        mock_manager.get_connection.return_value = mock_connection
        mock_manager.iter_registrations.return_value = [mock_registration]

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.request(
                "DELETE",
                f"/api/dataspace/connections/{mock_connection.connection_id}",
                json={"force": False, "unpublish_all": False},
            )

            assert response.status_code == 409
            assert "active publications" in response.json()["message"].lower()


# ---------------------------------------------------------------------------
# Publication Endpoints Tests
# ---------------------------------------------------------------------------


class TestPublicationEndpoints:
    """Tests for publication endpoints."""

    def test_publish_submodel_success(
        self, mock_settings, mock_connection, mock_registration
    ):
        """Test publishing a submodel."""
        mock_manager = MagicMock()
        mock_manager.get_connection.return_value = mock_connection
        mock_manager.create_registration.return_value = mock_registration
        mock_manager.get_registration.return_value = mock_registration

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.post(
                "/api/dataspace/publications",
                json={
                    "connection_id": mock_connection.connection_id,
                    "template_name": "Nameplate",
                    "template_status": "published",
                    "form_data": {"elements": {}},
                    "aas_id": "urn:aas:new",
                    "submodel_id": "urn:submodel:new",
                },
            )

            assert response.status_code == 201
            data = response.json()
            assert "publication" in data

    def test_publish_submodel_connection_not_found(self, mock_settings):
        """Test publishing when connection doesn't exist."""
        mock_manager = MagicMock()
        mock_manager.get_connection.return_value = None

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.post(
                "/api/dataspace/publications",
                json={
                    "connection_id": "nonexistent-id",
                    "template_name": "Nameplate",
                    "form_data": {},
                },
            )

            assert response.status_code == 404

    def test_list_publications(self, mock_settings, mock_registration):
        """Test listing publications."""
        mock_manager = MagicMock()
        mock_manager.list_registrations.return_value = [mock_registration]

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.get("/api/dataspace/publications")

            assert response.status_code == 200
            data = response.json()
            assert "publications" in data

    def test_get_publication_success(self, mock_settings, mock_registration):
        """Test getting a specific publication."""
        mock_manager = MagicMock()
        mock_manager.get_registration.return_value = mock_registration

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.get(
                f"/api/dataspace/publications/{mock_registration.registration_id}"
            )

            assert response.status_code == 200
            data = response.json()
            assert data["publication_id"] == mock_registration.registration_id

    def test_unpublish_success(self, mock_settings, mock_registration, mock_connection):
        """Test unpublishing a submodel."""
        mock_manager = MagicMock()
        mock_manager.get_registration.return_value = mock_registration
        mock_manager.get_connection.return_value = mock_connection
        mock_manager.update_registration.return_value = mock_registration

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.delete(
                f"/api/dataspace/publications/{mock_registration.registration_id}"
            )

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "unpublishing"


# ---------------------------------------------------------------------------
# Policy Endpoints Tests
# ---------------------------------------------------------------------------


class TestPolicyEndpoints:
    """Tests for policy endpoints."""

    def test_get_policy_templates(self, mock_settings):
        """Test getting policy templates."""
        app = create_test_app(mock_settings)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.get("/api/dataspace/policies/templates")

            assert response.status_code == 200
            data = response.json()
            assert len(data) > 0
            assert any(t["id"] == "unrestricted" for t in data)
            assert any(t["id"] == "membership_required" for t in data)

    def test_preview_policy(self, mock_settings):
        """Test previewing a policy configuration."""
        mock_engine = MagicMock()
        mock_engine.validate_policy.return_value = (True, [])

        app = create_test_app(mock_settings, mock_engine=mock_engine)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.post(
                "/api/dataspace/policies/preview",
                json={
                    "access_type": "membership",
                    "allowed_partners": [],
                    "constraints": [],
                },
            )

            assert response.status_code == 200
            data = response.json()
            assert "odrl" in data
            assert data["valid"] is True

    def test_create_policy(self, mock_settings):
        """Test creating a policy."""
        mock_engine = MagicMock()
        mock_engine.validate_policy.return_value = (True, [])

        app = create_test_app(mock_settings, mock_engine=mock_engine)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.post(
                "/api/dataspace/policies",
                json={
                    "access_type": "public",
                    "allowed_partners": [],
                    "constraints": [],
                },
            )

            assert response.status_code == 201
            data = response.json()
            assert "policy_id" in data
            assert "odrl" in data


# ---------------------------------------------------------------------------
# Health Endpoints Tests
# ---------------------------------------------------------------------------


class TestHealthEndpoints:
    """Tests for health check endpoints."""

    def test_health_check_general(self, mock_settings):
        """Test general health check."""
        mock_manager = MagicMock()
        mock_checker = MagicMock()

        app = create_test_app(
            mock_settings, mock_manager=mock_manager, mock_checker=mock_checker
        )

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.get("/api/dataspace/health")

            assert response.status_code == 200
            data = response.json()
            assert data["connection_id"] == "system"
            assert data["overall_healthy"] is True

    def test_health_check_specific_connection(
        self, mock_settings, mock_connection, mock_health_results
    ):
        """Test health check for specific connection."""
        mock_manager = MagicMock()
        mock_manager.get_connection.return_value = mock_connection
        mock_manager.update_connection.return_value = mock_connection

        mock_checker = MagicMock()
        mock_checker.check_connection.return_value = mock_health_results

        app = create_test_app(
            mock_settings, mock_manager=mock_manager, mock_checker=mock_checker
        )

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.get(
                f"/api/dataspace/health?connection_id={mock_connection.connection_id}"
            )

            assert response.status_code == 200
            data = response.json()
            assert data["connection_id"] == mock_connection.connection_id
            assert data["overall_healthy"] is True
            assert len(data["checks"]) == 2


# ---------------------------------------------------------------------------
# Environment and EDC Mode Endpoints Tests
# ---------------------------------------------------------------------------


class TestConfigurationEndpoints:
    """Tests for configuration endpoints."""

    def test_get_environments(self, mock_settings):
        """Test getting available environments."""
        app = create_test_app(mock_settings)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.get("/api/dataspace/environments")

            assert response.status_code == 200
            data = response.json()
            assert len(data) == 4
            assert any(env["id"] == "manufacturing-x" for env in data)
            assert any(e["id"] == "sandbox" for e in data)
            assert any(e["id"] == "catena-x-test" for e in data)
            assert any(e["id"] == "catena-x-prod" for e in data)

    def test_get_edc_modes(self, mock_settings):
        """Test getting available EDC modes."""
        app = create_test_app(mock_settings)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.get("/api/dataspace/edc-modes")

            assert response.status_code == 200
            data = response.json()
            assert len(data) == 2
            assert any(m["id"] == "tractus-x" for m in data)
            assert any(m["id"] == "aas-extension" for m in data)


# ---------------------------------------------------------------------------
# Reconnect Endpoint Tests
# ---------------------------------------------------------------------------


class TestReconnectEndpoint:
    """Tests for reconnect endpoint."""

    def test_reconnect_success(self, mock_settings, mock_connection):
        """Test successful reconnection."""
        # Set connection to error state
        mock_connection.status = ConnectionStatus.ERROR

        mock_manager = MagicMock()
        mock_manager.get_connection.return_value = mock_connection
        mock_manager.update_connection.return_value = mock_connection

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.post(
                f"/api/dataspace/connections/{mock_connection.connection_id}/reconnect"
            )

            assert response.status_code == 200
            data = response.json()
            assert "connection" in data

    def test_reconnect_not_found(self, mock_settings):
        """Test reconnecting non-existent connection."""
        mock_manager = MagicMock()
        mock_manager.get_connection.return_value = None

        app = create_test_app(mock_settings, mock_manager=mock_manager)

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            client = TestClient(app)

            response = client.post("/api/dataspace/connections/nonexistent-id/reconnect")

            assert response.status_code == 404


# ---------------------------------------------------------------------------
# Background Task Tests
# ---------------------------------------------------------------------------


def _request_create(client):
    return client.post("/api/dataspace/connections", json={"environment": "sandbox"})


def _request_reconnect(client):
    return client.post("/api/dataspace/connections/test-conn-12345/reconnect")


def _request_publish(client):
    return client.post(
        "/api/dataspace/publications",
        json={
            "connection_id": "test-conn-12345",
            "template_name": "Nameplate",
            "form_data": {"elements": {}},
        },
    )


def _request_update(client):
    return client.put(
        "/api/dataspace/publications/reg-12345",
        json={
            "connection_id": "test-conn-12345",
            "template_name": "Nameplate",
            "form_data": {"elements": {"changed": True}},
        },
    )


# Route, the request that calls it, the task it queues, the identifier it
# passes, the name the router imports the task under, and the status of a
# request that went well.
QUEUEING_ROUTES = [
    pytest.param(
        _request_create,
        "dataspace.onboard",
        "test-conn-12345",
        "onboard_to_dataspace",
        201,
        id="create-connection",
    ),
    pytest.param(
        _request_reconnect,
        "dataspace.onboard",
        "test-conn-12345",
        "onboard_to_dataspace",
        200,
        id="reconnect",
    ),
    pytest.param(
        _request_publish,
        "dataspace.register_asset",
        "reg-12345",
        "register_asset_task",
        201,
        id="publish",
    ),
    pytest.param(
        _request_update,
        "dataspace.update_publication",
        "reg-12345",
        "update_publication_task",
        200,
        id="update-publication",
    ),
]

NOT_QUEUED = "was not queued: the task queue is unreachable"


def _redis_result_store_gave_up() -> RuntimeError:
    """The error Celery's Redis result backend raises when Redis is down."""
    from redis.exceptions import ConnectionError as RedisConnectionError

    error = RuntimeError(
        "Retry limit exceeded while trying to reconnect to the Celery result "
        "store backend. The Celery application must be restarted."
    )
    error.__cause__ = RedisConnectionError(
        "Error 111 connecting to 127.0.0.1:6379. Connection refused."
    )
    return error


class TestBackgroundTasks:
    """Routes queue tasks that exist and take the arguments passed to them."""

    @pytest.fixture
    def mock_manager(self, mock_connection, mock_registration):
        manager = MagicMock()
        manager.create_connection.return_value = mock_connection
        manager.get_connection.return_value = mock_connection
        manager.update_connection.return_value = mock_connection
        manager.create_registration.return_value = mock_registration
        manager.get_registration.return_value = mock_registration
        manager.update_registration.return_value = mock_registration
        return manager

    @pytest.fixture
    def client(self, mock_settings, mock_manager):
        app = create_test_app(mock_settings, mock_manager=mock_manager)
        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            yield TestClient(app, raise_server_exceptions=False)

    @pytest.mark.parametrize(
        "request_route, task_name, record_id, imported_as, ok_status", QUEUEING_ROUTES
    )
    def test_route_queues_its_task(
        self, client, sent_tasks, caplog,
        request_route, task_name, record_id, imported_as, ok_status,
    ):
        """Test that the route sends the task, with the record it works on."""
        response = request_route(client)

        assert response.status_code == ok_status
        sent_tasks.assert_called_once()
        name, args, kwargs = sent_tasks.call_args.args
        assert (name, tuple(args)) == (task_name, (record_id,))
        if name in {"dataspace.update_publication", "dataspace.register_asset", "dataspace.onboard"}:
            assert set(kwargs) == {"operation_id"}
            assert len(bytes.fromhex(kwargs["operation_id"])) == 16
        else:
            assert kwargs == {}
        assert NOT_QUEUED not in caplog.text
        assert "not started" not in response.json().get("message", "")

    @pytest.mark.parametrize(
        "request_route, task_name, record_id, imported_as, ok_status", QUEUEING_ROUTES
    )
    def test_task_name_that_does_not_exist_fails_the_request(
        self, client, sent_tasks, caplog, monkeypatch,
        request_route, task_name, record_id, imported_as, ok_status,
    ):
        """Test that a wrong task name is an error, not an unreachable queue."""
        from app.services.dataspace import tasks

        monkeypatch.delattr(tasks, imported_as)

        response = request_route(client)

        assert response.status_code == 500
        sent_tasks.assert_not_called()
        assert NOT_QUEUED not in caplog.text

    @pytest.mark.parametrize(
        "request_route, task_name, record_id, imported_as, ok_status", QUEUEING_ROUTES
    )
    def test_arguments_the_task_does_not_take_fail_the_request(
        self, client, sent_tasks, caplog, monkeypatch,
        request_route, task_name, record_id, imported_as, ok_status,
    ):
        """Test that a task with another signature is an error as well."""
        from app.services.dataspace import tasks

        # publish_submodel takes a connection ID and a configuration
        monkeypatch.setattr(tasks, imported_as, tasks.publish_submodel)

        response = request_route(client)

        assert response.status_code == 500
        sent_tasks.assert_not_called()
        assert NOT_QUEUED not in caplog.text

    @pytest.mark.parametrize(
        "request_route, task_name, record_id, imported_as, ok_status", QUEUEING_ROUTES
    )
    @pytest.mark.parametrize(
        "unreachable",
        [
            pytest.param(
                lambda: OperationalError("[Errno 111] Connection refused"),
                id="broker",
            ),
            pytest.param(_redis_result_store_gave_up, id="result-store"),
        ],
    )
    def test_unreachable_queue_does_not_fail_the_request(
        self, client, sent_tasks, caplog, unreachable,
        request_route, task_name, record_id, imported_as, ok_status,
    ):
        """Test that the request goes on and says that nothing was queued."""
        sent_tasks.side_effect = unreachable()

        with caplog.at_level("WARNING", logger="app.routers.dataspace"):
            response = request_route(client)

        assert response.status_code == ok_status
        assert f"Task {task_name} {NOT_QUEUED}" in caplog.text
        assert "Connection refused" in caplog.text
        data = response.json()
        if "message" in data:
            assert "not started: the task queue is unreachable" in data["message"]

    @pytest.mark.parametrize(
        "request_route, task_name, record_id, imported_as, ok_status", QUEUEING_ROUTES
    )
    def test_other_runtime_error_fails_the_request(
        self, client, sent_tasks, caplog,
        request_route, task_name, record_id, imported_as, ok_status,
    ):
        """Test that only a failed connection counts as an unreachable queue."""
        sent_tasks.side_effect = RuntimeError("not a connection error")

        response = request_route(client)

        assert response.status_code == 500
        assert NOT_QUEUED not in caplog.text

    def test_update_stores_the_new_form_data(self, client, mock_manager):
        """Test that the task finds the updated form data on the registration."""
        response = _request_update(client)

        assert response.status_code == 200
        mock_manager.update_registration.assert_called_once_with(
            "reg-12345",
            status=RegistrationStatus.UPDATING,
            operation_id=ANY, error_message=None,
            metadata={
                "template_name": "Nameplate",
                "form_data": {"elements": {"changed": True}},
            },
        )

    def test_reconnect_by_another_user_is_refused(
        self, mock_settings, mock_manager, mock_connection, sent_tasks
    ):
        """Test that only the owner can start onboarding for a connection."""
        from app.dependencies import get_current_user

        mock_connection.owner_id = "fictional-owner"
        app = create_test_app(mock_settings, mock_manager=mock_manager)
        app.dependency_overrides[get_current_user] = lambda: {"sub": "fictional-other-user"}

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            response = _request_reconnect(TestClient(app, raise_server_exceptions=False))

        assert response.status_code == 403
        sent_tasks.assert_not_called()
        mock_manager.update_connection.assert_not_called()

    def test_reconnect_by_the_owner(
        self, mock_settings, mock_manager, mock_connection, sent_tasks
    ):
        """Test that the owner check lets the owner through."""
        from app.dependencies import get_current_user

        mock_connection.owner_id = "fictional-owner"
        app = create_test_app(mock_settings, mock_manager=mock_manager)
        app.dependency_overrides[get_current_user] = lambda: {"sub": "fictional-owner"}

        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            response = _request_reconnect(TestClient(app, raise_server_exceptions=False))

        assert response.status_code == 200
        sent_tasks.assert_called_once()

    def test_queueing_runs_outside_the_event_loop_thread(self):
        """Test that a slow queue does not hold up the other requests."""
        threads = []
        task = MagicMock()
        task.delay.side_effect = lambda *args, **kwargs: threads.append(threading.get_ident())

        async def queue() -> tuple[bool, int]:
            queued = await dataspace_router._queue_task(task, "fictional-id")
            return queued, threading.get_ident()

        queued, loop_thread = asyncio.run(queue())

        assert queued is True
        task.delay.assert_called_once_with("fictional-id")
        assert threads and threads[0] != loop_thread

    def test_disconnect_stops_queueing_when_queue_is_unreachable(
        self, client, mock_manager, mock_registration, sent_tasks
    ):
        """Test that one failed attempt is not repeated for every publication."""
        mock_manager.iter_registrations.return_value = [mock_registration] * 3
        mock_manager.delete_connection.return_value = True
        sent_tasks.side_effect = OperationalError("[Errno 111] Connection refused")

        response = client.request(
            "DELETE",
            "/api/dataspace/connections/test-conn-12345",
            json={"unpublish_all": True},
        )

        assert response.status_code == 200
        assert sent_tasks.call_count == 1
        data = response.json()
        assert data["unpublished_count"] == 0
        assert "not started for 3 publications: the task queue is unreachable" in data["message"]

    def test_disconnect_counts_the_unpublishes_it_queued(
        self, client, mock_manager, mock_registration, sent_tasks
    ):
        """Test that the count leaves out what was not queued."""
        mock_manager.iter_registrations.return_value = [mock_registration] * 3
        mock_manager.delete_connection.return_value = True
        sent_tasks.side_effect = [None, OperationalError("[Errno 111] Connection refused")]

        response = client.request(
            "DELETE",
            "/api/dataspace/connections/test-conn-12345",
            json={"unpublish_all": True},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["unpublished_count"] == 0
        assert data["queued_count"] == 1 and data["failed_count"] == 2
        mock_manager.delete_connection.assert_not_called()
        assert "not started for 2 publications" in data["message"]

    def test_disconnect_with_every_unpublish_queued(
        self, client, mock_manager, mock_registration, sent_tasks
    ):
        """Test the count and the message when the queue is reachable."""
        mock_manager.iter_registrations.return_value = [mock_registration] * 3
        mock_manager.delete_connection.return_value = True

        response = client.request(
            "DELETE",
            "/api/dataspace/connections/test-conn-12345",
            json={"unpublish_all": True},
        )

        assert response.status_code == 200
        assert sent_tasks.call_count == 3
        data = response.json()
        assert data["unpublished_count"] == 0
        assert data["queued_count"] == 3
        assert data["status"] == "disconnecting"
        assert "Waiting for withdrawal" in data["message"]
        mock_manager.delete_connection.assert_not_called()

    @pytest.fixture
    def audit_client(self, mock_settings, mock_manager):
        """A client whose audit service records the events it is given."""
        from app.routers.dataspace import get_audit_service

        audit = MagicMock()
        app = create_test_app(mock_settings, mock_manager=mock_manager)
        app.dependency_overrides[get_audit_service] = lambda: audit
        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            yield TestClient(app, raise_server_exceptions=False), audit

    def test_unpublish_queued(self, audit_client, mock_manager, sent_tasks):
        """Test the answer when the unpublish task was queued."""
        client, audit = audit_client

        response = client.delete("/api/dataspace/publications/reg-12345")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "unpublishing"
        assert data["message"] == "Publication unpublish initiated."
        sent_tasks.assert_called_once()
        mock_manager.update_registration.assert_called_once_with(
            "reg-12345", status=RegistrationStatus.UNPUBLISHING,
            operation_id=sent_tasks.call_args.args[2]["operation_id"], error_message=None,
        )
        audit.log_event.assert_called_once()
        assert "success" not in audit.log_event.call_args.kwargs

    def test_reconnect_of_a_connection_deleted_meanwhile(
        self, client, mock_manager, mock_connection
    ):
        """Test that a connection deleted while the request waits gives 404."""
        mock_manager.get_connection.side_effect = [mock_connection, None]

        response = _request_reconnect(client)

        assert response.status_code == 404

    def test_update_of_a_publication_deleted_meanwhile(
        self, client, mock_manager, mock_registration
    ):
        """Test that a publication deleted while the request waits gives 404."""
        mock_manager.get_registration.side_effect = [mock_registration, None]

        response = _request_update(client)

        assert response.status_code == 404


class TestQueueUnreachableWithStoredRecords:
    """
    What a publication holds after its task could not be queued.

    The records are stored by a real connection manager, so that the tests
    see what a later request would read.
    """

    FORM_DATA = {"elements": {"first": True}}

    @pytest.fixture
    def manager(self, tmp_path, mock_settings):
        from app.services.dataspace.connection_manager import ConnectionManager

        mock_settings.cache_dir = tmp_path / "cache"
        with patch(
            "app.services.dataspace.connection_manager.get_settings",
            return_value=mock_settings,
        ):
            return ConnectionManager()

    @pytest.fixture
    def publication_id(self, manager):
        """A published publication."""
        connection = manager.create_connection(
            DataspaceType.SANDBOX, dtr_url="http://dtr:4003", edc_url="http://edc:8080"
        )
        registration = manager.create_registration(
            connection.connection_id,
            "urn:example:aas:1",
            "urn:example:submodel:1",
            metadata={"template_name": "Nameplate", "form_data": self.FORM_DATA},
        )
        manager.update_registration(
            registration.registration_id, status=RegistrationStatus.REGISTERED
        )
        return registration.registration_id

    @pytest.fixture
    def audit(self):
        """An audit service that records the events it is given."""
        return MagicMock()

    @pytest.fixture
    def client(self, mock_settings, manager, audit):
        from app.routers.dataspace import get_audit_service

        app = create_test_app(mock_settings, mock_manager=manager)
        app.dependency_overrides[get_audit_service] = lambda: audit
        with patch("app.routers.dataspace.get_settings", return_value=mock_settings):
            # One event loop serves every request of a test
            with TestClient(app, raise_server_exceptions=False) as client:
                yield client

    @staticmethod
    def _update(client, publication_id, form_data):
        return client.put(
            f"/api/dataspace/publications/{publication_id}",
            json={
                "connection_id": "any",
                "template_name": "Nameplate",
                "form_data": form_data,
            },
        )

    def test_update_puts_the_earlier_status_and_form_data_back(
        self, client, manager, publication_id, sent_tasks
    ):
        """Test that a publication does not stay updating with no task to end it."""
        sent_tasks.side_effect = OperationalError("[Errno 111] Connection refused")

        response = self._update(client, publication_id, {"elements": {"new": True}})

        assert response.status_code == 200
        assert response.json()["status"] == "published"
        stored = manager.get_registration(publication_id)
        assert stored.status == RegistrationStatus.REGISTERED
        assert stored.metadata["form_data"] == self.FORM_DATA

    def test_second_update_during_the_wait_for_the_queue(
        self, client, manager, publication_id, sent_tasks
    ):
        """
        Test two updates of one publication while the queue is unreachable.

        The second request arrives while the first waits for the queue. It
        must not take the status the first one stored, which is updating,
        for the earlier status and put that back.
        """
        in_queue_call = [threading.Event(), threading.Event()]
        release = [threading.Event(), threading.Event()]
        calls = []

        def unreachable(*args, **kwargs):
            number = len(calls)
            calls.append(args)
            in_queue_call[number].set()
            release[number].wait(timeout=10)
            raise OperationalError("[Errno 111] Connection refused")

        sent_tasks.side_effect = unreachable
        responses = {}

        def update(name, form_data):
            responses[name] = self._update(client, publication_id, form_data)

        first = threading.Thread(target=update, args=("first", {"elements": {"a": 1}}))
        second = threading.Thread(target=update, args=("second", {"elements": {"b": 2}}))
        first.start()
        assert in_queue_call[0].wait(timeout=10)
        second.start()
        # Give the second request the time to get as far as it can
        in_queue_call[1].wait(timeout=0.5)
        release[0].set()
        first.join(timeout=10)
        release[1].set()
        second.join(timeout=10)

        assert responses["first"].status_code == 200
        assert responses["second"].status_code == 200
        assert len(calls) == 2
        stored = manager.get_registration(publication_id)
        assert stored.status == RegistrationStatus.REGISTERED
        assert stored.metadata["form_data"] == self.FORM_DATA

    def test_update_keeps_the_status_an_earlier_task_stored_meanwhile(
        self, client, manager, publication_id, sent_tasks
    ):
        """Test that the status of a task that ended during the wait is kept."""
        manager.update_registration(publication_id, status=RegistrationStatus.UPDATING)

        def earlier_task_ends_then_unreachable(*args, **kwargs):
            manager.update_registration(
                publication_id, status=RegistrationStatus.REGISTERED
            )
            raise OperationalError("[Errno 111] Connection refused")

        sent_tasks.side_effect = earlier_task_ends_then_unreachable

        response = self._update(client, publication_id, {"elements": {"new": True}})

        assert response.status_code == 200
        assert response.json()["status"] == "published"
        stored = manager.get_registration(publication_id)
        assert stored.status == RegistrationStatus.REGISTERED
        assert stored.metadata["form_data"] == self.FORM_DATA

    def test_reconnect_puts_the_earlier_status_and_error_back(
        self, client, manager, publication_id, sent_tasks
    ):
        """Test that a connection does not stay connecting with no task to end it."""
        connection_id = manager.get_registration(publication_id).connection_id
        manager.update_connection(
            connection_id,
            status=ConnectionStatus.DEGRADED,
            error_message="Some health checks failed",
        )
        sent_tasks.side_effect = OperationalError("[Errno 111] Connection refused")

        response = client.post(f"/api/dataspace/connections/{connection_id}/reconnect")

        assert response.status_code == 200
        data = response.json()
        assert "not started: the task queue is unreachable" in data["message"]
        assert data["connection"]["status"] == "degraded"
        stored = manager.get_connection(connection_id)
        assert stored.status == ConnectionStatus.DEGRADED
        assert stored.error_message == "Some health checks failed"
        assert "progress_message" not in stored.metadata

    def test_reconnect_keeps_what_an_earlier_task_stored_meanwhile(
        self, client, manager, publication_id, sent_tasks
    ):
        """Test that the status of a task that ended during the wait is kept."""
        connection_id = manager.get_registration(publication_id).connection_id
        manager.update_connection(connection_id, status=ConnectionStatus.CONNECTING)

        def earlier_task_ends_then_unreachable(*args, **kwargs):
            manager.update_connection(connection_id, status=ConnectionStatus.CONNECTED)
            raise OperationalError("[Errno 111] Connection refused")

        sent_tasks.side_effect = earlier_task_ends_then_unreachable

        response = client.post(f"/api/dataspace/connections/{connection_id}/reconnect")

        assert response.status_code == 200
        assert response.json()["connection"]["status"] == "connected"
        assert manager.get_connection(connection_id).status == ConnectionStatus.CONNECTED

    def test_unpublish_puts_the_earlier_status_back_and_says_so(
        self, client, manager, publication_id, sent_tasks, audit
    ):
        """Test that an unpublish that was not queued is not reported as started."""
        sent_tasks.side_effect = OperationalError("[Errno 111] Connection refused")

        response = client.delete(f"/api/dataspace/publications/{publication_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "published"
        assert "not started: the task queue is unreachable" in data["message"]
        stored = manager.get_registration(publication_id)
        assert stored.status == RegistrationStatus.REGISTERED
        audit.log_event.assert_called_once()
        assert audit.log_event.call_args.kwargs["success"] is False

    def test_unpublish_of_a_publication_deleted_meanwhile(
        self, client, manager, publication_id, sent_tasks
    ):
        """Test that there is no advice to retry for a publication that is gone."""
        connection_id = manager.get_registration(publication_id).connection_id

        def deleted_then_unreachable(*args, **kwargs):
            manager.delete_connection(connection_id)
            raise OperationalError("[Errno 111] Connection refused")

        sent_tasks.side_effect = deleted_then_unreachable

        response = client.delete(f"/api/dataspace/publications/{publication_id}")

        assert response.status_code == 404

    def test_disconnect_unpublishes_more_than_a_page_of_publications(
        self, client, manager, publication_id, sent_tasks
    ):
        """Test that no active publication is deleted without an unpublish task."""
        connection_id = manager.get_registration(publication_id).connection_id
        for number in range(100):
            manager.create_registration(
                connection_id, "urn:example:aas:1", f"urn:example:submodel:more-{number}"
            )

        response = client.request(
            "DELETE",
            f"/api/dataspace/connections/{connection_id}",
            json={"unpublish_all": True},
        )

        assert response.status_code == 200
        assert response.json()["unpublished_count"] == 0
        assert response.json()["queued_count"] == 101
        assert len(manager.list_registrations(connection_id=connection_id, limit=None)) == 101
        assert sent_tasks.call_count == 101
        assert len({call.args[1][0] for call in sent_tasks.call_args_list}) == 101

    def test_unpublish_keeps_the_status_an_earlier_task_stored_meanwhile(
        self, client, manager, publication_id, sent_tasks
    ):
        """Test that the status of a task that ended during the wait is kept."""
        manager.update_registration(
            publication_id, status=RegistrationStatus.UNPUBLISHING
        )

        def earlier_task_ends_then_unreachable(*args, **kwargs):
            manager.update_registration(
                publication_id, status=RegistrationStatus.UNPUBLISHED
            )
            raise OperationalError("[Errno 111] Connection refused")

        sent_tasks.side_effect = earlier_task_ends_then_unreachable

        response = client.delete(f"/api/dataspace/publications/{publication_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "unpublished"
        assert "not started: the task queue is unreachable" in data["message"]
        stored = manager.get_registration(publication_id)
        assert stored.status == RegistrationStatus.UNPUBLISHED


def _task_imports(tree: ast.AST) -> dict[str, str]:
    """Resolve task names and module aliases to their definitions."""
    imported = {}
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if node.module == TASKS_MODULE:
                    imported[alias.asname or alias.name] = alias.name
                if node.module == TASKS_MODULE.rpartition(".")[0] and alias.name == "tasks":
                    modules.add(alias.asname or alias.name)
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == TASKS_MODULE)
    for node in ast.walk(tree):
        if modules and isinstance(node, ast.Attribute) and ast.unparse(node.value) in modules:
            imported[ast.unparse(node)] = node.attr
    return imported


TASKS_MODULE = "app.services.dataspace.tasks"
APP_ROOT = Path(dataspace_router.__file__).resolve().parents[1]
ROUTER_PATH = Path(dataspace_router.__file__).resolve()
ROUTER_TREE = ast.parse(ROUTER_PATH.read_text())


def _application_task_imports():
    """Keep only the router tree. Retain the names inspected in other modules."""
    for path in sorted(APP_ROOT.rglob("*.py")):
        tree = ROUTER_TREE if path == ROUTER_PATH else ast.parse(path.read_text())
        for name in sorted(set(_task_imports(tree).values())):
            yield path.relative_to(APP_ROOT).as_posix(), name


class TestTaskImports:
    """Every task the application imports is one the tasks module defines."""

    def test_router_imports_tasks(self):
        """The checks below must not pass because they found nothing."""
        assert _task_imports(ROUTER_TREE)

    @pytest.mark.parametrize("module, name", _application_task_imports())
    def test_imported_task_exists(self, module, name):
        """Test that the imported name is a Celery task of the tasks module."""
        from app.services.dataspace import tasks

        assert isinstance(getattr(tasks, name, None), Task), (
            f"{module} imports {name} from {TASKS_MODULE}, "
            "which defines no task of that name"
        )

    @pytest.mark.parametrize("statement, expression", [
        ("from app.services.dataspace.tasks import work as job", "job"),
        ("from app.services.dataspace import tasks as queue", "queue.work"),
        ("import app.services.dataspace.tasks as queue", "queue.work"),
        ("import app.services.dataspace.tasks", "app.services.dataspace.tasks.work"),
    ])
    def test_aliases_are_checked(self, statement, expression):
        assert _task_imports(ast.parse(f"{statement}\n{expression}()")) == {expression: "work"}

    def test_router_queues_only_with_queue_task(self):
        """Keep dispatch out of the endpoint handlers, including indirect calls."""
        for function in ROUTER_TREE.body:
            if not isinstance(function, ast.AsyncFunctionDef) or function.name == "_queue_task":
                continue
            for node in ast.walk(function):
                if isinstance(node, ast.Attribute) and node.attr in {"delay", "apply_async", "send_task"}:
                    pytest.fail(f"line {node.lineno}: {function.name} bypasses broker error handling")

    def test_every_queue_task_call_is_awaited(self):
        """Test that no route drops the coroutine, which would queue nothing."""
        def is_queue_call(node) -> bool:
            return (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "_queue_task"
            )

        calls = [node for node in ast.walk(ROUTER_TREE) if is_queue_call(node)]
        awaited = [
            node.value
            for node in ast.walk(ROUTER_TREE)
            if isinstance(node, ast.Await) and is_queue_call(node.value)
        ]

        assert calls
        assert len(awaited) == len(calls)

    def test_queued_tasks_take_the_arguments_passed(self):
        """Test each ``_queue_task(task, ...)`` against the task's signature."""
        from app.services.dataspace import tasks

        calls = [
            node
            for node in ast.walk(ROUTER_TREE)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_queue_task"
        ]
        imports = _task_imports(ROUTER_TREE)
        queued = set()

        for queue_call in calls:
            task_node, *arguments = queue_call.args
            task_name = imports[ast.unparse(task_node)]
            assert not any(isinstance(arg, ast.Starred) for arg in arguments)
            assert all(keyword.arg for keyword in queue_call.keywords)

            task = getattr(tasks, task_name)
            try:
                inspect.signature(task.run).bind(
                    *arguments, **{keyword.arg: keyword.value for keyword in queue_call.keywords}
                )
            except TypeError as error:
                pytest.fail(f"line {queue_call.lineno}: {ast.unparse(queue_call)}: {error}")
            queued.add(task_name)

        assert queued == set(imports.values())
