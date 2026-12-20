"""
Celery tasks for Dataspace connectivity background processing.

Task flow:
1. onboard_to_dataspace - Main orchestrator for establishing connection
2. publish_submodel - Legacy hydration and sandbox registration
3. health_check_all - Periodic health check for all connections
4. register_asset_task - Register sandbox identifiers
5. negotiate_contract_task - Negotiate data contract via EDC
6. sync_registrations_task - Sync registration state with DTR
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import get_settings
from app.services.dataspace.models import RegistrationStatus, DataspaceType, AuditEventType
from app.metrics import (
    dataspace_publication_duration_seconds,
    record_dataspace_publication,
)
from celery_app import celery_app

logger = logging.getLogger(__name__)


def run_async(coro):
    """Helper to run async code in sync context."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


def _skipped_while_disabled(
    task_name: str, *, scheduled: bool = False, **ids: Any
) -> dict | None:
    """
    Tell a task whether it must not run because dataspace is switched off.

    A task can be queued while dataspace is on and start after it has been
    switched off, and the periodic health check is scheduled regardless. Each
    task therefore reads the switch when it starts.

    Args:
        task_name: Name of the task, for the log
        scheduled: True for a task the scheduler starts on its own. Skipping
            it is routine while dataspace is off and is logged as such.
        **ids: Identifiers of the records the task was given

    Returns:
        None when the task may run, otherwise the result it returns unrun
    """
    from app.services import settings_service

    if settings_service.get_effective_feature_flag("dataspace_enabled"):
        return None

    logger.log(
        logging.INFO if scheduled else logging.WARNING,
        "Skipped task %s: dataspace integration is disabled (%s)",
        task_name,
        ids,
    )
    return {"skipped": True, "error": "Dataspace integration is disabled", **ids}


def get_provider_for_connection(connection):
    """
    Get the appropriate dataspace provider for a connection.

    Args:
        connection: ConnectionState object

    Returns:
        DataspaceProvider instance
    """
    from app.services.dataspace.providers import SandboxProvider, CatenaXProvider

    if connection.dataspace_type == DataspaceType.SANDBOX:
        return SandboxProvider()
    elif connection.dataspace_type == DataspaceType.CATENA_X:
        return CatenaXProvider()
    else:
        # Default to sandbox for unknown types
        logger.warning(
            "Unknown dataspace type %s, defaulting to sandbox",
            connection.dataspace_type,
        )
        return SandboxProvider()


@celery_app.task(bind=True, name="dataspace.onboard")
def onboard_to_dataspace(self, connection_id: str, *, operation_id: str | None = None) -> dict:
    """A redelivered or superseded request cannot replace a newer outcome."""
    from app.services.dataspace.connection_manager import ConnectionManager
    from app.services.dataspace.models import ConnectionStatus

    if operation_id is None:
        skipped = _skipped_while_disabled("dataspace.onboard", connection_id=connection_id)
        if skipped:
            return skipped

    manager = ConnectionManager()
    with manager.operation("reconnect", connection_id).hold():
        connection = manager.get_connection(connection_id)
        if connection is None:
            return {"error": "Connection not found", "connection_id": connection_id}
        # Only the matching revision may resume after worker loss during a
        # Vault read. Legacy jobs have no ID and can only start from CONNECTING.
        resumable = connection.status == ConnectionStatus.CONNECTING or (
            operation_id is not None and connection.status == ConnectionStatus.AUTHENTICATING
        )
        if connection.disconnect_requested or connection.onboarding_id != operation_id or not resumable:
            return {"skipped": True, "reason": "superseded", "connection_id": connection_id}
        if operation_id is not None:
            skipped = _skipped_while_disabled("dataspace.onboard", connection_id=connection_id)
            if skipped:
                manager.update_connection(
                    connection_id, expected_onboarding_id=operation_id,
                    status=ConnectionStatus.ERROR, error_message=skipped["error"], onboarding_id=None,
                )
                return skipped
        return _onboard(manager, connection, operation_id)


