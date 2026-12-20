# SPDX-License-Identifier: MPL-2.0
"""Exercise onboarding, negotiations, transfers and connection storage together."""

import asyncio
import json
import threading
from unittest.mock import AsyncMock, patch

import pytest
from kombu.exceptions import OperationalError

from app.dependencies import get_current_user
from app.services.dataspace import tasks
from app.services.dataspace.audit_service import AuditService
from app.services.dataspace.models import (
    AuditEventType,
    ConnectionStatus,
)

from .connection_helpers import disconnect, published


def test_cleanup_removes_transfer_but_preserves_private_audit_history(
    client, store, connection, sent_tasks
):
    transfer = store.create_transfer(connection, "agreement", "asset", "provider")
    store.update_transfer(
        transfer.transfer_id, edr_token="synthetic", edr_endpoint="https://example.test"
    )
    path = f"/api/dataspace/transfers/{transfer.transfer_id}"
    assert client.get(path + "/edr").json()["edr"]["auth_token"] == "synthetic"
    assert disconnect(client, connection).json()["status"] == "disconnected"
    assert store.get_transfer(transfer.transfer_id) is None
    entries, count = AuditService().list_entries(connection_id=connection)
    assert count == 1 and entries[0].actor == "supplier"
    client.app.dependency_overrides[get_current_user] = lambda: {"sub": "other"}
    assert client.get(f"/api/dataspace/audit/{entries[0].entry_id}").status_code == 404
    assert client.get(path + "/edr").status_code == 404
    sent_tasks.assert_not_called()


def test_detached_records_cannot_authorize_another_user(
    client, store, connection, sent_tasks
):
    transfer = store.create_transfer(connection, "agreement", "asset", "provider")
    store.update_transfer(
        transfer.transfer_id, edr_token="synthetic", edr_endpoint="https://example.test"
    )
    entry = AuditService().log_event(
        AuditEventType.PUBLICATION_STARTED,
        "started",
        connection_id=connection,
    )
    path = f"/api/dataspace/transfers/{transfer.transfer_id}"
    client.app.dependency_overrides[get_current_user] = lambda: {"sub": "other"}
    assert client.get(path + "/edr").status_code == 403
    (store.connections_dir / f"{connection}.json").unlink()
    assert client.get(path).status_code == 404
    assert client.get(path + "/edr").status_code == 404
    assert client.post(path + "/terminate").status_code == 404
    assert client.get(f"/api/dataspace/audit/{entry.entry_id}").status_code == 404
    sent_tasks.assert_not_called()


@pytest.mark.parametrize("endpoint", ["connections/{id}", "health?connection_id={id}"])
def test_waiting_for_health_does_not_block_the_api(client, connection, endpoint):
    from app.routers.dataspace import get_health_checker

    started = threading.Event()
    release = threading.Event()
    results = []

    class Checker:
        @staticmethod
        def check_connection(*args, **kwargs):
            started.set()
            assert release.wait(5)
            return []

    client.app.dependency_overrides[get_health_checker] = Checker
    url = "/api/dataspace/" + endpoint.format(id=connection)
    thread = threading.Thread(
        target=lambda: results.append(client.get(url).status_code)
    )
    thread.start()
    try:
        assert started.wait(5)
        assert client.get("/api/dataspace/environments").status_code == 200
        assert not results
    finally:
        release.set()
        thread.join(5)
    assert results == [200]


def test_contended_storage_does_not_block_unrelated_requests(client, store, sent_tasks):
    from app.services.dataspace.record_lock import RecordLock

    writer_waiting, passed = threading.Event(), threading.Event()
    original = RecordLock._acquire

    def watch(self, stream, wait):
        if self.path.name.startswith(".state-"):
            writer_waiting.set()
        return original(self, stream, wait)

    results = []

    def new_connection():
        response = client.post(
            "/api/dataspace/connections", json={"environment": "sandbox"}
        )
        results.append(response.status_code)

    def other_request():
        if client.get("/api/dataspace/environments").status_code == 200:
            passed.set()

    writer = threading.Thread(target=new_connection)
    other = threading.Thread(target=other_request)
    try:
        with store.state_lock(), patch.object(RecordLock, "_acquire", watch):
            writer.start()
            assert writer_waiting.wait(5)
            other.start()
            assert passed.wait(2)
            assert not results
    finally:
        writer.join(5)
        if other.ident:
            other.join(5)
    assert results == [201]


