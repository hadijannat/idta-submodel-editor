"""
Tests for the CatalogService.

Tests catalog search, provider listing, and negotiation initiation.
"""

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.config import Settings
from app.services.dataspace.catalog_service import (
    CatalogOffer,
    CatalogService,
    CatalogServiceError,
    ProviderInfo,
)
from app.services.dataspace.models import (
    ConnectionStatus,
    ContractNegotiation,
    ContractState,
)


class TestCatalogServiceSearch:
    """Tests for CatalogService.search_catalog()."""

    @pytest.fixture
    def mock_edc_client(self):
        """Create a mocked TractusXClient for catalog operations."""
        client = MagicMock()
        client.request_catalog = AsyncMock(
            return_value={
                "@type": "dcat:Catalog",
                "dcat:dataset": [
                    {
                        "@id": "urn:asset:test-1",
                        "odrl:hasPolicy": {
                            "@id": "offer-001",
                            "@type": "odrl:Offer",
                        },
                        "https://w3id.org/edc/v0.0.1/ns/properties": {
                            "name": "Test Asset 1",
                            "contenttype": "application/json",
                        },
                    },
                    {
                        "@id": "urn:asset:test-2",
                        "odrl:hasPolicy": {
                            "@id": "offer-002",
                            "@type": "odrl:Offer",
                        },
                        "https://w3id.org/edc/v0.0.1/ns/properties": {
                            "name": "Test Asset 2",
                        },
                    },
                ],
                "dcat:service": {
                    "dcat:endpointUrl": "http://provider:8080/api/v1/dsp",
                },
            }
        )
        return client

    @pytest.fixture
    def mock_connection_manager(self, sample_connection_state):
        """Create mocked connection manager for catalog service."""
        manager = MagicMock()
        # Return a connected connection
        sample_connection_state.status = ConnectionStatus.CONNECTED
        sample_connection_state.edc_url = "http://edc:8080"
        manager.get_connection.return_value = sample_connection_state
        manager.base_dir = MagicMock()
        manager.base_dir.__truediv__ = MagicMock(return_value=MagicMock())
        return manager

    @pytest.fixture
    def catalog_settings(self):
        settings = Settings(
            edc_api_key="test-api-key",
            edc_control_plane_url="http://edc:8080/",
            edc_allowed_provider_urls=("https://provider.test/dsp",),
            _env_file=None,
        )
        with patch("app.services.dataspace.catalog_service.get_settings", return_value=settings):
            yield settings

    @pytest.fixture
    def catalog_service(self, mock_connection_manager, temp_dataspace_dir, catalog_settings):
        mock_connection_manager.base_dir = temp_dataspace_dir
        return CatalogService(connection_manager=mock_connection_manager)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "endpoint", ["https://edc:8080", "http://other:8080", "http://edc:8080/new", ""]
    )
    async def test_rotated_endpoint_cannot_receive_the_deployment_key(self, catalog_service, endpoint):
        catalog_service.settings.edc_control_plane_url = endpoint
        with patch("app.services.dataspace.catalog_service.TractusXClient") as client:
            with pytest.raises(CatalogServiceError, match="endpoint changed"):
                await catalog_service._get_edc_client("test-conn-001", "https://provider.test/dsp")
            client.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("suffix", [" ", "\n", "\x00", "é"])
    async def test_bad_management_key_fails_before_client_creation(self, catalog_service, suffix, caplog):
        catalog_service.settings.edc_api_key += suffix
        with patch("app.services.dataspace.catalog_service.TractusXClient") as client:
            with pytest.raises(CatalogServiceError, match="key") as exc:
                await catalog_service._get_edc_client("test-conn-001", "https://provider.test/dsp")
            client.assert_not_called()
        assert "test-api-key" not in str(exc.value) + caplog.text

    @pytest.mark.asyncio
    async def test_metadata_cannot_supply_a_management_key(self, catalog_service):
        catalog_service.settings.edc_api_key = None
        connection = catalog_service.conn_manager.get_connection.return_value
        connection.metadata["edc_api_key"] = "stale-test-value"
        with patch("app.services.dataspace.catalog_service.TractusXClient") as client:
            with pytest.raises(CatalogServiceError, match="key"):
                await catalog_service.search_catalog("id", "https://provider.test/dsp")
            client.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("operation", ["search", "negotiate", "refresh"])
    @pytest.mark.parametrize("allowed", [(), ("https://provider.test/dsp/v2",)])
    async def test_unapproved_provider_never_reaches_management_api(self, catalog_service, operation, allowed):
        catalog_service.settings.edc_allowed_provider_urls = allowed
        target = "https://provider.test/dsp"
        with patch("app.services.dataspace.catalog_service.TractusXClient") as client:
            if operation == "refresh":
                stored = catalog_service.conn_manager.get_negotiation.return_value
                stored.metadata = {"edc_negotiation_id": "id", "provider_address": target}
                assert await catalog_service.get_negotiation_status("id") is stored
            else:
                with pytest.raises(CatalogServiceError, match="provider"):
                    if operation == "search":
                        await catalog_service.search_catalog("id", target)
                    else:
                        await catalog_service.initiate_negotiation("id", target, "offer", "asset", {})
            client.assert_not_called()

    @pytest.fixture
    def management_api(self):
        requests, sessions = [], []
        constructor = httpx.AsyncClient
        responses = []

        def handler(request):
            requests.append(request)
            return responses.pop(0)

        def local_client(**kwargs):
            session = constructor(transport=httpx.MockTransport(handler), **kwargs)
            sessions.append(session)
            return session

        with patch("httpx.AsyncClient", side_effect=local_client):
            yield requests, responses
        assert all(session.is_closed for session in sessions)

    @pytest.mark.asyncio
    async def test_real_catalog_client_rechecks_endpoint_after_rotation(
        self, catalog_service, management_api, caplog
    ):
        caplog.set_level("INFO", logger="app.services.dataspace")
        sent, replies = management_api
        replies.append(httpx.Response(200, json={"dcat:dataset": []}))
        target = "https://provider.test/dsp"
        assert await catalog_service.search_catalog("id", target) == ([], 0)
        catalog_service.settings.edc_control_plane_url = "https://other.invalid"
        with pytest.raises(CatalogServiceError, match="endpoint changed"):
            await catalog_service.search_catalog("id", target)

        assert len(sent) == 1
        assert str(sent[0].url) == "http://edc:8080/management/v3/catalog/request"
        assert sent[0].headers["X-Api-Key"] == "test-api-key"
        assert json.loads(sent[0].content)["counterPartyAddress"] == target
        assert b"test-api-key" not in sent[0].content
        assert target not in caplog.text

    @pytest.mark.asyncio
    @pytest.mark.parametrize("operation", ["search", "negotiate"])
    async def test_edc_redirect_is_neither_followed_nor_accepted(self, catalog_service, management_api, operation):
        sent, replies = management_api
        target = "https://provider.test/dsp"
        replies.append(httpx.Response(
            307, headers={"Location": "https://other.invalid"}, json={"@id": "unconfirmed"}
        ))
        with pytest.raises(CatalogServiceError, match="request failed"):
            if operation == "search":
                await catalog_service.search_catalog("id", target)
            else:
                await catalog_service.initiate_negotiation("id", target, "offer", "asset", {})
        assert len(sent) == 1
        catalog_service.conn_manager.create_negotiation.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "body",
        [b"proxy error", b"null", b"[]", b'{"error":"unavailable"}',
         b'{"dcat:dataset":null}', b'{"dataset":[1]}'],
    )
    async def test_invalid_success_is_not_an_empty_catalog(self, catalog_service, management_api, body):
        sent, replies = management_api
        replies.append(httpx.Response(200, content=body))
        with pytest.raises(CatalogServiceError, match="catalog request failed"):
            await catalog_service.search_catalog("id", "https://provider.test/dsp")
        assert len(sent) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "dataset",
        [
            {},
            {"@id": ["wrong"]},
            {"@id": "offer", "assetId": 22},
            {"@id": "offer", "assetId": 0},
            {"@id": "offer", "policy": False},
            {"@id": "offer", "dcat:participantId": False},
            {"@id": "offer", "dct:title": False},
            {"@id": False, "id": "fallback"},
            {"@id": "offer", "odrl:hasPolicy": ["invalid"]},
            {"@id": "offer", "name": {"wrong": "type"}},
        ],
    )
    async def test_invalid_offer_cannot_be_invented_or_silently_dropped(
        self, catalog_service, management_api, dataset
    ):
        _, replies = management_api
        replies.append(httpx.Response(200, json={"dataset": [{"@id": "good"}, dataset]}))
        with pytest.raises(CatalogServiceError, match="offer"):
            await catalog_service.search_catalog("id", "https://provider.test/dsp")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "payload, expected",
        [
            ({"@type": "dcat:Catalog"}, []),
            ({"@type": ["http://www.w3.org/ns/dcat#Catalog"]}, []),
            ({"dataset": {"@id": "single"}}, ["single"]),
            ({"http://www.w3.org/ns/dcat#dataset": [{"@id": "expanded"}]}, ["expanded"]),
        ],
    )
    async def test_catalog_dataset_forms(self, catalog_service, management_api, payload, expected):
        _, replies = management_api
        replies.append(httpx.Response(200, json=payload))
        offers, total = await catalog_service.search_catalog("id", "https://provider.test/dsp")
        assert total == len(expected)
        assert [offer.offer_id for offer in offers] == expected

    @pytest.mark.asyncio
    @pytest.mark.parametrize("result", [["invalid"], {"@id": 123}, {"@id": ".."}, {"@id": "  "}])
    async def test_invalid_negotiation_is_not_saved(self, catalog_service, management_api, result):
        _, replies = management_api
        replies.append(httpx.Response(201, json=result))
        with pytest.raises(CatalogServiceError, match="negotiation"):
            await catalog_service.initiate_negotiation(
                "id", "https://provider.test/dsp", "offer", "asset", {}
            )
        catalog_service.conn_manager.create_negotiation.assert_not_called()

    @pytest.mark.asyncio
    async def test_negotiation_and_refresh_use_approved_provider(
        self, catalog_settings, management_api, store, connection, caplog
    ):
        sent, replies = management_api
        target = "https://provider.test/dsp"
        replies.extend([
            httpx.Response(201, json={"@id": "neg-1"}),
            httpx.Response(200, json={"state": "AGREED", "contractAgreementId": "agr-1"}),
        ])
        caplog.set_level("INFO", logger="app.services.dataspace")
        store.update_connection(connection, edc_url="http://edc:8080")
        service = CatalogService(connection_manager=store)
        negotiation = await service.initiate_negotiation(connection, target, "offer", "asset", {})
        key = negotiation.negotiation_id
        assert store.get_negotiation(key).metadata["provider_address"] == target
        refreshed = await service.get_negotiation_status(key)
        assert refreshed is not None
        stored = store.get_negotiation(key)
        assert stored.state == ContractState.AGREED and stored.agreement_id == "agr-1"
        assert [r.url.path for r in sent] == [
            "/management/v3/contractnegotiations", "/management/v3/contractnegotiations/neg-1"
        ]
        assert all(r.url.host == "edc" and r.headers["X-Api-Key"] == "test-api-key" for r in sent)
        assert json.loads(sent[0].content)["counterPartyAddress"] == target
        assert target not in caplog.text

    @pytest.fixture
    def tracked_negotiation(self, store, connection):
        store.update_connection(connection, edc_url="http://edc:8080")
        return store.create_negotiation(
            connection,
            "asset",
            "provider",
            "buyer",
            metadata={"edc_negotiation_id": "neg-1", "provider_address": "https://provider.test/dsp"},
        )

    @pytest.mark.asyncio
    async def test_negotiation_identifier_is_one_path_segment(
        self, catalog_settings, management_api, store, connection
    ):
        sent, replies = management_api
        remote_id = "urn:order/a?b#c"
        replies.append(httpx.Response(200, json={"@id": remote_id, "state": "AGREED"}))
        store.update_connection(connection, edc_url="http://edc:8080")
        saved = store.create_negotiation(
            connection, "asset", "provider", "buyer",
            metadata={"edc_negotiation_id": remote_id, "provider_address": "https://provider.test/dsp"},
        )
        service = CatalogService(connection_manager=store)
        refreshed = await service.get_negotiation_status(saved.negotiation_id)
        assert refreshed.state == ContractState.AGREED
        assert sent[0].url.raw_path == b"/management/v3/contractnegotiations/urn%3Aorder%2Fa%3Fb%23c"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "payload",
        [
            {"state": "FINALIZED", "contractAgreementId": ["bad"]},
            {"state": "AGREED", "contractAgreementId": 4},
            {"state": "AGREED", "contractAgreementId": " "},
            {"state": "UNKNOWN", "contractAgreementId": "other"},
            {"contractAgreementId": "other"},
            {"state": ["FINALIZED"]},
            {"state": "FINALIZED", "@id": "different", "contractAgreementId": "other"},
        ],
    )
    async def test_invalid_refresh_preserves_saved_negotiation(
        self, catalog_settings, management_api, store, tracked_negotiation, payload
    ):
        sent, replies = management_api
        replies.append(httpx.Response(200, json=payload))
        saved = tracked_negotiation
        saved.state = ContractState.AGREED
        saved.agreement_id = "original-agreement"
        assert store.refresh_negotiation(saved)
        key = saved.negotiation_id
        before = store.get_negotiation(key)
        service = CatalogService(connection_manager=store)
        assert await service.get_negotiation_status(key) == before
        assert store.get_negotiation(key) == before
        assert len(sent) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("reply", ["valid", "malformed", "unavailable", "unknown", "not_found"])
    async def test_late_refresh_cannot_overwrite_a_newer_agreement(
        self, catalog_settings, store, tracked_negotiation, reply
    ):
        saved = tracked_negotiation
        service = CatalogService(connection_manager=store)

        async def late_response(_remote_id):
            saved.state = ContractState.FINALIZED
            saved.agreement_id = "confirmed"
            store.refresh_negotiation(saved)
            if reply == "unavailable":
                raise httpx.ReadTimeout("Temporary outage")
            if reply == "not_found":
                return None
            if reply == "unknown":
                return {"state": "UNKNOWN"}
            if reply == "malformed":
                return {"state": "AGREED", "contractAgreementId": ["bad"]}
            return {"state": "AGREED", "contractAgreementId": "late"}

        with patch(
            "app.services.dataspace.catalog_service.TractusXClient.get_negotiation", side_effect=late_response
        ) as request:
            current = await service.get_negotiation_status(saved.negotiation_id)
        # Assertions in the callback could be caught as a provider failure.
        request.assert_awaited_once_with("neg-1")
        assert current == store.get_negotiation(saved.negotiation_id) == saved
        assert current.state == ContractState.FINALIZED and current.agreement_id == "confirmed"

    @pytest.mark.asyncio
    async def test_unwritten_refresh_cannot_report_success(
        self, catalog_settings, management_api, store, tracked_negotiation
    ):
        _, replies = management_api
        replies.append(httpx.Response(200, json={"state": "FINALIZED", "contractAgreementId": "new"}))
        saved = tracked_negotiation
        service = CatalogService(connection_manager=store)
        with patch.object(store, "refresh_negotiation", side_effect=OSError("Write refused")) as update:
            assert await service.get_negotiation_status(saved.negotiation_id) == saved
            update.assert_called_once()
        assert store.get_negotiation(saved.negotiation_id) == saved

    def test_allowed_provider_urls_are_opt_in(self, monkeypatch):
        monkeypatch.delenv("EDC_ALLOWED_PROVIDER_URLS", raising=False)
        assert not Settings(_env_file=None).edc_allowed_provider_urls
        monkeypatch.setenv("EDC_ALLOWED_PROVIDER_URLS", '["https://provider.test/dsp"]')
        assert Settings(_env_file=None).edc_allowed_provider_urls == ("https://provider.test/dsp",)

    @pytest.mark.asyncio
    async def test_search_catalog_returns_offers(
        self, catalog_service, mock_edc_client
    ):
        """Test that search_catalog returns catalog offers."""
        # Patch the _get_edc_client method
        with patch.object(
            catalog_service,
            "_get_edc_client",
            AsyncMock(return_value=mock_edc_client),
        ):
            offers, total = await catalog_service.search_catalog(
                connection_id="test-conn-001",
                provider_address="http://provider:8080/api/v1/dsp",
            )

        assert len(offers) == 2
        assert total == 2
        assert all(isinstance(o, CatalogOffer) for o in offers)
        mock_edc_client.request_catalog.assert_called_once()

    @pytest.mark.asyncio
    async def test_search_catalog_with_filter(self, catalog_service, mock_edc_client):
        """Test catalog search with asset type filter."""
        with patch.object(
            catalog_service,
            "_get_edc_client",
            AsyncMock(return_value=mock_edc_client),
        ):
            offers, total = await catalog_service.search_catalog(
                connection_id="test-conn-001",
                provider_address="http://provider:8080/api/v1/dsp",
                asset_id="urn:asset:test-1",
            )

        # Filter should be passed to the client
        call_kwargs = mock_edc_client.request_catalog.call_args
        assert call_kwargs is not None

    @pytest.mark.asyncio
    async def test_search_catalog_handles_empty_result(
        self, catalog_service, mock_edc_client
    ):
        """Test handling of empty catalog response."""
        mock_edc_client.request_catalog.return_value = {
            "@type": "dcat:Catalog",
            "dcat:dataset": [],
        }

        with patch.object(
            catalog_service,
            "_get_edc_client",
            AsyncMock(return_value=mock_edc_client),
        ):
            offers, total = await catalog_service.search_catalog(
                connection_id="test-conn-001",
                provider_address="http://provider:8080/api/v1/dsp",
            )

        assert offers == []
        assert total == 0

    @pytest.mark.asyncio
    async def test_search_catalog_connection_not_found(self, catalog_service):
        """Test that search raises error when connection not found."""
        catalog_service.conn_manager.get_connection.return_value = None

        with pytest.raises(CatalogServiceError) as exc_info:
            await catalog_service.search_catalog(
                connection_id="non-existent",
                provider_address="http://provider:8080/api/v1/dsp",
            )

        assert "Connection not found" in str(exc_info.value)


