# SPDX-License-Identifier: MPL-2.0
"""Strict per-organisation mTLS property GET adapters for verified online configs."""

from __future__ import annotations

import http.client
import json
import re
import socket
import ssl
import threading
import time
from urllib.parse import quote

from .online_config import Config, OnlineError

_MAX_BODY = 262144
_PORT = 443
_IRDI = {
    "eclass": re.compile(r"0173-1#02-[A-Z]{3}\d{3}#\d{3}", re.ASCII),
    "iec_cdd": re.compile(r"0112/{1,2}2///\d+(?:_\d+)*#[A-Z]{3}\d{3}#\d{3}", re.ASCII),
}
_CTYPE = re.compile(
    r"application/json(?:\s*;\s*charset=(?:\"utf-8\"|utf-8))?", re.I | re.A
)
_DIGITS = re.compile(r"[0-9]{1,7}", re.ASCII)


def valid_identifier(provider: str, identifier: str) -> bool:
    rx = _IRDI.get(provider) if isinstance(provider, str) else None
    return bool(rx and isinstance(identifier, str) and rx.fullmatch(identifier))


def target(cfg: Config, identifier: str) -> str:
    if (
        not valid_identifier(cfg.provider, identifier)
        or "LATEST" in cfg.release.upper()
    ):
        raise OnlineError("invalid")
    ident, rel = quote(identifier, safe=""), quote(cfg.release, safe="")
    if cfg.provider == "eclass":
        return f"/jsonapi/v1/properties/{ident}?release={rel}"
    if cfg.provider == "iec_cdd":
        return f"/v1/iec-cdd/properties/{ident}?release={rel}"
    raise OnlineError("invalid")


def _destination(cfg: Config) -> tuple[str, int]:
    # Fixed destination; tests may patch this function only.
    return (cfg.host, _PORT)


def _context(cfg: Config) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.check_hostname = True
    try:
        ctx.keylog_filename = None
    except (AttributeError, ValueError):
        pass
    if getattr(ctx, "keylog_filename", None):
        raise OnlineError("unavailable")
    if cfg.provider == "iec_cdd":
        if cfg.ca is None:
            ctx.load_default_certs(ssl.Purpose.SERVER_AUTH)
        else:
            ctx.load_verify_locations(cafile=str(cfg.ca))
    elif cfg.provider == "eclass":
        if cfg.ca is not None:
            raise OnlineError("unavailable")
        ctx.load_default_certs(ssl.Purpose.SERVER_AUTH)
    else:
        raise OnlineError("unavailable")
    # Callback returning empty password: encrypted keys fail, never prompt.
    ctx.load_cert_chain(str(cfg.cert), str(cfg.key), password=lambda: b"")
    return ctx


def _strict_json(body: bytes) -> bytes:
    def _pairs(pairs):
        keys = [k for k, _ in pairs]
        if len(set(keys)) != len(keys):
            raise OnlineError("json")
        return dict(pairs)

    def _const(_):
        raise OnlineError("json")

    doc = json.loads(
        body.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_const
    )
    if not isinstance(doc, dict):
        raise OnlineError("json")
    return body


def _check_headers(resp: http.client.HTTPResponse) -> int | None:
    if resp.status != 200 or resp.version != 11:
        raise OnlineError("status")
    msg = resp.msg
    ctypes = msg.get_all("Content-Type") or []
    if len(ctypes) != 1 or not _CTYPE.fullmatch(ctypes[0].strip()):
        raise OnlineError("content_type")
    for bad in ("Content-Encoding", "Content-Range"):
        if msg.get_all(bad):
            raise OnlineError("framing")
    te = msg.get_all("Transfer-Encoding") or []
    cl = msg.get_all("Content-Length") or []
    if te and cl or len(te) > 1 or len(cl) > 1:
        raise OnlineError("framing")
    if te:
        if te[0].strip().lower() != "chunked" or not resp.chunked:
            raise OnlineError("framing")
        return None
    if not cl or not _DIGITS.fullmatch(cl[0].strip()):
        raise OnlineError("framing")
    length = int(cl[0].strip())
    if length > _MAX_BODY:
        raise OnlineError("too_large")
    return length


def _fetch(cfg: Config, identifier: str) -> bytes:
    path = target(cfg, identifier)
    idle = float(cfg.timeout_seconds)
    deadline = time.monotonic() + idle
    ctx = _context(cfg)
    # Known limit: DNS resolution inside create_connection may block past the deadline.
    left = deadline - time.monotonic()
    if left <= 0:
        raise OnlineError("timeout")
    raw = socket.create_connection(_destination(cfg), timeout=left)
    timer: threading.Timer | None = None
    resp: http.client.HTTPResponse | None = None
    conn = http.client.HTTPSConnection(cfg.host, _PORT, context=ctx, timeout=idle)
    try:
        tls = ctx.wrap_socket(
            raw, server_hostname=cfg.host, do_handshake_on_connect=False
        )
        raw = tls

        def _kill() -> None:
            try:
                tls.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise OnlineError("timeout")
        timer = threading.Timer(remaining, _kill)
        timer.daemon = True
        timer.start()
        tls.settimeout(remaining)
        tls.do_handshake()

        def _no_connect() -> None:
            raise OnlineError("reconnect")

        conn.connect = _no_connect
        conn.auto_open = 0
        conn.sock = tls
        conn.putrequest("GET", path, skip_accept_encoding=True)
        conn.putheader("Accept", "application/json")
        conn.putheader("Accept-Encoding", "identity")
        conn.putheader("Connection", "close")
        conn.endheaders()
        tls.settimeout(min(idle, max(0.001, deadline - time.monotonic())))
        resp = conn.getresponse()
        length = _check_headers(resp)
        buf = bytearray()
        while length is None or len(buf) < length:
            if resp.isclosed():
                break
            left = deadline - time.monotonic()
            if left <= 0:
                raise OnlineError("timeout")
            tls.settimeout(min(idle, left))
            chunk = resp.read1(65536)
            if not chunk:
                break
            buf += chunk
            if len(buf) > _MAX_BODY or (length is not None and len(buf) > length):
                raise OnlineError("too_large")
        if time.monotonic() > deadline:
            raise OnlineError("timeout")
        if length is not None and len(buf) != length:
            raise OnlineError("framing")
        if not resp.isclosed() and resp.read(1):
            raise OnlineError("framing")
        return _strict_json(bytes(buf))
    finally:
        if timer is not None:
            timer.cancel()
        try:
            if resp is not None:
                resp.close()
        except Exception:
            pass
        try:
            conn.close()
        finally:
            try:
                raw.close()
            except OSError:
                pass


def fetch(cfg: Config, identifier: str) -> bytes:
    try:
        return _fetch(cfg, identifier)
    except Exception:
        raise OnlineError("unavailable") from None
