# SPDX-License-Identifier: MPL-2.0
"""Drive the routes, saved records, broker boundary and Celery task bodies together."""

import asyncio
import json
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError

from app.dependencies import get_current_user
from app.services.dataspace import tasks
from app.services.dataspace.audit_service import AuditService
from app.services.dataspace.connection_manager import ConnectionManager
from app.services.dataspace.models import (
    AuditEventType,
    ConnectionStatus,
    DataspaceType,
    RegistrationStatus,
)
from app.services.dataspace.providers import SandboxProvider

from .test_router import create_test_app


@pytest.fixture
def store(mock_settings):
    with (
        patch(
            "app.services.dataspace.connection_manager.get_settings",
            return_value=mock_settings,
        ),
        patch(
            "app.services.dataspace.audit_service.get_settings",
            return_value=mock_settings,
        ),
        patch(
            "app.services.settings_service.get_effective_feature_flag",
            return_value=True,
        ),
        patch("app.routers.dataspace.get_settings", return_value=mock_settings),
    ):
        yield ConnectionManager()


@pytest.fixture
def client(mock_settings, store):
    app = create_test_app(mock_settings, mock_manager=store)
    app.dependency_overrides[get_current_user] = lambda: {"sub": "supplier"}
    with TestClient(app) as client:
        yield client


@pytest.fixture
def connection(store):
    connection = store.create_connection(DataspaceType.SANDBOX, owner_id="supplier")
    store.update_connection(connection.connection_id, status=ConnectionStatus.CONNECTED)
    return connection.connection_id


def published(store, connection):
    item = store.create_registration(connection, "urn:test:aas", "urn:test:submodel")
    store.update_registration(
        item.registration_id,
        status=RegistrationStatus.REGISTERED,
        dtr_asset_id="dtr-test",
        edc_asset_id="edc-test",
    )
    return item.registration_id


def disconnect(client, connection, **options):
    return client.request(
        "DELETE",
        f"/api/dataspace/connections/{connection}",
        json={"unpublish_all": True, **options},
    )


def run_job(call):
    name, args, kwargs = call.args
    return {
        "dataspace.unpublish_publication": tasks.unpublish_publication_task,
        "dataspace.register_asset": tasks.register_asset_task,
        "dataspace.update_publication": tasks.update_publication_task,
    }[name].run(*args, **kwargs)