def test_negotiation_requires_ownership_before_provider_read(client, store, connection):
    from app.routers.dataspace import get_catalog_service

    negotiation = store.create_negotiation(connection, "asset", "provider", "consumer")
    service = AsyncMock()
    service.get_negotiation_status.return_value = negotiation
    client.app.dependency_overrides[get_catalog_service] = lambda: service
    path = f"/api/dataspace/catalog/negotiations/{negotiation.negotiation_id}"
    client.app.dependency_overrides[get_current_user] = lambda: {"sub": "other"}
    assert client.get(path).status_code == 403
    (store.connections_dir / f"{connection}.json").unlink()
    assert client.get(path).status_code == 404
    service.get_negotiation_status.assert_not_called()


def test_transfer_cannot_start_during_disconnect(client, store, connection, sent_tasks):
    published(store, connection)
    assert disconnect(client, connection).json()["status"] == "disconnecting"
    response = client.post(
        "/api/dataspace/transfers",
        json={
            "connection_id": connection,
            "agreement_id": "agreement",
            "asset_id": "urn:asset:1",
            "provider_address": "https://example.test",
        },
    )
    assert response.status_code == 409
    assert not store.list_transfers()
    sent_tasks.assert_called_once()


def test_refused_transfer_jobs_never_report_success(
    client, store, connection, sent_tasks
):
    sent_tasks.side_effect = OperationalError("refused")
    body = {
        "connection_id": connection,
        "agreement_id": "agreement",
        "asset_id": "urn:asset:1",
        "provider_address": "https://example.test",
    }
    start = client.post("/api/dataspace/transfers", json=body)
    assert start.status_code == 503 and "retry" in start.json()["message"].lower()
    [failed] = store.list_transfers()
    assert failed.state.value == "error"
    active = store.create_transfer(connection, "agreement", "asset", "provider")
    stop = client.post(f"/api/dataspace/transfers/{active.transfer_id}/terminate")
    assert stop.status_code == 503 and "retry" in stop.json()["message"].lower()
    assert store.get_transfer(active.transfer_id).state == active.state
    entries, _ = AuditService().list_entries(connection_id=connection)
    assert {e.event_type for e in entries} == {AuditEventType.TRANSFER_FAILED}
    assert len(entries) == 2 and not any(e.success for e in entries)


@pytest.mark.parametrize("detail", [False, True])
def test_legacy_credential_cleanup_keeps_event_loop_available(
    client, store, connection, detail
):
    """Removing the legacy credentials map is a serialized write."""
    from app.services.dataspace.record_lock import RecordLock

    path = store.connections_dir / f"{connection}.json"
    record = json.loads(path.read_text())
    record["metadata"]["credentials"] = {"key": "private-fixture"}
    path.write_text(json.dumps(record))
    waiting, finished = threading.Event(), threading.Event()
    acquire = RecordLock._acquire

    def observe(lock, stream, wait):
        if lock.path.name.startswith(".state-"):
            waiting.set()
        return acquire(lock, stream, wait)

    responses = []
    url = "/api/dataspace/connections" + (f"/{connection}" if detail else "")
    reader = threading.Thread(target=lambda: responses.append(client.get(url)))

    def check_progress():
        if client.get("/api/dataspace/environments").status_code == 200:
            finished.set()

    other = threading.Thread(target=check_progress)
    try:
        with store.state_lock(), patch.object(RecordLock, "_acquire", observe):
            reader.start()
            assert waiting.wait(5)
            other.start()
            assert finished.wait(2)
            assert not responses
            record["metadata"]["newer"] = "preserved"
            path.write_text(json.dumps(record))
    finally:
        reader.join(5)
        if other.ident:
            other.join(5)
    assert responses[0].status_code == 200
    assert "private-fixture" not in responses[0].text
    saved = json.loads(path.read_text())["metadata"]
    assert "credentials" not in saved and saved["newer"] == "preserved"


@pytest.fixture
def catalog(client, store):
    from app.routers.dataspace import get_catalog_service
    from app.services.dataspace.catalog_service import CatalogService

    service = CatalogService(connection_manager=store)
    edc = AsyncMock()
    edc.initiate_negotiation.return_value = {"@id": "test-provider-id"}
    client.app.dependency_overrides[get_catalog_service] = lambda: service
    with patch.object(service, "_get_edc_client", return_value=edc):
        yield edc


def negotiate(client, connection):
    return client.post(
        "/api/dataspace/catalog/negotiate",
        json={
            "connection_id": connection,
            "asset_id": "urn:test:asset",
            "offer_id": "urn:test:offer",
            "provider_address": "https://example.test",
            "policy": {},
        },
    )