class TestCatalogServiceProviders:
    """Tests for CatalogService.list_providers()."""

    @pytest.fixture
    def catalog_service_with_providers(self, temp_dataspace_dir):
        """Create CatalogService with known providers."""
        mock_settings = MagicMock()
        mock_settings.edc_api_key = "test-api-key"

        mock_conn_manager = MagicMock()
        mock_conn_manager.base_dir = temp_dataspace_dir

        with patch(
            "app.services.dataspace.catalog_service.get_settings",
            return_value=mock_settings,
        ):
            service = CatalogService(connection_manager=mock_conn_manager)
            yield service

    @pytest.mark.asyncio
    async def test_list_providers_returns_empty_for_new_connection(
        self, catalog_service_with_providers
    ):
        """Test listing providers for connection with no providers."""
        providers = await catalog_service_with_providers.list_providers(
            connection_id="test-conn-001"
        )

        assert providers == []

    @pytest.mark.asyncio
    async def test_add_and_list_providers(self, catalog_service_with_providers):
        """Test adding and listing providers."""
        # Add a provider
        provider = await catalog_service_with_providers.add_provider(
            connection_id="test-conn-001",
            bpn="BPNL00000003TEST",
            protocol_address="http://provider:8080/api/v1/dsp",
            name="Test Provider",
        )

        assert provider.bpn == "BPNL00000003TEST"
        assert provider.protocol_address == "http://provider:8080/api/v1/dsp"
        assert provider.name == "Test Provider"

        # List providers
        providers = await catalog_service_with_providers.list_providers(
            connection_id="test-conn-001"
        )

        assert len(providers) == 1
        assert providers[0].bpn == "BPNL00000003TEST"