def _onboard(manager, connection, operation_id) -> dict:
    """Load credentials, connect and report readiness only after the health check."""
    from app.services.dataspace.health import DataspaceHealthChecker
    from app.services.dataspace.identity.vault_client import VaultClient
    from app.services.dataspace.models import ConnectionStatus
    from app.services.dataspace.providers.provider_base import DataspaceConnectionError

    settings = get_settings()
    connection_id = connection.connection_id
    start_time = time.time()
    obsolete = {"skipped": True, "reason": "superseded", "connection_id": connection_id}

    try:
        # Step 1: Update status to connecting
        logger.info("Starting onboarding for connection %s", connection_id)
        if not manager.update_connection(
            connection_id, status=ConnectionStatus.CONNECTING, expected_onboarding_id=operation_id,
        ):
            return obsolete

        # Step 2: Load secrets from Vault (if configured)
        vault = VaultClient(
            vault_url=settings.vault_url if hasattr(settings, 'vault_url') else None,
            token=settings.vault_token if hasattr(settings, 'vault_token') else None,
        )

        secrets: dict[str, Any] = {}
        if vault.is_configured:
            logger.info("Loading secrets from Vault for connection %s", connection_id)
            if not manager.update_connection(
                connection_id, status=ConnectionStatus.AUTHENTICATING, expected_onboarding_id=operation_id,
            ):
                return obsolete

            # Try to load generic credentials first, then fall back to EDC/DTR
            generic_creds = run_async(vault.get_credentials(connection_id))
            edc_creds = run_async(vault.get_edc_credentials(connection_id))
            dtr_creds = run_async(vault.get_dtr_credentials(connection_id))

            if generic_creds:
                secrets.update(generic_creds)
            if edc_creds:
                secrets.setdefault('edc_api_key', edc_creds.get('api_key'))
                if edc_creds.get('api_secret'):
                    secrets.setdefault('edc_api_secret', edc_creds.get('api_secret'))
            if dtr_creds:
                secrets.setdefault('dtr_token', dtr_creds.get('token'))
        else:
            logger.debug("Vault not configured, skipping secrets retrieval")

        if connection.dataspace_type != DataspaceType.SANDBOX:
            if not vault.is_configured:
                raise DataspaceConnectionError("Vault is required for non-sandbox environments.")
            if not secrets:
                raise DataspaceConnectionError("Missing credentials for non-sandbox environment.")

        # Step 3: Get provider and establish connection
        provider = get_provider_for_connection(connection)

        logger.info(
            "Connecting to %s dataspace using %s provider",
            connection.dataspace_type.value,
            provider.name,
        )

        # Use the provider to establish connection
        updated_connection = run_async(provider.connect(connection, secrets=secrets or None))

        # Step 4: Perform initial health check
        logger.info("Performing initial health check for connection %s", connection_id)
        health_checker = DataspaceHealthChecker()
        health_results = health_checker.check_connection(updated_connection, secrets=secrets or None)

        all_healthy = bool(health_results) and all(r.healthy for r in health_results)

        if not all_healthy:
            unhealthy = [r for r in health_results if not r.healthy]
            logger.warning(
                "Some health checks failed for connection %s: %s",
                connection_id,
                [r.component for r in unhealthy],
            )

        # Final status update
        processing_time = time.time() - start_time
        final_status = ConnectionStatus.CONNECTED if all_healthy else ConnectionStatus.DEGRADED

        if not manager.update_connection(
            connection_id, expected_onboarding_id=operation_id, onboarding_id=None,
            dtr_url=updated_connection.dtr_url, edc_url=updated_connection.edc_url,
            bpn=updated_connection.bpn, status=final_status,
            last_health_check=datetime.now(timezone.utc),
            error_message=None if all_healthy else "Some health checks failed",
        ):
            return obsolete

        logger.info(
            "Connection %s onboarding completed in %.1fs with status %s",
            connection_id,
            processing_time,
            final_status.value,
        )

        return {
            "connection_id": connection_id,
            "status": final_status.value,
            "provider": provider.name,
            "health_checks": [r.to_dict() for r in health_results],
            "processing_time_seconds": processing_time,
        }

    except Exception:
        logger.warning("Connection %s onboarding failed", connection_id)
        manager.update_connection(
            connection_id, expected_onboarding_id=operation_id, onboarding_id=None,
            status=ConnectionStatus.ERROR,
            error_message="Onboarding failed. Check the connector settings and retry.",
        )
        return {"error": "Onboarding failed", "connection_id": connection_id}


