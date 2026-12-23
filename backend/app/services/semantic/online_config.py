# SPDX-License-Identifier: MPL-2.0
"""Private operator configuration for optional authenticated online lookups."""

from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import stat
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .dictionary_file import strict_json
from .release_meta import safe_org, safe_provider

_MAX_JSON = 8192
_MAX_PEM = 65536
_LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
_FQDN = re.compile(rf"(?:{_LABEL}\.)+[a-z]{{2,63}}")
_ECLASS_HOST = "www.eclass-cdp.com"
_ECLASS_REL = re.compile(r"0173-1#11-ECLASS[0-9]+(?:\.[0-9]+)*#[0-9]{3}")
_IEC_REL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9])?")
_LIC = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")
_RESERVED = (
    "localhost",
    "local",
    "internal",
    "localdomain",
    "test",
    "example",
    "invalid",
    "arpa",
    "home",
    "lan",
    "corp",
)


class OnlineError(Exception):
    def __init__(self, code: str = "unavailable") -> None:
        super().__init__(code)
        self.code = code


class _Raw(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    provider: Literal["eclass", "iec_cdd"]
    org: str
    enabled: bool
    release: str = Field(max_length=128)
    host: str = Field(max_length=253)
    licence: str
    rights: Literal["internal-use"]
    rights_until: int = Field(ge=1)
    daily_limit: int = Field(ge=1, le=10000)
    minute_limit: int = Field(ge=1, le=120)
    cache_seconds: int = Field(ge=0, le=86400)
    allow_cache: bool
    timeout_seconds: int = Field(ge=1, le=20)

    @model_validator(mode="after")
    def _check(self) -> "_Raw":
        if self.enabled is not True:
            raise ValueError("disabled")
        if self.allow_cache != (self.cache_seconds > 0):
            raise ValueError("cache")
        if not _LIC.fullmatch(self.licence):
            raise ValueError("licence")
        _host(self.host, self.provider)
        rx = _ECLASS_REL if self.provider == "eclass" else _IEC_REL
        if not rx.fullmatch(self.release) or "LATEST" in self.release.upper():
            raise ValueError("release")
        return self


def _host(h: str, provider: str) -> None:
    if not _FQDN.fullmatch(h) or len(h) > 253:
        raise ValueError("host")
    try:
        ipaddress.ip_address(h)
    except ValueError:
        pass
    else:
        raise ValueError("host")
    labels = h.split(".")
    if labels[-1] in _RESERVED or "localhost" in labels:
        raise ValueError("host")
    if provider == "eclass" and h != _ECLASS_HOST:
        raise ValueError("host")


class Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    org: str
    provider: str
    directory: Path = Field(repr=False)
    release: str
    host: str
    licence: str
    rights_until: int
    daily_limit: int
    minute_limit: int
    cache_seconds: int
    timeout_seconds: int
    fingerprint: str
    cert: Path = Field(repr=False)
    key: Path = Field(repr=False)
    ca: Path | None = Field(default=None, repr=False)


def _dir(p: Path) -> None:
    st = os.lstat(p)
    if (
        not stat.S_ISDIR(st.st_mode)
        or stat.S_IMODE(st.st_mode) != 0o700
        or st.st_uid != os.getuid()
    ):
        raise ValueError("dir")


def _read(p: Path, limit: int) -> bytes:
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if (
            not stat.S_ISREG(st.st_mode)
            or stat.S_IMODE(st.st_mode) & 0o077
            or st.st_uid != os.getuid()
            or st.st_nlink != 1
            or st.st_size > limit
        ):
            raise ValueError("file")
        data = os.read(fd, limit + 1)
        if len(data) > limit:
            raise ValueError("size")
        return data
    finally:
        os.close(fd)


def _exists(p: Path) -> bool:
    try:
        os.lstat(p)
        return True
    except FileNotFoundError:
        return False


def _load(root: Path, org: str, provider: str, now: int) -> Config:
    if os.name != "posix" or isinstance(now, bool) or not isinstance(now, int):
        raise ValueError("env")
    root = Path(root)
    if not root.is_absolute() or os.path.realpath(root) != str(root):
        raise ValueError("root")
    org, provider = safe_org(org), safe_provider(provider)
    directory = root / org / provider
    for p in (root, root / org, directory):
        _dir(p)
    raw_bytes = _read(directory / "online.json", _MAX_JSON)
    raw = _Raw.model_validate(strict_json(raw_bytes.decode("utf-8", "strict")))
    if raw.org != org or raw.provider != provider:
        raise ValueError("mismatch")
    if raw.rights_until <= now:
        raise ValueError("expired")
    cert, key, ca = (
        directory / "client.pem",
        directory / "client-key.pem",
        directory / "ca.pem",
    )
    cert_bytes = _read(cert, _MAX_PEM)
    _read(key, _MAX_PEM)  # validated only; never hashed or logged
    h = hashlib.sha256()
    h.update(b"sem6a-online-v1\0")
    h.update(hashlib.sha256(raw_bytes).digest())
    h.update(hashlib.sha256(cert_bytes).digest())
    ca_path: Path | None = None
    if _exists(ca):
        if provider != "iec_cdd":
            raise ValueError("ca")
        h.update(hashlib.sha256(_read(ca, _MAX_PEM)).digest())
        ca_path = ca
    else:
        h.update(b"\0no-ca")
    return Config(
        org=org,
        provider=provider,
        directory=directory,
        release=raw.release,
        host=raw.host,
        licence=raw.licence,
        rights_until=raw.rights_until,
        daily_limit=raw.daily_limit,
        minute_limit=raw.minute_limit,
        cache_seconds=raw.cache_seconds,
        timeout_seconds=raw.timeout_seconds,
        fingerprint=h.hexdigest(),
        cert=cert,
        key=key,
        ca=ca_path,
    )


def load(root: Path, org: str, provider: str, now: int) -> Config:
    try:
        return _load(root, org, provider, now)
    except Exception:
        raise OnlineError("unavailable") from None