class TestCatalogServiceNegotiation:
    """Tests for CatalogService.initiate_negotiation()."""

    @pytest.fixture
    def mock_edc_client_negotiation(self):
        """Create mocked client for negotiation."""
        client = MagicMock()
        client.initiate_negotiation = AsyncMock(
            return_value={
                "@type": "IdResponse",
                "@id": "neg-12345",
                "edc:createdAt": datetime.now(timezone.utc).isoformat(),
            }
        )
        client.get_negotiation = AsyncMock(
            return_value={
                "@type": "ContractNegotiation",
                "@id": "neg-12345",
                "state": "REQUESTED",
            }
        )
        return client

    @pytest.fixture
    def catalog_service_for_negotiation(
        self, sample_connection_state, temp_dataspace_dir
    ):
        """Create CatalogService for negotiation tests."""
        mock_settings = MagicMock()
        mock_settings.edc_api_key = "test-api-key"

        mock_conn_manager = MagicMock()
        mock_conn_manager.base_dir = temp_dataspace_dir

        # Configure connection
        sample_connection_state.status = ConnectionStatus.CONNECTED
        sample_connection_state.edc_url = "http://edc:8080"
        mock_conn_manager.get_connection.return_value = sample_connection_state

        # Configure negotiation creation
        mock_negotiation = ContractNegotiation(
            negotiation_id="neg-internal-001",
            connection_id=sample_connection_state.connection_id,
            asset_id="urn:asset:test",
            provider_bpn="BPNL00000003TEST",
            consumer_bpn=sample_connection_state.bpn or "unknown",
            state=ContractState.INITIAL,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            metadata={"edc_negotiation_id": "neg-12345"},
        )
        mock_conn_manager.create_negotiation.return_value = mock_negotiation

        with patch(
            "app.services.dataspace.catalog_service.get_settings",
            return_value=mock_settings,
        ):
            service = CatalogService(connection_manager=mock_conn_manager)
            yield service

    @pytest.mark.asyncio
    async def test_initiate_negotiation_returns_negotiation(
        self, catalog_service_for_negotiation, mock_edc_client_negotiation
    ):
        """Test that negotiation initiation returns negotiation object."""
        with patch.object(
            catalog_service_for_negotiation,
            "_get_edc_client",
            AsyncMock(return_value=mock_edc_client_negotiation),
        ):
            result = await catalog_service_for_negotiation.initiate_negotiation(
                connection_id="test-conn-001",
                provider_address="http://provider:8080/api/v1/dsp",
                offer_id="offer-001",
                asset_id="urn:asset:test",
                policy={"@type": "odrl:Offer"},
                provider_bpn="BPNL00000003TEST",
            )

        assert result is not None
        assert result.negotiation_id == "neg-internal-001"
        assert result.asset_id == "urn:asset:test"

    @pytest.mark.asyncio
    async def test_initiate_negotiation_validates_connection(
        self, catalog_service_for_negotiation
    ):
        """Test that negotiation validates connection exists."""
        catalog_service_for_negotiation.conn_manager.get_connection.return_value = None

        with pytest.raises(CatalogServiceError) as exc_info:
            await catalog_service_for_negotiation.initiate_negotiation(
                connection_id="non-existent",
                provider_address="http://provider:8080/api/v1/dsp",
                offer_id="offer-001",
                asset_id="urn:asset:test",
                policy={},
            )

        assert "Connection not found" in str(exc_info.value)