@celery_app.task(bind=True, name="dataspace.publish_submodel")
def publish_submodel(
    self,
    connection_id: str,
    publication_config: dict[str, Any],
) -> dict:
    """
    Publish a submodel to the dataspace.

    Executes the full publication flow:
    1. Hydrate submodel from form data
    2. Push to BaSyx/DTR
    3. Register in Digital Twin Registry
    4. Create EDC offer for data sharing

    Args:
        connection_id: The connection ID to use
        publication_config: Configuration dict containing:
            - template_name: Name of the template
            - template_status: Template status (published/deprecated)
            - template_version: Optional template version
            - form_data: The form data to hydrate
            - aas_id: AAS identifier
            - submodel_id: Submodel identifier
            - policy_type: Optional policy type for EDC offer
            - metadata: Optional additional metadata

    Returns:
        Result summary dictionary
    """
    skipped = _skipped_while_disabled(
        "dataspace.publish_submodel", connection_id=connection_id
    )
    if skipped is not None:
        return skipped

    from app.services.dataspace.connection_manager import ConnectionManager
    from app.services.dataspace.models import ConnectionStatus
    from app.services.fetcher import TemplateFetcherService
    from app.services.hydrator import HydratorService

    manager = ConnectionManager()
    fetcher = TemplateFetcherService()
    hydrator = HydratorService()
    start_time = time.time()

    # Load connection
    connection = manager.get_connection(connection_id)
    if connection is None:
        logger.error("Connection %s not found", connection_id)
        return {"error": "Connection not found", "connection_id": connection_id}

    if connection.status != ConnectionStatus.CONNECTED:
        logger.error("Connection %s is not connected (status: %s)", connection_id, connection.status.value)
        return {
            "error": f"Connection not connected (status: {connection.status.value})",
            "connection_id": connection_id,
        }

    # Extract config
    template_name = publication_config.get("template_name")
    template_status = publication_config.get("template_status", "published")
    template_version = publication_config.get("template_version")
    form_data = publication_config.get("form_data", {})
    aas_id = publication_config.get("aas_id")
    submodel_id = publication_config.get("submodel_id")
    metadata = publication_config.get("metadata", {})

    if not all([template_name, aas_id, submodel_id]):
        return {
            "error": "Missing required fields: template_name, aas_id, submodel_id",
            "connection_id": connection_id,
        }

    try:
        # Step 1: Fetch template bytes
        logger.info(
            "Fetching template %s for hydration",
            template_name,
        )

        try:
            template_bytes = fetcher.get_template_aasx(
                template_name,
                status=template_status,
                version=template_version,
            )
            if template_bytes is None:
                return {
                    "error": f"Template {template_name} not found",
                    "connection_id": connection_id,
                }
        except Exception as e:
            logger.error("Failed to fetch template: %s", e)
            return {
                "error": f"Template fetch failed: {e}",
                "connection_id": connection_id,
            }

        # Step 2: Hydrate submodel from form data
        logger.info(
            "Hydrating submodel %s for template %s",
            submodel_id,
            template_name,
        )

        try:
            # hydrate_submodel returns AASX bytes, but we need JSON for registration
            aas_json = hydrator.hydrate_to_json(template_bytes, form_data)
        except Exception as e:
            logger.error("Failed to hydrate submodel: %s", e)
            return {
                "error": f"Hydration failed: {e}",
                "connection_id": connection_id,
            }

        # A disconnect can start while hydration runs. Admit this legacy
        # producer under the same lock as the HTTP publication endpoint.
        with manager.state_lock():
            current = manager.get_connection(connection_id)
            if not current or current.disconnect_requested or current.status != ConnectionStatus.CONNECTED:
                return {"error": "Connection no longer available", "connection_id": connection_id}
            op = uuid.uuid4().hex
            registration = manager.create_registration(
                connection_id=connection_id, aas_id=aas_id, submodel_id=submodel_id,
                metadata=metadata, operation_id=op,
            )
        outcome = _publication_job(
            "dataspace.publish_submodel", registration.registration_id, op,
            RegistrationStatus.PENDING, data=aas_json,
        )
        if "error" in outcome or outcome.get("skipped"):
            return {"connection_id": connection_id, **outcome}
        processing_time = time.time() - start_time

        # Record metrics
        record_dataspace_publication(
            status="success",
            environment=connection.dataspace_type.value,
        )
        dataspace_publication_duration_seconds.labels(
            environment=connection.dataspace_type.value
        ).observe(processing_time)

        return {"connection_id": connection_id, **outcome, "processing_time_seconds": processing_time}

    except Exception as e:
        logger.exception("Publication failed for connection %s", connection_id)

        # Record failure metrics
        processing_time = time.time() - start_time
        record_dataspace_publication(
            status="failed",
            environment=connection.dataspace_type.value,
        )
        dataspace_publication_duration_seconds.labels(
            environment=connection.dataspace_type.value
        ).observe(processing_time)

        return {
            "error": str(e),
            "connection_id": connection_id,
        }


