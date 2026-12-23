# SPDX-License-Identifier: MPL-2.0
"""One lifetime of a connector's records.

A marker with a random value lies among the connector's own assets. No contract
definition names it, so no catalogue shows it. It is kept where the contracts are kept:
after a restart both are still there, or neither is. So a worker knows from the marker
alone whether what it recorded still means anything.
"""

import re
import secrets

from offers import CTX, OfferError, _need

ID = "studio-lifetime"
PATH = "/v3/assets"


def read(t, role: str) -> str | None:
    """The marker on this connector, or None where there is none."""
    got = t.management(role, "GET", f"{PATH}/{ID}", expected=(200, 404))
    if not isinstance(got, dict) or got.get("@id") != ID:
        return None  # an answer 404 holds a list of messages
    found = got.get("properties")
    value = found.get("value") if isinstance(found, dict) else None
    _need(
        isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value),
        "malformed lifetime marker",
    )
    return value


def begin(t, role: str) -> str:
    """Mark a connector that has no marker yet."""
    value = secrets.token_hex(32)
    asset = {
        "@context": dict(CTX),
        "@type": "Asset",
        "@id": ID,
        "properties": {"name": ID, "value": value},
        # Never fetched. The connector does not accept an asset without an address.
        "dataAddress": {
            "@type": "DataAddress",
            "type": "HttpData",
            "baseUrl": "http://invalid.invalid/",
        },
    }
    t.management(role, "POST", PATH, asset, expected=(200, 201))
    if read(t, role) != value:
        raise OfferError("the lifetime marker was not kept")
    return value
