"""
Connection Manager - Manages dataspace connection state and persistence.

Handles connection lifecycle and persists state to cache directory for
recovery across application restarts.
"""

from __future__ import annotations

import heapq
import json
import logging
import os
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.config import get_settings
from app.services.dataspace.models import (
    AssetRegistration,
    ConnectionState,
    ConnectionStatus,
    ContractNegotiation,
    DataspaceType,
    RegistrationStatus,
    TransferProcess,
    TransferState,
)
from app.services.dataspace.record_lock import RecordLock

if TYPE_CHECKING:
    from app.services.dataspace.providers.provider_base import DataspaceProvider

logger = logging.getLogger(__name__)

# Default of an argument that leaves the stored value as it is. None clears it.
_KEEP: Any = object()


def _utc(value: datetime) -> datetime:
    # Old cache files used datetime.utcnow() without an offset.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _next_revision(previous: datetime) -> datetime:
    return max(datetime.now(timezone.utc), _utc(previous) + timedelta(microseconds=1))


def _record_key(key: str) -> bool:
    """One exact ID must identify a record, its parent and its lock slot."""
    return bool(key) and key not in (".", "..") and not any(c in key for c in "/\\\0")


def _write_json(path: Path, data: dict) -> None:
    """
    Write a record so that a reader never finds half of it.

    The backend and the worker read these files while the other writes them.
    The record goes to a second file first, which then replaces the first in
    one step.
    """
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        # A published record may hold policy or transfer credentials. Restrict
        # access at creation, including the interval before the atomic rename.
        with os.fdopen(os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
                       "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _records(directory: Path):
    # glob() can suppress directory permission and I/O errors. An unreadable
    # directory must never look like proof that a connection has no children.
    for path in directory.iterdir():
        if path.suffix == ".json":
            yield path


def _serialized(method):
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self.state_lock():
            return method(self, *args, **kwargs)
    return locked


class ConnectionManager:
    """
    Manages dataspace connection state and file storage.

    Similar pattern to magic_import.job_manager but for dataspace connections.
    Persists connection state, registrations, and negotiations to disk.
    """

    def __init__(self) -> None:
        """Initialize connection manager with cache directories."""
        self.settings = get_settings()
        self.base_dir = self.settings.cache_dir.parent / "dataspace"
        self._local = threading.local()
        self.connections_dir = self.base_dir / "connections"
        self.registrations_dir = self.base_dir / "registrations"
        self.negotiations_dir = self.base_dir / "negotiations"
        self.transfers_dir = self.base_dir / "transfers"

        # Ensure directories exist
        for dir_path in [
            self.connections_dir,
            self.registrations_dir,
            self.negotiations_dir,
            self.transfers_dir,
        ]:
            dir_path.mkdir(parents=True, exist_ok=True)

        # Provider instances cache (lazy loaded)
        self._providers: dict[str, "DataspaceProvider"] = {}

    # -------------------------------------------------------------------------
    # Connection management
    # -------------------------------------------------------------------------

    def operation(self, scope: str, record_id: str) -> RecordLock:
        """Serialize a dispatch with its worker, without locking unrelated records."""
        return RecordLock(self.base_dir, scope, record_id)

    @contextmanager
    def state_lock(self):
        """One short, reentrant storage transaction. Never await or call a provider here."""
        if getattr(self._local, "in_transaction", False):
            yield
            return
        with RecordLock(self.base_dir, "state").hold():
            self._local.in_transaction = True
            try:
                yield
            finally:
                self._local.in_transaction = False

    @asynccontextmanager
    async def async_state_lock(self):
        """Wait without blocking the loop. The short transaction itself is synchronous."""
        async with RecordLock(self.base_dir, "state"):
            self._local.in_transaction = True
            try:
                yield
            finally:
                self._local.in_transaction = False

    def create_connection(
        self,
        dataspace_type: DataspaceType,
        provider_url: str | None = None,
        dtr_url: str | None = None,
        edc_url: str | None = None,
        bpn: str | None = None,
        owner_id: str | None = None,
        metadata: dict | None = None,
    ) -> ConnectionState:
        """
        Create a new dataspace connection.

        Args:
            dataspace_type: Type of dataspace (sandbox, catena-x, etc.)
            provider_url: Provider's base URL
            dtr_url: Digital Twin Registry URL
            edc_url: EDC Connector URL
            bpn: Business Partner Number
            metadata: Additional connection metadata

        Returns:
            Created connection state
        """
        connection_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc)

        connection = ConnectionState(
            connection_id=connection_id,
            owner_id=owner_id,
            dataspace_type=dataspace_type,
            status=ConnectionStatus.DISCONNECTED,
            provider_url=provider_url,
            dtr_url=dtr_url,
            edc_url=edc_url,
            bpn=bpn,
            created_at=now,
            updated_at=now,
            metadata=metadata or {},
        )

        self._save_connection(connection)
        logger.info(
            "Created connection %s for dataspace %s",
            connection_id,
            dataspace_type.value,
        )
        return connection

    def get_connection(self, connection_id: str) -> ConnectionState | None:
        """Reads use the atomically replaced file. Only a legacy scrub is a write."""
        if not _record_key(connection_id):
            return None
        path = self.connections_dir / f"{connection_id}.json"
        try:
            connection = ConnectionState.from_dict(json.loads(path.read_text()))
            if connection.connection_id != connection_id:
                return None
            if "credentials" in (connection.metadata or {}):
                with self.state_lock():
                    connection = ConnectionState.from_dict(json.loads(path.read_text()))
                    if connection.connection_id != connection_id:
                        return None
                    connection.metadata.pop("credentials", None)
                    self._save_connection(connection)
            return connection
        except FileNotFoundError:
            return None

    @_serialized
    def update_connection(
        self,
        connection_id: str,
        status: ConnectionStatus | None = None,
        error_message: str | None = _KEEP,
        last_health_check: datetime | None = None,
        expected_updated_at: datetime | None = None,
        expected_onboarding_id: str | None = _KEEP,
        **kwargs,
    ) -> ConnectionState | None:
        """
        Update connection state.

        Args:
            connection_id: Connection to update
            status: New connection status
            error_message: Error message to store. None clears the stored
                one, and leaving it out keeps it.
            last_health_check: Timestamp of last health check
            **kwargs: Additional fields to update

        Returns:
            Updated connection state or None if not found
        """
        connection = self.get_connection(connection_id)
        if connection is None:
            return None

        if expected_updated_at is not None and connection.updated_at != expected_updated_at:
            return None

        if expected_onboarding_id is not _KEEP and (
            connection.onboarding_id != expected_onboarding_id or connection.disconnect_requested
        ):
            return None

        if status is not None:
            connection.status = status
        if error_message is not _KEEP:
            connection.error_message = error_message
        if last_health_check is not None:
            connection.last_health_check = last_health_check

        # Update any additional fields passed in kwargs
        for key, value in kwargs.items():
            if hasattr(connection, key):
                setattr(connection, key, value)

        connection.updated_at = _next_revision(connection.updated_at)
        self._save_connection(connection)

        logger.info(
            "Updated connection %s: status=%s",
            connection_id,
            connection.status.value,
        )
        return connection

    @_serialized
    def delete_connection(self, connection_id: str) -> bool:
        """
        Delete a connection and its registrations, negotiations and transfers.

        Args:
            connection_id: Connection to delete

        Returns:
            True if connection was deleted
        """
        if self.get_connection(connection_id) is None:
            return False
        parent = self.connections_dir / f"{connection_id}.json"
        # Keep the parent until all owned children are gone. A partial filesystem
        # failure leaves a discoverable connection that the caller can retry.
        try:
            for directory in (self.registrations_dir, self.negotiations_dir, self.transfers_dir):
                for path in _records(directory):
                    data = json.loads(path.read_text())
                    if data.get("connection_id") == connection_id:
                        path.unlink()
            parent.unlink()
        except (OSError, ValueError, AttributeError):
            logger.warning("Cannot finish removing connection %s", connection_id)
            return False
        self._providers.pop(connection_id, None)
        logger.info("Deleted connection %s", connection_id)
        return True

    def list_connections(
        self,
        dataspace_type: DataspaceType | None = None,
        status: ConnectionStatus | None = None,
        owner_id: str | None = None,
        limit: int | None = 50,
    ) -> list[ConnectionState]:
        """
        List connections with optional filters.

        Args:
            dataspace_type: Filter by dataspace type
            status: Filter by connection status
            limit: Maximum connections to return, or None for an ownership check

        Returns:
            List of matching connections
        """
        connections: list[ConnectionState] = []

        for conn_path in self.connections_dir.glob("*.json"):
            try:
                connection = self.get_connection(conn_path.stem)
                if connection is None:
                    continue

                # Apply filters
                if dataspace_type is not None and connection.dataspace_type != dataspace_type:
                    continue
                if status is not None and connection.status != status:
                    continue
                if owner_id is not None and connection.owner_id != owner_id:
                    continue

                connections.append(connection)

            except Exception as e:
                logger.warning("Failed to load connection %s: %s", conn_path.stem, e)

        # Sort by created_at descending
        connections.sort(key=lambda c: _utc(c.created_at), reverse=True)
        return connections[:limit]

    def _save_connection(self, connection: ConnectionState) -> None:
        """Save connection state to disk."""
        connection_path = self.connections_dir / f"{connection.connection_id}.json"
        _write_json(connection_path, connection.to_dict())

    # -------------------------------------------------------------------------
    # Asset registration management
    # -------------------------------------------------------------------------

    @_serialized
    def create_registration(
        self,
        connection_id: str,
        aas_id: str,
        submodel_id: str,
        metadata: dict | None = None,
        operation_id: str | None = None,
        *,
        registration_uuid: uuid.UUID | None = None,
    ) -> AssetRegistration:
        """
        Create a new asset registration.

        Args:
            connection_id: Parent connection ID
            aas_id: AAS identifier
            submodel_id: Submodel identifier
            metadata: Additional registration metadata
            operation_id: Current publication job
            registration_uuid: ID reserved by a caller holding the publication lock

        Returns:
            Created registration
        """
        registration_id = (registration_uuid or uuid.uuid4()).hex
        now = datetime.now(timezone.utc)

        registration = AssetRegistration(
            registration_id=registration_id,
            connection_id=connection_id,
            aas_id=aas_id,
            submodel_id=submodel_id,
            operation_id=operation_id,
            status=RegistrationStatus.PENDING,
            created_at=now,
            updated_at=now,
            metadata=metadata or {},
        )

        self._save_registration(registration)
        logger.info(
            "Created registration %s for AAS %s",
            registration_id,
            aas_id,
        )
        return registration

    def get_registration(self, registration_id: str) -> AssetRegistration | None:
        """Get a registration by ID."""
        if not _record_key(registration_id):
            return None
        reg_path = self.registrations_dir / f"{registration_id}.json"
        try:
            data = json.loads(reg_path.read_text())
        except FileNotFoundError:
            return None
        if data.get("registration_id") != registration_id:
            return None
        return AssetRegistration.from_dict(data)

    @_serialized
    def update_registration(
        self,
        registration_id: str,
        status: RegistrationStatus | None = None,
        dtr_asset_id: str | None = _KEEP,
        edc_asset_id: str | None = _KEEP,
        error_message: str | None = _KEEP,
        metadata: dict | None = None,
        operation_id: str | None = _KEEP,
        expected_updated_at: datetime | None = None,
    ) -> AssetRegistration | None:
        """
        Update registration state.

        ``metadata`` replaces the stored metadata. ``error_message`` set to
        None clears the stored one, and leaving it out keeps it.
        """
        registration = self.get_registration(registration_id)
        if registration is None:
            return None

        if expected_updated_at is not None and registration.updated_at != expected_updated_at:
            return None
        if operation_id is not _KEEP:
            registration.operation_id = operation_id
        if status is not None:
            registration.status = status
        if dtr_asset_id is not _KEEP:
            registration.dtr_asset_id = dtr_asset_id
        if edc_asset_id is not _KEEP:
            registration.edc_asset_id = edc_asset_id
        if error_message is not _KEEP:
            registration.error_message = error_message
        if metadata is not None:
            registration.metadata = metadata

        registration.updated_at = _next_revision(registration.updated_at)
        self._save_registration(registration)

        logger.info(
            "Updated registration %s: status=%s",
            registration_id,
            registration.status.value,
        )
        return registration

    def list_registrations(
        self,
        connection_id: str | None = None,
        status: RegistrationStatus | None = None,
        limit: int | None = 100,
        *,
        strict: bool = False,
        include: Callable[[AssetRegistration], bool] | None = None,
    ) -> list[AssetRegistration]:
        """Apply ownership and other filters before taking the newest records."""
        records = self.iter_registrations(connection_id, status, strict=strict)
        if include is not None:
            records = filter(include, records)

        def created(registration: AssetRegistration) -> datetime:
            return _utc(registration.created_at)

        if limit is None:
            return sorted(records, key=created, reverse=True)
        return heapq.nlargest(limit, records, key=created)

    def iter_registrations(
        self,
        connection_id: str | None = None,
        status: RegistrationStatus | None = None,
        *,
        strict: bool = False,
    ) -> Iterator[AssetRegistration]:
        """Stream validated records for callers that need no ordering or limit."""
        for reg_path in _records(self.registrations_dir):
            try:
                data = json.loads(reg_path.read_text())
                if connection_id is not None and data["connection_id"] != connection_id:
                    continue
                registration = AssetRegistration.from_dict(data)
                if strict and registration.registration_id != reg_path.stem:
                    raise ValueError("Registration identifier does not match stored record")
                if status is not None and registration.status != status:
                    continue

                yield registration

            except Exception as e:
                if strict:
                    raise
                logger.warning("Failed to load registration %s: %s", reg_path.stem, e)

    def _save_registration(self, registration: AssetRegistration) -> None:
        """Save registration to disk."""
        reg_path = self.registrations_dir / f"{registration.registration_id}.json"
        _write_json(reg_path, registration.to_dict())

    # -------------------------------------------------------------------------
    # Contract negotiation management
    # -------------------------------------------------------------------------

    @_serialized
    def create_negotiation(
        self,
        connection_id: str,
        asset_id: str,
        provider_bpn: str,
        consumer_bpn: str,
        metadata: dict | None = None,
    ) -> ContractNegotiation:
        """
        Create a new contract negotiation.

        Args:
            connection_id: Parent connection ID
            asset_id: Asset to negotiate access to
            provider_bpn: Provider's Business Partner Number
            consumer_bpn: Consumer's Business Partner Number
            metadata: Additional negotiation metadata

        Returns:
            Created negotiation
        """
        parent = self.get_connection(connection_id)
        if not parent or parent.disconnect_requested:
            raise LookupError("Connection unavailable for negotiation")

        negotiation_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc)

        negotiation = ContractNegotiation(
            negotiation_id=negotiation_id,
            connection_id=connection_id,
            asset_id=asset_id,
            provider_bpn=provider_bpn,
            consumer_bpn=consumer_bpn,
            created_at=now,
            updated_at=now,
            metadata=metadata or {},
        )

        self._save_negotiation(negotiation)
        logger.info(
            "Created negotiation %s for asset %s",
            negotiation_id,
            asset_id,
        )
        return negotiation

    def get_negotiation(self, negotiation_id: str) -> ContractNegotiation | None:
        """Get a negotiation by ID."""
        if not _record_key(negotiation_id):
            return None
        neg_path = self.negotiations_dir / f"{negotiation_id}.json"
        try:
            data = json.loads(neg_path.read_text())
        except FileNotFoundError:
            return None
        if data.get("negotiation_id") != negotiation_id:
            return None
        return ContractNegotiation.from_dict(data)

    @_serialized
    def refresh_negotiation(
        self, negotiation: ContractNegotiation, *, expected_updated_at: datetime | None = None
    ) -> bool:
        """A late provider reply must not undo cleanup or replace a newer reply."""
        existing = self.get_negotiation(negotiation.negotiation_id)
        if not existing or existing.connection_id != negotiation.connection_id:
            return False
        if expected_updated_at is not None and existing.updated_at != expected_updated_at:
            return False
        if not self.get_connection(existing.connection_id):
            return False
        negotiation.updated_at = _next_revision(existing.updated_at)
        self._save_negotiation(negotiation)
        return True

    def _save_negotiation(self, negotiation: ContractNegotiation) -> None:
        """Save negotiation to disk."""
        neg_path = self.negotiations_dir / f"{negotiation.negotiation_id}.json"
        _write_json(neg_path, negotiation.to_dict())

    # -------------------------------------------------------------------------
    # Transfer management
    # -------------------------------------------------------------------------

    def create_transfer(
        self,
        connection_id: str,
        agreement_id: str,
        asset_id: str,
        provider_bpn: str,
        consumer_bpn: str | None = None,
        transfer_type: str = "HttpData-PULL",
        data_destination: str | None = None,
        metadata: dict | None = None,
    ) -> TransferProcess:
        """
        Create a new transfer process.

        Args:
            connection_id: Parent connection ID
            agreement_id: Contract agreement ID
            asset_id: Asset to transfer
            provider_bpn: Provider's Business Partner Number
            consumer_bpn: Consumer's Business Partner Number
            transfer_type: Type of transfer (HttpData-PULL, HttpData-PUSH)
            data_destination: Where to send/receive data
            metadata: Additional transfer metadata

        Returns:
            Created transfer process
        """
        transfer_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc)

        transfer = TransferProcess(
            transfer_id=transfer_id,
            connection_id=connection_id,
            agreement_id=agreement_id,
            asset_id=asset_id,
            provider_bpn=provider_bpn,
            consumer_bpn=consumer_bpn,
            state=TransferState.INITIAL,
            transfer_type=transfer_type,
            data_destination=data_destination,
            created_at=now,
            updated_at=now,
            metadata=metadata or {},
        )

        self._save_transfer(transfer)
        logger.info(
            "Created transfer %s for asset %s (agreement %s)",
            transfer_id,
            asset_id,
            agreement_id,
        )
        return transfer

    def get_transfer(self, transfer_id: str) -> TransferProcess | None:
        """Get a transfer by ID."""
        if not _record_key(transfer_id):
            return None
        transfer_path = self.transfers_dir / f"{transfer_id}.json"
        try:
            data = json.loads(transfer_path.read_text())
        except FileNotFoundError:
            return None
        if data.get("transfer_id") != transfer_id:
            return None
        return TransferProcess.from_dict(data)

    @_serialized
    def update_transfer(
        self,
        transfer_id: str,
        state: TransferState | None = None,
        edc_transfer_id: str | None = None,
        edr_endpoint: str | None = None,
        edr_token: str | None = None,
        edr_expires_at: datetime | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
        error_message: str | None = None,
    ) -> TransferProcess | None:
        """
        Update transfer state.

        Args:
            transfer_id: Transfer to update
            state: New transfer state
            edc_transfer_id: EDC-assigned transfer ID
            edr_endpoint: Endpoint Data Reference URL
            edr_token: EDR authentication token
            edr_expires_at: EDR expiration time
            started_at: When transfer started
            completed_at: When transfer completed
            error_message: Error message if state is ERROR

        Returns:
            Updated transfer or None if not found
        """
        transfer = self.get_transfer(transfer_id)
        if transfer is None:
            return None

        # A late refusal cannot turn a completed or terminated transfer into an error.
        if state is not None and transfer.is_terminal:
            return transfer
        if state is not None:
            transfer.state = state
        if edc_transfer_id is not None:
            transfer.edc_transfer_id = edc_transfer_id
        if edr_endpoint is not None:
            transfer.edr_endpoint = edr_endpoint
        if edr_token is not None:
            transfer.edr_token = edr_token
        if edr_expires_at is not None:
            transfer.edr_expires_at = edr_expires_at
        if started_at is not None:
            transfer.started_at = started_at
        if completed_at is not None:
            transfer.completed_at = completed_at
        if error_message is not None:
            transfer.error_message = error_message

        transfer.updated_at = datetime.now(timezone.utc)
        self._save_transfer(transfer)

        logger.info(
            "Updated transfer %s: state=%s",
            transfer_id,
            transfer.state.value,
        )
        return transfer

    def list_transfers(
        self,
        connection_id: str | None = None,
        agreement_id: str | None = None,
        state: TransferState | None = None,
        limit: int = 100,
    ) -> list[TransferProcess]:
        """
        List transfers with optional filters.

        Args:
            connection_id: Filter by connection ID
            agreement_id: Filter by agreement ID
            state: Filter by transfer state
            limit: Maximum transfers to return

        Returns:
            List of matching transfers
        """
        transfers: list[TransferProcess] = []

        for transfer_path in self.transfers_dir.glob("*.json"):
            try:
                data = json.loads(transfer_path.read_text())
                transfer = TransferProcess.from_dict(data)

                if connection_id is not None and transfer.connection_id != connection_id:
                    continue
                if agreement_id is not None and transfer.agreement_id != agreement_id:
                    continue
                if state is not None and transfer.state != state:
                    continue

                transfers.append(transfer)

            except Exception as e:
                logger.warning("Failed to load transfer %s: %s", transfer_path.stem, e)

        transfers.sort(key=lambda t: t.created_at, reverse=True)
        return transfers[:limit]

    def delete_transfer(self, transfer_id: str) -> bool:
        """
        Delete a transfer record.

        Args:
            transfer_id: Transfer to delete

        Returns:
            True if transfer was deleted
        """
        if self.get_transfer(transfer_id) is None:
            return False
        transfer_path = self.transfers_dir / f"{transfer_id}.json"
        if transfer_path.exists():
            transfer_path.unlink()
            logger.info("Deleted transfer %s", transfer_id)
            return True
        return False

    def _save_transfer(self, transfer: TransferProcess) -> None:
        """Save transfer to disk."""
        transfer_path = self.transfers_dir / f"{transfer.transfer_id}.json"
        _write_json(transfer_path, transfer.to_dict())