def _publication_job(
    task_name: str,
    registration_id: str,
    operation_id: str | None,
    expected: RegistrationStatus,
    *,
    complete_withdrawal: bool = True,
    data: dict | None = None,
) -> dict:
    """Only the current job may contact the provider or settle a publication.

    A task without an operation ID can only process a legacy record. Old
    deliveries cannot overwrite a newer request, including another PUT.
    """
    from app.services.dataspace.audit_service import AuditService
    from app.services.dataspace.connection_manager import ConnectionManager

    skipped = None
    if operation_id is None:
        skipped = _skipped_while_disabled(task_name, registration_id=registration_id)
        if skipped:
            return skipped

    manager = ConnectionManager()
    start = time.monotonic()
    withdraw = expected == RegistrationStatus.UNPUBLISHING
    obsolete = {"registration_id": registration_id, "skipped": True, "reason": "superseded"}
    with manager.operation("publication", registration_id).hold():
        record = manager.get_registration(registration_id)
        if record is None:
            return {
                "error": "Publication not found" if withdraw else "Registration not found",
                "registration_id": registration_id,
            }
        if record.operation_id != operation_id or record.status != expected:
            return obsolete
        # Re-read the flag at execution time for revisioned jobs. A worker
        # can wait behind a broker dispatch while the feature is switched off.
        if operation_id is not None:
            skipped = _skipped_while_disabled(task_name, registration_id=registration_id)
        revision = record.updated_at
        connection_id = record.connection_id
        connection = manager.get_connection(connection_id)
        failure = None
        try:
            if skipped:
                raise RuntimeError(skipped["error"])
            if connection is None:
                if expected == RegistrationStatus.PENDING:
                    raise LookupError("Parent connection not found")
                raise LookupError(f"Parent connection {connection_id} not found")
            if connection.disconnect_requested and not withdraw:
                return obsolete
            # The non-sandbox implementations do not perform a remote
            # publication or withdrawal. Never report a placeholder as an ACK.
            if connection.dataspace_type != DataspaceType.SANDBOX:
                raise RuntimeError("The provider does not support verified external publication changes")
            provider = get_provider_for_connection(connection)
            if withdraw:
                if not complete_withdrawal:
                    raise RuntimeError("Partial withdrawal is unsupported by this provider")
                result = run_async(provider.unregister_asset(connection, record))
                target = RegistrationStatus.UNPUBLISHED
            else:
                payload = data if data is not None else {
                    "aas_id": record.aas_id, "submodel_id": record.submodel_id,
                }
                result = run_async(provider.register_asset(connection, record, payload))
                target = RegistrationStatus.REGISTERED
            if (result.status != target or result.registration_id != registration_id
                    or result.connection_id != connection_id):
                raise RuntimeError("The provider did not confirm the requested publication change")
        except Exception as exc:
            failure = str(exc) or "The provider did not confirm the operation"
            saved = manager.update_registration(
                registration_id,
                status=RegistrationStatus.FAILED,
                error_message=failure,
                operation_id=None,
                expected_updated_at=revision,
            )
        else:
            saved = manager.update_registration(
                registration_id,
                status=target,
                dtr_asset_id=result.dtr_asset_id,
                edc_asset_id=result.edc_asset_id,
                error_message=None,
                operation_id=None,
                expected_updated_at=revision,
            )
        if saved is None:
            return obsolete

        if withdraw:
            AuditService().log_event(
                event_type=(
                    AuditEventType.PUBLICATION_FAILED if failure
                    else AuditEventType.PUBLICATION_UNPUBLISHED
                ),
                action="Withdrawal failed" if failure else "Provider confirmed sandbox withdrawal",
                connection_id=connection_id,
                resource_id=registration_id,
                resource_type="publication",
                actor=connection.owner_id if connection else None,
                success=failure is None,
                error_message="Withdrawal was not confirmed" if failure else None,
            )
        if failure is not None:
            return skipped or {"error": failure, "registration_id": registration_id}
        return {
            "registration_id": registration_id,
            "status": target.value,
            "dtr_asset_id": result.dtr_asset_id,
            "edc_asset_id": result.edc_asset_id,
            "processing_time_seconds": time.monotonic() - start,
        }


@celery_app.task(bind=True, name="dataspace.unpublish_publication")
def unpublish_publication_task(
    self,
    registration_id: str,
    remove_from_registry: bool = True,
    remove_from_edc: bool = True,
    operation_id: str | None = None,
) -> dict:
    """Withdraw the exact version queued by the API, preserving failed records."""
    return _publication_job(
        "dataspace.unpublish_publication", registration_id, operation_id,
        RegistrationStatus.UNPUBLISHING,
        complete_withdrawal=remove_from_registry and remove_from_edc,
    )


