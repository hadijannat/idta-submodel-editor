# SPDX-License-Identifier: MPL-2.0
"""Shared setup for connection lifecycle and publication withdrawal tests."""

from app.services.dataspace.models import RegistrationStatus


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