def test_negotiation_refused_during_disconnect(
    client, store, connection, sent_tasks, catalog
):
    published(store, connection)
    assert disconnect(client, connection).json()["status"] == "disconnecting"
    assert negotiate(client, connection).status_code == 409
    catalog.initiate_negotiation.assert_not_awaited()
    assert not list(store.negotiations_dir.glob("*.json"))


def test_pending_negotiation_finishes_before_cleanup(
    client, store, connection, catalog
):
    from app.services.dataspace.record_lock import RecordLock

    arrived, release, waiting = threading.Event(), threading.Event(), threading.Event()
    acquire = RecordLock._acquire

    async def delayed(**kwargs):
        arrived.set()
        assert await asyncio.to_thread(release.wait, 5)
        return {"@id": "late-provider-response"}

    def observe(lock, stream, wait):
        if lock.path.name.startswith(".disconnect-"):
            waiting.set()
        return acquire(lock, stream, wait)

    catalog.initiate_negotiation.side_effect = delayed
    initiated, removed = [], []
    start = threading.Thread(
        target=lambda: initiated.append(negotiate(client, connection))
    )
    delete = threading.Thread(
        target=lambda: removed.append(disconnect(client, connection))
    )
    start.start()
    try:
        assert arrived.wait(5)
        with patch.object(RecordLock, "_acquire", observe):
            delete.start()
            assert waiting.wait(5)
            assert store.get_connection(connection) is not None
            assert not removed
    finally:
        release.set()
        start.join(5)
        if delete.ident:
            delete.join(5)
    assert initiated[0].status_code == 201
    assert removed[0].status_code == 200
    assert store.get_connection(connection) is None
    assert not list(store.negotiations_dir.glob("*.json"))


def test_late_status_cannot_restore_removed_negotiation(
    client, store, connection, catalog
):
    response = negotiate(client, connection)
    assert response.status_code == 201
    negotiation_id = response.json()["negotiation_id"]

    async def deleted_in_flight(*args):
        assert await asyncio.to_thread(store.delete_connection, connection)
        return {"state": "FINALIZED", "contractAgreementId": "late-agreement"}

    catalog.get_negotiation.side_effect = deleted_in_flight
    response = client.get(f"/api/dataspace/catalog/negotiations/{negotiation_id}")
    assert response.status_code == 404
    assert store.get_negotiation(negotiation_id) is None


def test_onboarding_refusal_and_retry_share_one_saved_record(client, store, sent_tasks):
    sent_tasks.side_effect = OperationalError("Unavailable")
    create = client.post("/api/dataspace/connections", json={"environment": "sandbox"})
    assert create.status_code == 201
    data = create.json()
    key = data["connection"]["connection_id"]
    assert data["queued"] is False
    assert data["connection"]["status"] == "failed"
    assert store.get_connection(key).status == ConnectionStatus.ERROR
    assert store.get_connection(key).error_message == data["message"]
    path = f"/api/dataspace/connections/{key}/reconnect"
    retry = client.post(path).json()
    assert retry["queued"] is False
    assert retry["connection"]["status"] == "failed"
    sent_tasks.side_effect = None
    started = client.post(path).json()
    assert started["queued"] is True
    assert started["connection"]["status"] == "configuring_edc"
    assert started["connection"]["connection_id"] == key
    assert len(store.list_connections()) == 1


def test_stale_and_disabled_onboarding_cannot_claim_success(client, store, sent_tasks):
    created = client.post(
        "/api/dataspace/connections", json={"environment": "sandbox"}
    ).json()
    key = created["connection"]["connection_id"]
    assert created["queued"]
    assert created["connection"]["status"] == "configuring_edc"
    first = sent_tasks.call_args.args[2]
    assert client.post(f"/api/dataspace/connections/{key}/reconnect").json()["queued"]
    second = sent_tasks.call_args.args[2]
    with patch.object(tasks, "get_provider_for_connection") as provider:
        assert tasks.onboard_to_dataspace.run(key, **first)["skipped"]
        assert store.get_connection(key).status == ConnectionStatus.CONNECTING
        with patch(
            "app.services.settings_service.get_effective_feature_flag",
            return_value=False,
        ):
            assert tasks.onboard_to_dataspace.run(key, **second)["skipped"]
        assert store.get_connection(key).status == ConnectionStatus.ERROR
        assert tasks.onboard_to_dataspace.run(key, **second)["skipped"]
        provider.assert_not_called()