@celery_app.task(name="dataspace.health_check_all")
def health_check_all() -> dict:
    """
    Periodic health check for all active dataspace connections.

    Iterates through all connected connections and runs health checks.
    Updates connection status based on results.

    Returns:
        Health check summary for all connections
    """
    skipped = _skipped_while_disabled("dataspace.health_check_all", scheduled=True)
    if skipped is not None:
        return skipped

    from app.services.dataspace.connection_manager import ConnectionManager
    from app.services.dataspace.health import DataspaceHealthChecker
    from app.services.dataspace.identity.vault_client import VaultClient
    from app.services.dataspace.models import ConnectionStatus

    settings = get_settings()
    manager = ConnectionManager()
    health_checker = DataspaceHealthChecker()
    vault = VaultClient(
        vault_url=settings.vault_url if hasattr(settings, 'vault_url') else None,
        token=settings.vault_token if hasattr(settings, 'vault_token') else None,
    )

    # Get all active connections
    connections = [
        conn
        for conn in manager.list_connections()
        if conn.status in (ConnectionStatus.CONNECTED, ConnectionStatus.DEGRADED)
        and not conn.disconnect_requested and not conn.onboarding_id
    ]

    if not connections:
        logger.debug("No active connections to health check")
        return {"connections_checked": 0, "results": []}

    logger.info("Running health check for %d connections", len(connections))

    results = []
    healthy_count = 0
    unhealthy_count = 0

    for connection in connections:
        try:
            secrets: dict[str, Any] = {}
            if vault.is_configured:
                generic_creds = run_async(vault.get_credentials(connection.connection_id))
                if generic_creds:
                    secrets.update(generic_creds)
                edc_creds = run_async(vault.get_edc_credentials(connection.connection_id))
                if edc_creds:
                    secrets.setdefault('edc_api_key', edc_creds.get('api_key'))
                dtr_creds = run_async(vault.get_dtr_credentials(connection.connection_id))
                if dtr_creds:
                    secrets.setdefault('dtr_token', dtr_creds.get('token'))

            health_results = health_checker.check_connection(connection, secrets=secrets or None)
            all_healthy = bool(health_results) and all(r.healthy for r in health_results)

            # Update connection status
            new_status = ConnectionStatus.CONNECTED if all_healthy else ConnectionStatus.DEGRADED
            error_msg = None if all_healthy else "Health check failed"

            manager.update_connection(
                connection.connection_id,
                status=new_status, expected_updated_at=connection.updated_at,
                last_health_check=datetime.now(timezone.utc),
                error_message=error_msg,
            )

            if all_healthy:
                healthy_count += 1
            else:
                unhealthy_count += 1

            results.append({
                "connection_id": connection.connection_id,
                "dataspace_type": connection.dataspace_type.value,
                "healthy": all_healthy,
                "checks": [r.to_dict() for r in health_results],
            })

        except Exception:
            logger.warning(
                "Health check failed for connection %s",
                connection.connection_id,
            )
            unhealthy_count += 1

            manager.update_connection(
                connection.connection_id,
                status=ConnectionStatus.DEGRADED, expected_updated_at=connection.updated_at,
                last_health_check=datetime.now(timezone.utc),
                error_message="Health check failed",
            )

            results.append({
                "connection_id": connection.connection_id,
                "dataspace_type": connection.dataspace_type.value,
                "healthy": False,
                "error": "Health check failed",
            })

    logger.info(
        "Health check complete: %d healthy, %d unhealthy",
        healthy_count,
        unhealthy_count,
    )

    return {
        "connections_checked": len(results),
        "healthy_count": healthy_count,
        "unhealthy_count": unhealthy_count,
        "results": results,
    }


@celery_app.task(bind=True, name="dataspace.connect")
def connect_dataspace_task(self, connection_id: str) -> dict:
    """
    Establish a dataspace connection (simplified version of onboard).

    Use onboard_to_dataspace for full orchestration with secrets and health checks.
    This task provides a simpler connection flow.

    Args:
        connection_id: The connection ID to establish

    Returns:
        Result summary dictionary
    """
    skipped = _skipped_while_disabled("dataspace.connect", connection_id=connection_id)
    if skipped is not None:
        return skipped

    from app.services.dataspace.connection_manager import ConnectionManager
    from app.services.dataspace.models import ConnectionStatus

    manager = ConnectionManager()
    start_time = time.time()

    # Load connection
    connection = manager.get_connection(connection_id)
    if connection is None:
        logger.error("Connection %s not found", connection_id)
        return {"error": "Connection not found", "connection_id": connection_id}

    try:
        # Update status to connecting
        manager.update_connection(
            connection_id,
            status=ConnectionStatus.CONNECTING,
        )

        # Get provider and connect
        provider = get_provider_for_connection(connection)
        updated_connection = run_async(provider.connect(connection))

        processing_time = time.time() - start_time

        manager.update_connection(
            connection_id,
            status=updated_connection.status,
            dtr_url=updated_connection.dtr_url,
            edc_url=updated_connection.edc_url,
            bpn=updated_connection.bpn,
            last_health_check=datetime.now(timezone.utc),
        )

        logger.info(
            "Connection %s established in %.1fs",
            connection_id,
            processing_time,
        )

        return {
            "connection_id": connection_id,
            "status": updated_connection.status.value,
            "provider": provider.name,
            "processing_time_seconds": processing_time,
        }

    except Exception as e:
        logger.exception("Connection %s failed", connection_id)
        manager.update_connection(
            connection_id,
            status=ConnectionStatus.ERROR,
            error_message=str(e),
        )
        return {"error": str(e), "connection_id": connection_id}