def test_late_worker_confirms_withdrawal_before_deletion(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    start = disconnect(client, connection).json()
    assert start["unpublished_count"] == 0
    assert start["queued_count"] == start["pending_count"] == 1
    assert start["status"] == "disconnecting"
    assert store.get_connection(connection).disconnect_requested
    assert store.get_registration(publication).status == RegistrationStatus.UNPUBLISHING
    assert not AuditService().list_entries(
        event_type=AuditEventType.CONNECTION_DISCONNECTED
    )[1]
    poll = disconnect(client, connection, finalize_only=True).json()
    assert poll["pending_count"] == 1 and poll["queued_count"] == 0
    assert sent_tasks.call_count == 1
    assert run_job(sent_tasks.call_args)["status"] == "unpublished"
    item = store.get_registration(publication)
    assert item.dtr_asset_id is None and item.edc_asset_id is None
    final = disconnect(client, connection, finalize_only=True).json()
    assert final["status"] == "disconnected" and final["unpublished_count"] == 1
    assert store.get_connection(connection) is None
    assert store.get_registration(publication) is None
    events, _ = AuditService().list_entries(connection_id=connection)
    assert [entry.event_type.value for entry in reversed(events)] == [
        "connection_disconnect_requested",
        "publication_unpublished",
        "connection_disconnected",
    ]


def test_partial_outage_retries_only_unconfirmed_records(
    client, store, connection, sent_tasks
):
    ids = {published(store, connection) for _ in range(3)}
    sent_tasks.side_effect = [None, OperationalError("unreachable")]
    data = disconnect(client, connection).json()
    assert data["queued_count"] == 1 and data["unpublished_count"] == 0
    assert data["failed_count"] == 2 and sent_tasks.call_count == 2
    assert all(store.get_registration(key) for key in ids)
    done = run_job(sent_tasks.call_args_list[0])
    assert done["status"] == "unpublished"
    sent_tasks.reset_mock(side_effect=True)
    data = disconnect(client, connection).json()
    assert data["queued_count"] == 2 and data["unpublished_count"] == 1
    assert {call.args[1][0] for call in sent_tasks.call_args_list} == ids - {
        done["registration_id"]
    }
    for call in sent_tasks.call_args_list:
        assert run_job(call)["status"] == "unpublished"
    assert disconnect(client, connection).json()["unpublished_count"] == 3
    assert sent_tasks.call_count == 2


def test_provider_failure_preserves_targets_and_can_retry(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    disconnect(client, connection)
    with patch.object(
        SandboxProvider, "unregister_asset", side_effect=RuntimeError("offline")
    ):
        assert "error" in run_job(sent_tasks.call_args)
    poll = disconnect(client, connection, finalize_only=True).json()
    assert poll["failed_count"] == 1 and poll["unpublished_count"] == 0
    assert sent_tasks.call_count == 1
    item = store.get_registration(publication)
    assert item.status == RegistrationStatus.FAILED
    assert item.dtr_asset_id == "dtr-test" and item.edc_asset_id == "edc-test"
    failure, count = AuditService().list_entries(
        event_type=AuditEventType.PUBLICATION_FAILED
    )
    assert count == 1 and not failure[0].success
    assert disconnect(client, connection).json()["queued_count"] == 1
    assert run_job(sent_tasks.call_args)["status"] == "unpublished"
    assert (
        disconnect(client, connection, finalize_only=True).json()["status"]
        == "disconnected"
    )


def test_publication_cannot_enter_during_disconnect(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    started, release = threading.Event(), threading.Event()

    def hold(*args, **kwargs):
        started.set()
        assert release.wait(5)

    sent_tasks.side_effect = hold
    thread = threading.Thread(target=disconnect, args=(client, connection))
    thread.start()
    try:
        assert started.wait(5)
        body = {
            "connection_id": connection,
            "template_name": "Nameplate",
            "form_data": {},
        }
        assert client.post("/api/dataspace/publications", json=body).status_code == 409
        assert (
            client.post(
                f"/api/dataspace/connections/{connection}/reconnect"
            ).status_code
            == 409
        )
    finally:
        release.set()
        thread.join(5)
    assert (
        client.put(f"/api/dataspace/publications/{publication}", json=body).status_code
        == 409
    )
    assert len(store.list_registrations(connection_id=connection)) == 1
    assert sent_tasks.call_count == 1


def test_other_owner_cannot_queue_or_finish(client, store, connection, sent_tasks):
    publication = published(store, connection)
    client.app.dependency_overrides[get_current_user] = lambda: {"sub": "other"}
    assert disconnect(client, connection).status_code == 403
    assert disconnect(client, connection, finalize_only=True).status_code == 403
    assert (
        client.delete(f"/api/dataspace/publications/{publication}").status_code == 403
    )
    sent_tasks.assert_not_called()
    assert store.get_registration(publication).status == RegistrationStatus.REGISTERED


def test_old_update_cannot_republish_after_withdrawal(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    path = f"/api/dataspace/publications/{publication}"
    body = {"connection_id": connection, "template_name": "Nameplate", "form_data": {}}
    assert client.put(path, json=body).status_code == 200
    old_update = sent_tasks.call_args
    assert client.delete(path).json()["queued"]
    withdrawal = sent_tasks.call_args
    assert run_job(withdrawal)["status"] == "unpublished"
    with patch("app.services.dataspace.tasks.get_provider_for_connection") as provider:
        assert run_job(old_update)["skipped"]
        assert run_job(withdrawal)["skipped"]
        provider.assert_not_called()
    assert store.get_registration(publication).status == RegistrationStatus.UNPUBLISHED
    assert client.put(path, json=body).status_code == 409


def test_same_status_different_revision_and_disabled_job(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    path = f"/api/dataspace/publications/{publication}"
    body = {"connection_id": connection, "template_name": "Nameplate", "form_data": {}}
    assert client.put(path, json=body).status_code == 200
    old = sent_tasks.call_args
    assert (
        client.put(path, json={**body, "form_data": {"new": True}}).status_code == 200
    )
    with (
        patch(
            "app.services.settings_service.get_effective_feature_flag",
            return_value=False,
        ),
        patch("app.services.dataspace.tasks.get_provider_for_connection") as provider,
    ):
        assert run_job(old)["skipped"]
        assert store.get_registration(publication).status == RegistrationStatus.UPDATING
        assert run_job(sent_tasks.call_args)["skipped"]
        provider.assert_not_called()
    stored = store.get_registration(publication)
    assert stored.status == RegistrationStatus.FAILED
    assert "disabled" in stored.error_message and stored.metadata["form_data"] == {
        "new": True
    }


@pytest.mark.parametrize("env", [DataspaceType.CATENA_X, DataspaceType.MANUFACTURING_X])
def test_placeholder_never_confirms_remote_withdrawal(client, store, sent_tasks, env):
    connection = store.create_connection(env, owner_id="supplier").connection_id
    publication = published(store, connection)
    store.update_connection(connection, status=ConnectionStatus.CONNECTED)
    body = {"connection_id": connection, "template_name": "Nameplate", "form_data": {}}
    path = f"/api/dataspace/publications/{publication}"
    assert client.post("/api/dataspace/publications", json=body).status_code == 409
    assert client.put(path, json=body).status_code == 409
    assert client.delete(path).status_code == 409
    assert disconnect(client, connection).status_code == 409
    assert not store.get_connection(connection).disconnect_requested
    sent_tasks.assert_not_called()
    assert store.get_registration(publication).status == RegistrationStatus.REGISTERED
    # A worker must also fail closed on a previously queued command.
    store.update_registration(
        publication, status=RegistrationStatus.UNPUBLISHING, operation_id="old"
    )
    with patch("app.services.dataspace.tasks.get_provider_for_connection") as provider:
        assert "error" in tasks.unpublish_publication_task.run(
            publication, operation_id="old"
        )
        provider.assert_not_called()
    assert store.get_registration(publication).status == RegistrationStatus.FAILED


def test_single_withdrawal_needs_provider_acknowledgement(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    path = f"/api/dataspace/publications/{publication}"
    assert client.delete(path).json()["queued"] is True
    provider_result = store.get_registration(publication)
    provider_result.status = RegistrationStatus.REGISTERED
    with patch.object(
        SandboxProvider, "unregister_asset", new=AsyncMock(return_value=provider_result)
    ):
        assert "error" in run_job(sent_tasks.call_args)
    assert store.get_registration(publication).status == RegistrationStatus.FAILED
    assert client.delete(path).json()["queued"] is True
    assert run_job(sent_tasks.call_args)["status"] == "unpublished"


def test_finalize_cannot_start_or_force_a_disconnect(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    assert (
        disconnect(client, connection, finalize_only=True, force=True).status_code
        == 409
    )
    assert not store.get_connection(connection).disconnect_requested
    sent_tasks.assert_not_called()
    assert (
        disconnect(client, connection, force=True).json()["status"] == "disconnecting"
    )
    poll = disconnect(client, connection, finalize_only=True, force=True).json()
    assert poll["pending_count"] == 1
    assert store.get_registration(publication)
    sent_tasks.assert_called_once()


def test_explicit_retry_supersedes_lost_job_without_double_withdrawal(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    path = f"/api/dataspace/publications/{publication}"
    assert client.delete(path).json()["queued"]
    lost = sent_tasks.call_args
    sent_tasks.side_effect = OperationalError("temporary outage")
    denied = client.delete(path).json()
    assert not denied["queued"] and denied["status"] == "unpublishing"
    assert not denied["already_withdrawn"]
    assert (
        store.get_registration(publication).operation_id == lost.args[2]["operation_id"]
    )
    sent_tasks.reset_mock(side_effect=True)
    assert client.delete(path).json()["queued"]
    with patch("app.services.dataspace.tasks.get_provider_for_connection") as provider:
        assert run_job(lost)["skipped"]
        provider.assert_not_called()
    assert run_job(sent_tasks.call_args)["status"] == "unpublished"
    previous = client.delete(path).json()
    assert previous["already_withdrawn"] and not previous["queued"]
    sent_tasks.assert_called_once()


@pytest.mark.parametrize("target", ["remove_from_registry", "remove_from_edc"])
def test_partial_withdrawal_is_never_silently_expanded(
    client, store, connection, sent_tasks, target
):
    publication = published(store, connection)
    path = f"/api/dataspace/publications/{publication}"
    assert client.request("DELETE", path, json={target: False}).status_code == 422
    assert store.get_registration(publication).status == RegistrationStatus.REGISTERED
    sent_tasks.assert_not_called()


def test_broker_failure_cannot_restore_an_old_payload_over_newer_work(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)

    def advance_then_fail(*args, **kwargs):
        store.update_registration(
            publication,
            operation_id="newer",
            status=RegistrationStatus.UPDATING,
            metadata={"form_data": {"latest": 1}},
        )
        raise OperationalError("offline")

    sent_tasks.side_effect = advance_then_fail
    path = f"/api/dataspace/publications/{publication}"
    payload = {
        "connection_id": connection,
        "template_name": "Nameplate",
        "form_data": {},
    }
    assert client.put(path, json=payload).status_code == 200
    assert store.get_registration(publication).operation_id == "newer"
    assert not client.delete(path).json()["queued"]
    saved = store.get_registration(publication)
    assert saved.operation_id == "newer" and saved.status == RegistrationStatus.UPDATING
    assert saved.metadata["form_data"] == {"latest": 1}


def test_disabled_jobs_settle_only_current_operations_without_contact(
    client, store, connection, sent_tasks
):
    body = {"connection_id": connection, "template_name": "Nameplate", "form_data": {}}
    published_id = client.post("/api/dataspace/publications", json=body).json()[
        "publication"
    ]["publication_id"]
    publication = published(store, connection)
    assert client.delete(f"/api/dataspace/publications/{publication}").json()["queued"]
    with (
        patch(
            "app.services.settings_service.get_effective_feature_flag",
            return_value=False,
        ),
        patch("app.services.dataspace.tasks.get_provider_for_connection") as provider,
    ):
        for job in sent_tasks.call_args_list:
            assert run_job(job)["skipped"]
        provider.assert_not_called()
    for key in (publication, published_id):
        record = store.get_registration(key)
        assert record.status == RegistrationStatus.FAILED
        assert record.operation_id is None
    assert store.get_registration(publication).dtr_asset_id == "dtr-test"


def test_reconnect_outage_never_overwrites_a_newer_error(
    client, store, connection, sent_tasks
):
    def advanced(*args, **kwargs):
        store.update_connection(
            connection,
            status=ConnectionStatus.ERROR,
            error_message="later failure",
            metadata={"progress_message": "new attempt"},
        )
        raise OperationalError("offline")

    sent_tasks.side_effect = advanced
    assert (
        client.post(f"/api/dataspace/connections/{connection}/reconnect").status_code
        == 200
    )
    saved = store.get_connection(connection)
    assert (
        saved.status == ConnectionStatus.ERROR
        and saved.error_message == "later failure"
    )
    assert saved.metadata["progress_message"] == "new attempt"


def test_mixed_legacy_dates_keep_revision_order(store, connection):
    publication = published(store, connection)
    for folder, key in [
        (store.connections_dir, connection),
        (store.registrations_dir, publication),
    ]:
        path = folder / f"{key}.json"
        data = json.loads(path.read_text())
        data["updated_at"] = "2030-01-02T03:04:05"
        path.write_text(json.dumps(data))
    for saved in [
        store.update_connection(connection),
        store.update_registration(publication),
    ]:
        assert saved.updated_at.tzinfo is not None
        assert saved.updated_at.replace(tzinfo=None) > datetime(2030, 1, 2, 3, 4, 5)


def test_authenticated_claims_cannot_take_an_ownerless_connection(
    client, store, sent_tasks
):
    other = store.create_connection(DataspaceType.SANDBOX)
    assert disconnect(client, other.connection_id).status_code == 403
    assert store.get_connection(other.connection_id)
    sent_tasks.assert_not_called()


def test_incomplete_user_cannot_discard_records(client, store, connection, sent_tasks):
    client.app.dependency_overrides[get_current_user] = lambda: {"name": "unknown"}
    assert disconnect(client, connection).status_code == 403
    assert store.get_connection(connection)
    sent_tasks.assert_not_called()


def test_incomplete_snapshot_cannot_remove_the_parent(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    (store.registrations_dir / f"{publication}.json").write_text("bad record")
    assert disconnect(client, connection).status_code == 500
    assert store.get_connection(connection)
    sent_tasks.assert_not_called()


def test_refused_deletion_retains_the_parent_for_a_retry(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    store.update_registration(publication, status=RegistrationStatus.UNPUBLISHED)
    target = store.registrations_dir / f"{publication}.json"
    original = Path.unlink

    def denied(path, *args, **kwargs):
        if path == target:
            raise PermissionError("locked")
        return original(path, *args, **kwargs)

    with patch.object(Path, "unlink", denied):
        assert disconnect(client, connection).status_code == 500
    assert store.get_connection(connection) and store.get_registration(publication)
    assert disconnect(client, connection).json()["status"] == "disconnected"
    sent_tasks.assert_not_called()


def test_worker_lock_crosses_processes_and_releases_on_cancellation(store):
    """A second process uses the same slot even when the JSON file is replaced."""
    from app.services.dataspace.record_lock import RecordLock

    code = """
import importlib.util
import sys
from pathlib import Path
spec = importlib.util.spec_from_file_location('record_lock', sys.argv[1])
locks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(locks)
with locks.RecordLock(Path(sys.argv[2]), 'publication', 'one').hold():
    print('locked', flush=True)
    sys.stdin.readline()
"""

    async def verify():
        worker = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            code,
            sys.modules[RecordLock.__module__].__file__,
            str(store.base_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        try:
            assert await asyncio.wait_for(worker.stdout.readline(), 5) == b"locked\n"
            contested = store.operation("publication", "one")
            waiter = asyncio.create_task(contested.__aenter__())
            # Schedule a full turn. The holder answers only when we release it.
            await asyncio.sleep(0)
            assert not waiter.done()
            async with store.operation("publication", "two"):
                assert not waiter.done()
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            assert contested.stream.closed
        finally:
            worker.stdin.close()
            try:
                await asyncio.wait_for(worker.wait(), 5)
            except TimeoutError:
                worker.kill()
                await worker.wait()
                raise
        assert worker.returncode == 0
        async with asyncio.timeout(2):
            async with store.operation("publication", "one"):
                pass

    asyncio.run(verify())


def test_worker_result_cannot_overwrite_a_newer_revision(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    path = f"/api/dataspace/publications/{publication}"
    payload = {
        "connection_id": connection,
        "template_name": "Nameplate",
        "form_data": {},
    }
    assert client.put(path, json=payload).status_code == 200

    async def later_write(parent, registration, data):
        store.update_registration(
            publication,
            operation_id=None,
            status=RegistrationStatus.UNPUBLISHED,
            edc_asset_id=None,
            dtr_asset_id=None,
        )
        registration.status = RegistrationStatus.REGISTERED
        return registration

    with patch.object(SandboxProvider, "register_asset", side_effect=later_write):
        assert run_job(sent_tasks.call_args)["skipped"]
    saved = store.get_registration(publication)
    assert saved.status == RegistrationStatus.UNPUBLISHED
    assert saved.dtr_asset_id is None and saved.edc_asset_id is None


def test_broker_error_does_not_expose_connection_string(
    client, store, connection, sent_tasks, caplog
):
    publication = published(store, connection)
    sent_tasks.side_effect = OperationalError(
        "redis://somebody:private-test-value@example.invalid"
    )
    result = client.delete(f"/api/dataspace/publications/{publication}")
    assert not result.json()["queued"]
    assert "private-test-value" not in result.text + caplog.text


def test_unreadable_scan_never_means_empty(client, store, connection, sent_tasks):
    import os

    registration = published(store, connection)
    scan = os.scandir
    listing = os.listdir

    def block(fn):
        def read(path):
            if str(path) == str(store.registrations_dir):
                raise PermissionError("storage unavailable")
            return fn(path)

        return read

    with patch("os.scandir", block(scan)), patch("os.listdir", block(listing)):
        assert disconnect(client, connection).status_code == 500
    assert not store.get_connection(connection).disconnect_requested
    assert store.get_registration(registration).status == RegistrationStatus.REGISTERED
    sent_tasks.assert_not_called()
    assert disconnect(client, connection).json()["queued_count"] == 1
    assert run_job(sent_tasks.call_args)["status"] == "unpublished"
    assert (
        disconnect(client, connection, finalize_only=True).json()["status"]
        == "disconnected"
    )


@pytest.mark.parametrize(
    "kind", ["registrations_dir", "negotiations_dir", "transfers_dir"]
)
def test_failed_cleanup_scan_preserves_parent(store, connection, kind):
    import os

    target = getattr(store, kind)
    scan, listing = os.scandir, os.listdir

    def block(fn):
        def read(path):
            if str(path) == str(target):
                raise PermissionError("directory denied")
            return fn(path)

        return read

    with patch("os.scandir", block(scan)), patch("os.listdir", block(listing)):
        assert not store.delete_connection(connection)
    assert store.get_connection(connection)
    assert store.delete_connection(connection)


def test_update_distinguishes_queue_refusal_from_a_successful_retry(
    client, store, connection, sent_tasks
):
    publication = published(store, connection)
    payload = {
        "connection_id": connection,
        "template_name": "Nameplate",
        "form_data": {"a": 42},
    }
    path = f"/api/dataspace/publications/{publication}"
    sent_tasks.side_effect = OperationalError("refused")
    refused = client.put(path, json=payload).json()
    assert not refused["queued"] and "retry" in refused["message"].lower()
    assert refused["status"] == "published"
    assert "form_data" not in store.get_registration(publication).metadata
    sent_tasks.reset_mock(side_effect=True)
    retry = client.put(path, json=payload).json()
    assert retry["queued"] and retry["status"] == "updating"
    assert run_job(sent_tasks.call_args)["status"] == "registered"
    assert store.get_registration(publication).metadata["form_data"] == {"a": 42}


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
    start = threading.Thread(target=lambda: initiated.append(negotiate(client, connection)))
    delete = threading.Thread(target=lambda: removed.append(disconnect(client, connection)))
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


def test_stale_and_disabled_onboarding_cannot_claim_success(
    client, store, sent_tasks
):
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


def test_health_probe_finishes_before_reporting_connected(
    client, store, sent_tasks
):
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
        patch("app.services.dataspace.health.DataspaceHealthChecker.check_connection", probe),
    ):
        vault.return_value.is_configured = False
        result = tasks.onboard_to_dataspace.run(key, **task_args)
    assert seen == [ConnectionStatus.CONNECTING]
    assert result["status"] == "degraded"
    assert store.get_connection(key).status == ConnectionStatus.DEGRADED

def test_negotiation_cannot_be_saved_under_a_removed_or_closing_parent(store, connection):
    store.update_connection(connection, disconnect_requested=True)
    with pytest.raises(LookupError):
        store.create_negotiation(connection, "asset", "provider", "consumer")
    assert store.delete_connection(connection)
    with pytest.raises(LookupError):
        store.create_negotiation(connection, "asset", "provider", "consumer")
    assert not list(store.negotiations_dir.glob("*.json"))
