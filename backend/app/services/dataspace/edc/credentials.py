# SPDX-License-Identifier: MPL-2.0
"""Bind a deployment credential to its configured EDC management endpoint."""

from app.config import Settings


class EndpointChanged(ValueError):
    """The saved connection predates an EDC endpoint change."""


def management_key(
    settings: Settings, saved_url: str | None, connection_key: str | None = None
) -> str | None:
    """Prefer a connection's own key. Never send a deployment key to an old URL."""
    if connection_key:
        key = connection_key
    else:
        key = settings.edc_api_key
        current = settings.edc_control_plane_url
        if key and (not current or not saved_url or saved_url.rstrip("/") != current.rstrip("/")):
            raise EndpointChanged("EDC endpoint changed. Verify the saved connection.")

    # HTTP client errors may include an invalid header value verbatim.
    if key and (not key.isascii() or not key.isprintable() or key != key.strip()):
        raise ValueError("Invalid EDC key format")
    return key