@celery_app.task(bind=True, name="dataspace.register_asset")
def register_asset_task(self, registration_id: str, operation_id: str | None = None) -> dict:
    """Register a pending publication unless it has been superseded."""
    return _publication_job(
        "dataspace.register_asset", registration_id, operation_id, RegistrationStatus.PENDING,
    )


@celery_app.task(bind=True, name="dataspace.negotiate_contract")
def negotiate_contract_task(self, negotiation_id: str) -> dict:
    """
    Negotiate a data contract via the EDC Connector.

    Executes the negotiation flow:
    Request Catalog → Select Offer → Send Request → Await Agreement → Verify

    Args:
        negotiation_id: The negotiation ID to process

    Returns:
        Result summary dictionary
    """
    skipped = _skipped_while_disabled(
        "dataspace.negotiate_contract", negotiation_id=negotiation_id
    )
    if skipped is not None:
        return skipped

    from app.services.dataspace.connection_manager import ConnectionManager

    manager = ConnectionManager()
    start_time = time.time()

    # Load negotiation
    negotiation = manager.get_negotiation(negotiation_id)
    if negotiation is None:
        logger.error("Negotiation %s not found", negotiation_id)
        return {"error": "Negotiation not found", "negotiation_id": negotiation_id}

    # Load parent connection
    connection = manager.get_connection(negotiation.connection_id)
    if connection is None:
        logger.error("Parent connection %s not found", negotiation.connection_id)
        return {
            "error": "Parent connection not found",
            "negotiation_id": negotiation_id,
        }

    try:
        # Get provider
        provider = get_provider_for_connection(connection)

        # Build default policy if none specified
        policy = {
            "@type": "odrl:Set",
            "@id": f"policy-{negotiation_id[:8]}",
            "permission": [
                {
                    "action": "use",
                    "constraint": [],
                }
            ],
        }

        # Execute negotiation
        updated_negotiation = run_async(
            provider.negotiate_contract(connection, negotiation, policy)
        )

        processing_time = time.time() - start_time

        logger.info(
            "Negotiation %s completed in %.1fs with state %s",
            negotiation_id,
            processing_time,
            updated_negotiation.state.value,
        )

        return {
            "negotiation_id": negotiation_id,
            "status": updated_negotiation.state.value,
            "offer_id": updated_negotiation.offer_id,
            "agreement_id": updated_negotiation.agreement_id,
            "processing_time_seconds": processing_time,
        }

    except Exception as e:
        logger.exception("Negotiation %s failed", negotiation_id)
        return {"error": str(e), "negotiation_id": negotiation_id}


@celery_app.task(name="dataspace.health_check")
def health_check_task(connection_id: str | None = None) -> dict:
    """
    Health check for specific or all dataspace connections.

    If connection_id is provided, checks only that connection.
    Otherwise, delegates to health_check_all.

    Args:
        connection_id: Optional specific connection to check

    Returns:
        Health check results
    """
    skipped = _skipped_while_disabled("dataspace.health_check", connection_id=connection_id)
    if skipped is not None:
        return skipped

    if connection_id is None:
        return health_check_all()

    from app.services.dataspace.connection_manager import ConnectionManager
    from app.services.dataspace.health import DataspaceHealthChecker
    from app.services.dataspace.identity.vault_client import VaultClient
    from app.services.dataspace.models import ConnectionStatus

    settings = get_settings()
    manager = ConnectionManager()
    health_checker = DataspaceHealthChecker()
    vault = VaultClient(
        vault_url=settings.vault_url if hasattr(settings, 'vault_url') else None,
        token=settings.vault_token if hasattr(settings, 'vault_token') else None,
    )

    connection = manager.get_connection(connection_id)
    if connection is None:
        return {"error": "Connection not found", "connection_id": connection_id}

    if (connection.onboarding_id or connection.disconnect_requested or
            connection.status not in (ConnectionStatus.CONNECTED, ConnectionStatus.DEGRADED)):
        return {"skipped": True, "connection_id": connection_id}

    try:
        secrets: dict[str, Any] = {}
        if vault.is_configured:
            generic_creds = run_async(vault.get_credentials(connection.connection_id))
            if generic_creds:
                secrets.update(generic_creds)
            edc_creds = run_async(vault.get_edc_credentials(connection.connection_id))
            if edc_creds:
                secrets.setdefault('edc_api_key', edc_creds.get('api_key'))
            dtr_creds = run_async(vault.get_dtr_credentials(connection.connection_id))
            if dtr_creds:
                secrets.setdefault('dtr_token', dtr_creds.get('token'))

        health_results = health_checker.check_connection(connection, secrets=secrets or None)
        all_healthy = bool(health_results) and all(r.healthy for r in health_results)

        manager.update_connection(
            connection.connection_id,
            expected_updated_at=connection.updated_at,
            status=ConnectionStatus.CONNECTED if all_healthy else ConnectionStatus.DEGRADED,
            last_health_check=datetime.now(timezone.utc),
            error_message=None if all_healthy else "Health check failed",
        )

        return {
            "connection_id": connection.connection_id,
            "healthy": all_healthy,
            "checks": [r.to_dict() for r in health_results],
        }

    except Exception:
        logger.warning(
            "Health check failed for connection %s",
            connection.connection_id,
        )
        return {
            "connection_id": connection.connection_id,
            "healthy": False,
            "error": "Health check failed",
        }