@pytest.mark.parametrize("enabled", [False, True])
def test_redelivered_onboarding_resumes_only_its_own_authentication(
    client, store, sent_tasks, enabled
):
    """Late acknowledgement may redeliver a job after the Vault transition."""
    from app.services.dataspace.models import HealthCheckResult

    created = client.post(
        "/api/dataspace/connections", json={"environment": "sandbox"}
    ).json()
    key = created["connection"]["connection_id"]
    task_args = sent_tasks.call_args.args[2]
    store.update_connection(key, status=ConnectionStatus.AUTHENTICATING)
    with (
        patch("app.services.dataspace.identity.vault_client.VaultClient") as vault,
        patch(
            "app.services.dataspace.health.DataspaceHealthChecker.check_connection",
            return_value=[HealthCheckResult(component="dtr", healthy=True)],
        ) as probe,
        patch(
            "app.services.settings_service.get_effective_feature_flag",
            return_value=enabled,
        ),
    ):
        vault.return_value.is_configured = False
        for stale in [{}, {"operation_id": "obsolete"}]:
            assert tasks.onboard_to_dataspace.run(key, **stale)["skipped"]
            assert store.get_connection(key).status == ConnectionStatus.AUTHENTICATING
        vault.assert_not_called()
        result = tasks.onboard_to_dataspace.run(key, **task_args)
        saved = store.get_connection(key)
        assert saved.onboarding_id is None
        if enabled:
            assert result["status"] == "connected"
            assert saved.status == ConnectionStatus.CONNECTED
            probe.assert_called_once()
        else:
            assert result["skipped"] and saved.status == ConnectionStatus.ERROR
            vault.assert_not_called()
        assert tasks.onboard_to_dataspace.run(key, **task_args)["skipped"]
        assert probe.call_count == int(enabled)


def test_health_probe_finishes_before_reporting_connected(client, store, sent_tasks):
    from app.services.dataspace.models import HealthCheckResult

    created = client.post(
        "/api/dataspace/connections", json={"environment": "sandbox"}
    ).json()
    key = created["connection"]["connection_id"]
    task_args = sent_tasks.call_args.args[2]
    seen = []

    def probe(*args, **kwargs):
        seen.append(store.get_connection(key).status)
        return [HealthCheckResult(component="dtr", healthy=False)]

    with (
        patch("app.services.dataspace.identity.vault_client.VaultClient") as vault,
        patch(
            "app.services.dataspace.health.DataspaceHealthChecker.check_connection",
            probe,
        ),
    ):
        vault.return_value.is_configured = False
        result = tasks.onboard_to_dataspace.run(key, **task_args)
    assert seen == [ConnectionStatus.CONNECTING]
    assert result["status"] == "degraded"
    assert store.get_connection(key).status == ConnectionStatus.DEGRADED


def test_negotiation_cannot_be_saved_under_a_removed_or_closing_parent(
    store, connection
):
    store.update_connection(connection, disconnect_requested=True)
    with pytest.raises(LookupError):
        store.create_negotiation(connection, "asset", "provider", "consumer")
    assert store.delete_connection(connection)
    with pytest.raises(LookupError):
        store.create_negotiation(connection, "asset", "provider", "consumer")
    assert not list(store.negotiations_dir.glob("*.json"))


def test_audit_filters_before_counting_and_paging(client, store, connection):
    from app.services.dataspace.models import DataspaceType

    other = store.create_connection(DataspaceType.SANDBOX, owner_id="someone")
    audit = AuditService()
    for key in [connection, connection, other.connection_id, None]:
        audit.log_event(
            event_type=AuditEventType.PUBLICATION_STARTED,
            action="Starting publication",
            connection_id=key,
        )
    url = "/api/dataspace/audit"
    assert client.get(url + "?connection_id=").status_code == 422
    assert (
        client.get(url, params={"connection_id": other.connection_id}).status_code
        == 403
    )
    for offset in range(2):
        page = client.get(url, params={"limit": 1, "offset": offset}).json()
        assert page["total"] == 2 and page["has_more"] == (offset == 0)
        assert [e["connection_id"] for e in page["entries"]] == [connection]
    entries, _ = audit.list_entries()
    assert client.get(f"{url}/{entries[0].entry_id}").status_code == 404
    assert client.get(f"{url}/{entries[-1].entry_id}").status_code == 200
    assert client.get(url, params={"connection_id": connection}).json()["total"] == 2
    client.app.dependency_overrides[get_current_user] = lambda: {
        "sub": "no-connections"
    }
    assert client.get(url).json() == {"entries": [], "total": 0, "has_more": False}


