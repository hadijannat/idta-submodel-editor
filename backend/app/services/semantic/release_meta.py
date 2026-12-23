# SPDX-License-Identifier: MPL-2.0
"""Validated, content-addressed metadata for licensed dictionary releases."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

_ORG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")  # lower-case only: no FS case collisions
_VER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 ._-]{0,62}[A-Za-z0-9])?")
_LIC = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")
_HEX = re.compile(r"[0-9a-f]{64}")
_PROVIDERS = ("eclass", "iec_cdd")


class Expired(ValueError):
    """Release is past its expires_at."""


def _check(rx: re.Pattern[str], v: object, what: str) -> str:
    if not isinstance(v, str) or not rx.fullmatch(v):
        raise ValueError(f"invalid {what}")
    return v


def safe_org(v: str) -> str:
    return _check(_ORG, v, "org")


def safe_version(v: str) -> str:
    return _check(_VER, v, "version")


def safe_id(v: str) -> str:
    return _check(_HEX, v, "sha256 id")


def safe_provider(v: str) -> str:
    if v not in _PROVIDERS:
        raise ValueError("invalid provider")
    return v


def _canonical_sha(data: dict) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


class _Body(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    schema_version: Literal[1] = 1
    org: str
    provider: Literal["eclass", "iec_cdd"]
    version: str
    licence_id: str
    rights: Literal["internal-use"]
    built_at: AwareDatetime
    expires_at: AwareDatetime
    source_sha256: str
    index_sha256: str
    entry_count: int = Field(ge=1)

    _v_org = field_validator("org")(lambda v: safe_org(v))
    _v_ver = field_validator("version")(lambda v: safe_version(v))
    _v_lic = field_validator("licence_id")(lambda v: _check(_LIC, v, "licence_id"))
    _v_sha = field_validator("source_sha256", "index_sha256")(lambda v: safe_id(v))

    @field_validator("built_at", "expires_at")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        if v.utcoffset() != timedelta(0):
            raise ValueError("timestamps must be UTC")
        return v.astimezone(timezone.utc)

    @model_validator(mode="after")
    def _window(self):
        if self.expires_at <= self.built_at:
            raise ValueError("expires_at must be after built_at")
        return self


class ReleaseMeta(_Body):
    release_id: str  # sha256 over canonical JSON of all other fields

    @model_validator(mode="after")
    def _content_addressed(self):
        safe_id(self.release_id)
        body = self.model_dump(mode="json", exclude={"release_id"})
        if _canonical_sha(body) != self.release_id:
            raise ValueError("release_id does not match content")
        return self

    @classmethod
    def create(cls, **fields: object) -> "ReleaseMeta":
        if "release_id" in fields:
            raise ValueError("release_id is derived, not supplied")
        body = _Body.model_validate(fields)
        data = body.model_dump()
        return cls.model_validate(
            {**data, "release_id": _canonical_sha(body.model_dump(mode="json"))}
        )

    def require_current(self, now: datetime | None = None) -> "ReleaseMeta":
        now = now or datetime.now(timezone.utc)
        if now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        if self.expires_at <= now:
            raise Expired(f"release {self.release_id} expired")
        return self


def sha256_private_file(path: Path, chunk: int = 1 << 20) -> str:
    """Stream-hash a private regular file; fail if it changes while read."""
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("not a regular file")
        if st.st_mode & 0o077:
            raise ValueError("index file must not be group/world accessible")
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            raise ValueError("index file not owned by current user")
        h, n = hashlib.sha256(), 0
        with os.fdopen(os.dup(fd), "rb") as f:
            for block in iter(lambda: f.read(chunk), b""):
                h.update(block)
                n += len(block)
        end = os.fstat(fd)

        def key(s):
            return (s.st_ino, s.st_dev, s.st_size, s.st_mtime_ns)

        if key(end) != key(st) or n != st.st_size:
            raise ValueError("file changed while hashing")
        return h.hexdigest()
    finally:
        os.close(fd)