@celery_app.task(name="dataspace.sync_registrations")
def sync_registrations_task(connection_id: str) -> dict:
    """
    Sync registration state with the Digital Twin Registry.

    Fetches current state from DTR and updates local registrations.

    Args:
        connection_id: Connection to sync registrations for

    Returns:
        Sync results
    """
    skipped = _skipped_while_disabled(
        "dataspace.sync_registrations", connection_id=connection_id
    )
    if skipped is not None:
        return skipped

    from app.services.dataspace.connection_manager import ConnectionManager

    manager = ConnectionManager()

    connection = manager.get_connection(connection_id)
    if connection is None:
        return {"error": "Connection not found", "connection_id": connection_id}

    registrations = manager.list_registrations(connection_id=connection_id)

    if not registrations:
        return {
            "connection_id": connection_id,
            "registrations_synced": 0,
            "message": "No registrations to sync",
        }

    synced_count = 0
    errors = []

    for registration in registrations:
        try:
            # For now, just verify the registration is still valid
            # Future: Query DTR to verify asset exists
            if registration.status == RegistrationStatus.REGISTERED:
                synced_count += 1

        except Exception as e:
            logger.warning(
                "Failed to sync registration %s: %s",
                registration.registration_id,
                e,
            )
            errors.append({
                "registration_id": registration.registration_id,
                "error": str(e),
            })

    return {
        "connection_id": connection_id,
        "registrations_synced": synced_count,
        "total_registrations": len(registrations),
        "errors": errors if errors else None,
    }


@celery_app.task(name="dataspace.disconnect")
def disconnect_dataspace_task(connection_id: str) -> dict:
    """
    Disconnect from a dataspace.

    Gracefully closes the connection and cleans up resources.

    Args:
        connection_id: Connection to disconnect

    Returns:
        Disconnect result
    """
    skipped = _skipped_while_disabled("dataspace.disconnect", connection_id=connection_id)
    if skipped is not None:
        return skipped

    from app.services.dataspace.connection_manager import ConnectionManager
    from app.services.dataspace.models import ConnectionStatus

    manager = ConnectionManager()

    connection = manager.get_connection(connection_id)
    if connection is None:
        return {"error": "Connection not found", "connection_id": connection_id}

    try:
        provider = get_provider_for_connection(connection)
        run_async(provider.disconnect(connection))

        manager.update_connection(
            connection_id,
            status=ConnectionStatus.DISCONNECTED,
        )

        logger.info("Connection %s disconnected", connection_id)

        return {
            "connection_id": connection_id,
            "status": "disconnected",
        }

    except Exception as e:
        logger.exception("Failed to disconnect connection %s", connection_id)
        return {
            "error": str(e),
            "connection_id": connection_id,
        }