class TestCatalogServiceError:
    """Tests for CatalogServiceError."""

    def test_error_message(self):
        """Test error message formatting."""
        error = CatalogServiceError("Catalog search failed")
        assert str(error) == "Catalog search failed"

    def test_error_with_cause(self):
        """Test error with underlying cause."""
        cause = ValueError("Invalid provider address")
        error = CatalogServiceError("Catalog operation failed", cause=cause)
        # CatalogServiceError stores cause in .cause attribute, not __cause__
        assert error.cause == cause


class TestCatalogOffer:
    """Tests for CatalogOffer model."""

    def test_from_dcat_dataset_basic(self):
        """Test parsing basic DCAT dataset."""
        dataset = {
            "@id": "urn:asset:test",
            "odrl:hasPolicy": {
                "@id": "offer-001",
                "@type": "odrl:Offer",
                "odrl:permission": [],
            },
            "https://w3id.org/edc/v0.0.1/ns/properties": {
                "name": "Test Asset",
                "contenttype": "application/json",
            },
        }

        offer = CatalogOffer.from_dcat_dataset(dataset, provider_bpn="BPNL00000003TEST")

        assert offer.offer_id == "urn:asset:test"
        assert offer.asset_id == "urn:asset:test"
        assert offer.provider_bpn == "BPNL00000003TEST"
        assert offer.policy["@id"] == "offer-001"

    def test_from_dcat_dataset_multiple_policies(self):
        """Test dataset with multiple policy options - takes first."""
        dataset = {
            "@id": "urn:asset:test",
            "odrl:hasPolicy": [
                {"@id": "offer-001", "@type": "odrl:Offer"},
                {"@id": "offer-002", "@type": "odrl:Offer"},
            ],
        }

        offer = CatalogOffer.from_dcat_dataset(dataset)

        # Should take first policy
        assert offer.policy["@id"] == "offer-001"

    def test_to_dict(self):
        """Test serialization to dict."""
        offer = CatalogOffer(
            offer_id="offer-001",
            asset_id="urn:asset:test",
            provider_bpn="BPNL00000003TEST",
            policy={"@type": "odrl:Offer"},
            name="Test Offer",
        )

        result = offer.to_dict()

        assert result["offer_id"] == "offer-001"
        assert result["asset_id"] == "urn:asset:test"
        assert result["provider_bpn"] == "BPNL00000003TEST"
        assert result["name"] == "Test Offer"


class TestProviderInfo:
    """Tests for ProviderInfo model."""

    def test_to_dict_and_from_dict(self):
        """Test serialization round-trip."""
        provider = ProviderInfo(
            bpn="BPNL00000003TEST",
            protocol_address="http://provider:8080/api/v1/dsp",
            name="Test Provider",
            last_seen=datetime(2024, 1, 15, 10, 30, 0),
        )

        as_dict = provider.to_dict()
        restored = ProviderInfo.from_dict(as_dict)

        assert restored.bpn == provider.bpn
        assert restored.protocol_address == provider.protocol_address
        assert restored.name == provider.name
        assert restored.last_seen == provider.last_seen

    def test_from_dict_without_optional_fields(self):
        """Test deserialization without optional fields."""
        data = {
            "bpn": "BPNL00000003TEST",
            "protocol_address": "http://provider:8080/api/v1/dsp",
        }

        provider = ProviderInfo.from_dict(data)

        assert provider.bpn == "BPNL00000003TEST"
        assert provider.name is None
        assert provider.last_seen is None
