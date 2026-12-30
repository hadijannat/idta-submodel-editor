# SPDX-License-Identifier: MPL-2.0
"""Bound Classic JSON requests before the framework buffers or parses their bodies."""

from fastapi import HTTPException, params
from fastapi.routing import APIRoute
from starlette.datastructures import MutableHeaders
from starlette.types import Message, Receive, Scope, Send

from app.config import get_settings

# Change this version when an older service would silently ignore a supported
# form edit. It describes the JSON form contract, independently of AAS versions.
FORM_VERSION_HEADER = "Classic-Form-Version"
FORM_VERSION = "1"


class ClassicFormRoute(APIRoute):
    """Stream-limit the whole form, including batch rows, even without a length header."""

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self.body_field or isinstance(self.body_field.field_info, params.Form):
            # Multipart upload routes use their own file validators.
            return await super().handle(scope, receive, send)
        remaining = min(50, get_settings().max_upload_size_mb) * 1024 * 1024

        async def limited() -> Message:
            nonlocal remaining
            message = await receive()
            if message["type"] == "http.request":
                remaining -= len(message.get("body", b""))
                if remaining < 0:
                    raise HTTPException(
                        413, "The complete form exceeds the request size limit."
                    )
            return message

        async def send_result(message: Message) -> None:
            if message["type"] == "http.response.start" and 200 <= message["status"] < 300:
                MutableHeaders(scope=message)[FORM_VERSION_HEADER] = FORM_VERSION
            await send(message)

        await super().handle(scope, limited, send_result)