@celery_app.task(bind=True, name="dataspace.initiate_transfer")
def initiate_transfer_task(self, transfer_id: str, provider_address: str | None = None) -> dict:
    """
    Initiate a data transfer (stub implementation).

    For sandbox connections, simulates transfer progression and provides a mock EDR.
    For non-sandbox, marks the transfer as error to avoid implying real integration.
    """
    skipped = _skipped_while_disabled(
        "dataspace.initiate_transfer", transfer_id=transfer_id
    )
    if skipped is not None:
        return skipped

    from app.services.dataspace.audit_service import AuditService
    from app.services.dataspace.connection_manager import ConnectionManager
    from app.services.dataspace.models import AuditEventType, DataspaceType, TransferState

    manager = ConnectionManager()
    audit = AuditService()

    # The sandbox transitions below are local only. Serialize them with a
    # competing stop and check the persisted result on duplicate deliveries.
    with manager.operation("transfer", transfer_id).hold(), manager.state_lock():
        transfer = manager.get_transfer(transfer_id)
        if transfer is None:
            return {"error": "Transfer not found", "transfer_id": transfer_id}
        if transfer.is_terminal:
            return {"transfer_id": transfer_id, "status": transfer.state.value}

        connection = manager.get_connection(transfer.connection_id)
        if connection is None:
            return {"error": "Connection not found", "transfer_id": transfer_id}

        if connection.dataspace_type != DataspaceType.SANDBOX:
            manager.update_transfer(
                transfer_id,
                state=TransferState.ERROR,
                error_message="Transfer simulation only available for sandbox connections.",
                completed_at=datetime.now(timezone.utc),
            )
            audit.log_event(
                event_type=AuditEventType.TRANSFER_FAILED,
                action="Transfer failed (simulation only)",
                connection_id=transfer.connection_id,
                resource_id=transfer_id,
                resource_type="transfer",
                details={"reason": "simulation_only"},
                success=False,
            )
            return {"transfer_id": transfer_id, "status": "error"}

        # Simulate transfer lifecycle
        manager.update_transfer(
            transfer_id,
            state=TransferState.PROVISIONING,
        )
        manager.update_transfer(
            transfer_id,
            state=TransferState.STARTED,
            started_at=datetime.now(timezone.utc),
        )

        edr_endpoint = f"{provider_address or 'http://sandbox-provider'}/edr/{transfer_id}"
        edr_token = f"sandbox-token-{uuid.uuid4().hex[:12]}"
        edr_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)

        manager.update_transfer(
            transfer_id,
            state=TransferState.COMPLETED,
            edr_endpoint=edr_endpoint,
            edr_token=edr_token,
            edr_expires_at=edr_expires_at,
            completed_at=datetime.now(timezone.utc),
        )

        audit.log_event(
            event_type=AuditEventType.TRANSFER_STARTED,
            action="Transfer started",
            connection_id=transfer.connection_id,
            resource_id=transfer_id,
            resource_type="transfer",
            details={"provider_address": provider_address},
        )
        audit.log_event(
            event_type=AuditEventType.TRANSFER_COMPLETED,
            action="Transfer completed",
            connection_id=transfer.connection_id,
            resource_id=transfer_id,
            resource_type="transfer",
            details={"edr_endpoint": edr_endpoint},
        )

        return {
            "transfer_id": transfer_id,
            "status": "completed",
            "edr_endpoint": edr_endpoint,
        }


@celery_app.task(bind=True, name="dataspace.terminate_transfer")
def terminate_transfer_task(self, transfer_id: str) -> dict:
    """
    Terminate a transfer (stub implementation).
    """
    skipped = _skipped_while_disabled(
        "dataspace.terminate_transfer", transfer_id=transfer_id
    )
    if skipped is not None:
        return skipped

    from app.services.dataspace.audit_service import AuditService
    from app.services.dataspace.connection_manager import ConnectionManager
    from app.services.dataspace.models import AuditEventType, TransferState

    manager = ConnectionManager()
    audit = AuditService()

    # The sandbox transitions below are local only. Serialize them with a
    # competing stop and check the persisted result on duplicate deliveries.
    with manager.operation("transfer", transfer_id).hold(), manager.state_lock():
        transfer = manager.get_transfer(transfer_id)
        if transfer is None:
            return {"error": "Transfer not found", "transfer_id": transfer_id}
        if transfer.is_terminal:
            return {"transfer_id": transfer_id, "status": transfer.state.value}

        manager.update_transfer(
            transfer_id,
            state=TransferState.TERMINATED,
            completed_at=datetime.now(timezone.utc),
        )

        audit.log_event(
            event_type=AuditEventType.TRANSFER_TERMINATED,
            action="Transfer terminated",
            connection_id=transfer.connection_id,
            resource_id=transfer_id,
            resource_type="transfer",
        )

        return {"transfer_id": transfer_id, "status": "terminated"}


@celery_app.task(bind=True, name="dataspace.update_publication")
def update_publication_task(self, registration_id: str, operation_id: str | None = None) -> dict:
    """Submit the saved registration again using the provider's registration operation."""
    return _publication_job(
        "dataspace.update_publication", registration_id, operation_id, RegistrationStatus.UPDATING,
    )
