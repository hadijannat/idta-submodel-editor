# SPDX-License-Identifier: MPL-2.0
"""Bounded input and private error responses for semantic lookups."""

from fastapi import HTTPException, Request
from app.services.semantic.dictionary_file import strict_json as _strict_json

__all__ = ["_NO_STORE", "_fail", "_read_limited", "_strict_json"]

_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def _fail(status: int, message: str) -> HTTPException:
    # Generic messages only: never echo input, paths or parser details.
    return HTTPException(status, message, headers=_NO_STORE)


async def _read_limited(request: Request, limit: int) -> bytes:
    size = request.headers.get("content-length")
    if size is not None:
        if not size.isascii() or not size.isdecimal() or len(size) > 20:
            raise _fail(400, "Invalid request length.")
        if int(size) > limit:
            raise _fail(413, "The request exceeds the size limit.")
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > limit:
            raise _fail(413, "The request exceeds the size limit.")
    if not buf:
        raise _fail(400, "The request body is empty.")
    return bytes(buf)