@pytest.mark.parametrize("stop_first", [False, True])
def test_sandbox_transfer_preserves_first_terminal_result(
    store, connection, stop_first
):
    item = store.create_transfer(connection, "agreement", "asset", "provider")
    start = tasks.initiate_transfer_task.run
    stop = tasks.terminate_transfer_task.run
    first, late = (stop, start) if stop_first else (start, stop)
    expected = "terminated" if stop_first else "completed"
    assert first(item.transfer_id)["status"] == expected
    done = store.get_transfer(item.transfer_id)
    assert late(item.transfer_id)["status"] == expected
    assert first(item.transfer_id)["status"] == expected
    assert store.get_transfer(item.transfer_id) == done
    events, _ = AuditService().list_entries(connection_id=connection)
    terminal = [
        e.event_type for e in events if e.event_type != AuditEventType.TRANSFER_STARTED
    ]
    assert terminal == [
        AuditEventType.TRANSFER_TERMINATED
        if stop_first
        else AuditEventType.TRANSFER_COMPLETED
    ]


def test_rejected_start_cannot_emit_a_successful_stop(
    client, store, connection, sent_tasks
):
    from concurrent.futures import ThreadPoolExecutor

    first, stopping, release = threading.Event(), threading.Event(), threading.Event()

    def broker(task, *args, **kwargs):
        if task == "dataspace.initiate_transfer":
            first.set()
            assert stopping.wait(5)
            raise OperationalError("refused")
        assert task == "dataspace.terminate_transfer"
        stopping.set()
        assert release.wait(5)

    sent_tasks.side_effect = broker
    url = "/api/dataspace/transfers"
    body = {
        "connection_id": connection,
        "agreement_id": "agreement",
        "asset_id": "urn:asset:1",
        "provider_address": "https://example.test",
    }
    with ThreadPoolExecutor(2) as pool:
        start = pool.submit(client.post, url, json=body)
        try:
            assert first.wait(5)
            [item] = store.list_transfers()
            stop = pool.submit(client.post, f"{url}/{item.transfer_id}/terminate")
            assert start.result().status_code == 503
        finally:
            release.set()
        assert stop.result().status_code == 409
    assert tasks.terminate_transfer_task.run(item.transfer_id)["status"] == "error"
    entries, _ = AuditService().list_entries(connection_id=connection)
    assert [e.event_type for e in entries] == [AuditEventType.TRANSFER_FAILED]


def test_alternate_parent_spelling_cannot_create_untracked_children(
    client, store, connection, sent_tasks
):
    """A child must be counted under the exact ID locked by disconnect."""
    response = client.post(
        "/api/dataspace/publications",
        json={
            "connection_id": f"./{connection}",
            "template_name": "Nameplate",
            "form_data": {},
        },
    )
    assert response.status_code == 404
    assert not store.list_registrations()
    sent_tasks.assert_not_called()
    assert disconnect(client, connection).json()["status"] == "disconnected"


def test_legacy_job_cannot_repeat_a_finished_onboarding(store, connection):
    with patch.object(tasks, "_onboard") as handler:
        result = tasks.onboard_to_dataspace.run(connection)
        handler.assert_not_called()
        assert result["skipped"] and result["reason"] == "superseded"
        store.update_connection(connection, status=ConnectionStatus.AUTHENTICATING)
        assert tasks.onboard_to_dataspace.run(connection)["skipped"]
        handler.assert_not_called()
        store.update_connection(connection, status=ConnectionStatus.CONNECTING)
        tasks.onboard_to_dataspace.run(connection)
        handler.assert_called_once()


def test_contending_transfer_workers_keep_one_terminal_event(store, connection):
    from concurrent.futures import ThreadPoolExecutor

    key = store.create_transfer(
        connection, "agreement", "asset", "provider"
    ).transfer_id
    ready = threading.Barrier(2)

    def perform(task):
        ready.wait(timeout=5)
        return task.run(key)["status"]

    with ThreadPoolExecutor(2) as pool:
        start = pool.submit(perform, tasks.initiate_transfer_task)
        stop = pool.submit(perform, tasks.terminate_transfer_task)
        assert start.result() == stop.result() == store.get_transfer(key).state.value
    events, _ = AuditService().list_entries(connection_id=connection)
    assert (
        sum(
            e.event_type
            in (AuditEventType.TRANSFER_TERMINATED, AuditEventType.TRANSFER_COMPLETED)
            for e in events
        )
        == 1
    )
