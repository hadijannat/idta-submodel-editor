# SPDX-License-Identifier: MPL-2.0
"""Local-only mTLS HTTP/1.1 tests for the online property transport."""

from __future__ import annotations

import hashlib

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm

from app.config import get_settings
from app.dependencies import OIDCValidator, get_oidc_validator
from app.main import app
from app.routers import private_semantic as ps

import datetime as dt
import json
import os
import time
import socket
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from app.services.semantic import online_config, online_service
from app.services.semantic import online_transport as wire
from app.services.semantic.online_config import Config, OnlineError

IEC_ID, IEC_PATH = (
    "0112/2///61987#ABA123#001",
    ("/v1/iec-cdd/properties/0112%2F2%2F%2F%2F61987%23ABA123%23001?release=2024"),
)


def _ku(ca: bool) -> x509.KeyUsage:
    return x509.KeyUsage(
        digital_signature=not ca,
        content_commitment=False,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        key_cert_sign=ca,
        crl_sign=ca,
        encipher_only=False,
        decipher_only=False,
    )


def _cert(cn, issuer=None, eku=None, dns=None):
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    ikey, iname = (issuer[0], issuer[1].subject) if issuer else (key, name)
    b = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(iname)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.BasicConstraints(ca=issuer is None, path_length=None), critical=True
        )
        .add_extension(_ku(issuer is None), critical=True)
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ikey.public_key()),
            critical=False,
        )
    )
    if eku:
        b = b.add_extension(x509.ExtendedKeyUsage([eku]), critical=False)
    if dns:
        b = b.add_extension(
            x509.SubjectAlternativeName([x509.DNSName(dns)]), critical=False
        )
    return key, b.sign(ikey, hashes.SHA256())


def _write(d, stem, key, cert):
    (d / f"{stem}.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    if key is not None:
        (d / f"{stem}.key").write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    d = tmp_path_factory.mktemp("pki")
    ca = _cert("Test CA")
    _write(d, "ca", None, ca[1])
    for stem, host in (("eclass", "www.eclass-cdp.com"), ("iec", "iec.testing.org")):
        k, c = _cert(host, ca, ExtendedKeyUsageOID.SERVER_AUTH, host)
        _write(d, f"srv-{stem}", k, c)
    ck, cc = _cert("client", ca, ExtendedKeyUsageOID.CLIENT_AUTH)
    _write(d, "client", ck, cc)
    rogue = _cert("Rogue CA")
    _write(d, "rogue", None, rogue[1])
    bk, bc = _cert("client", rogue, ExtendedKeyUsageOID.CLIENT_AUTH)
    _write(d, "bad-client", bk, bc)
    return d


_HOSTS = {
    "eclass": ("www.eclass-cdp.com", "0173-1#11-ECLASS14.0#001"),
    "iec_cdd": ("iec.testing.org", "2024"),
}


def cfg(pki, provider="iec_cdd", client="client", **over) -> Config:
    host, release = _HOSTS[provider]
    data = dict(
        org="test-org",
        provider=provider,
        directory=pki,
        release=release,
        host=host,
        licence="test",
        rights_until=4102444800,
        daily_limit=100,
        minute_limit=10,
        cache_seconds=60,
        timeout_seconds=5,
        fingerprint="0" * 64,
        cert=pki / f"{client}.pem",
        key=pki / f"{client}.key",
        ca=None,
    )
    data.update(over)
    return Config(**data)


def _read_request(conn: ssl.SSLSocket) -> bytes:
    data = b""
    while b"\r\n\r\n" not in data and len(data) < 65536:
        chunk = conn.recv(4096)
        if not chunk:
            return data
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    length = 0
    for line in head.split(b"\r\n")[1:]:
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            length = int(value.strip())
    while len(body) < length:
        chunk = conn.recv(4096)
        if not chunk:
            break
        body += chunk
    return head + b"\r\n\r\n" + body


@pytest.fixture
def serve(monkeypatch, pki):
    ca_file = str(pki / "ca.pem")

    def _defaults(self, purpose=ssl.Purpose.SERVER_AUTH):
        # Test only: trust the ephemeral CA instead of the system store.
        self.load_verify_locations(cafile=ca_file)

    monkeypatch.setattr(ssl.SSLContext, "load_default_certs", _defaults)
    threads, socks = [], []

    def _serve(c: Config, response: bytes) -> list:
        seen: list = []
        stem = "srv-eclass" if c.provider == "eclass" else "srv-iec"
        sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        sctx.minimum_version = ssl.TLSVersion.TLSv1_2
        sctx.load_cert_chain(str(pki / f"{stem}.pem"), str(pki / f"{stem}.key"))
        sctx.verify_mode = ssl.CERT_REQUIRED
        sctx.load_verify_locations(cafile=ca_file)
        lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lsock.bind(("127.0.0.1", 0))
        lsock.listen(1)
        lsock.settimeout(5)
        socks.append(lsock)
        port = lsock.getsockname()[1]
        monkeypatch.setattr(wire, "_destination", lambda _cfg: ("127.0.0.1", port))

        def run():
            try:
                raw, _ = lsock.accept()
            except OSError:
                return
            raw.settimeout(5)
            try:
                with sctx.wrap_socket(raw, server_side=True) as conn:
                    peer = conn.getpeercert() or {}
                    cn = dict(x[0] for x in peer.get("subject", ()))
                    if cn.get("commonName") != "client":
                        return
                    seen.append(_read_request(conn))
                    conn.sendall(response)
            except (OSError, ssl.SSLError):
                pass
            finally:
                raw.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        threads.append(t)
        return seen

    yield _serve
    for s in socks:
        s.close()
    for t in threads:
        t.join(timeout=5)


ECLASS_ID = "0173-1#02-AAA123#001"
ECLASS_PATH = (
    "/jsonapi/v1/properties/0173-1%2302-AAA123%23001"
    "?release=0173-1%2311-ECLASS14.0%23001"
)
_BODY = b'{"ok":true}'
_OK = (
    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
    b"Content-Length: 11\r\nConnection: close\r\n\r\n" + _BODY
)


def test_eclass_success_exact_path(pki, serve):
    c = cfg(pki, provider="eclass")
    seen = serve(c, _OK)
    assert wire.fetch(c, ECLASS_ID) == _BODY
    line = seen[0].split(b"\r\n", 1)[0]
    assert line == f"GET {ECLASS_PATH} HTTP/1.1".encode()
    assert b"%23" in line and b"#" not in line


def test_iec_success_exact_path(pki, serve):
    c = cfg(pki)
    seen = serve(c, _OK)
    assert wire.fetch(c, IEC_ID) == _BODY
    req = seen[0]
    assert req.split(b"\r\n", 1)[0] == f"GET {IEC_PATH} HTTP/1.1".encode()
    assert b"Host: iec.testing.org" in req
    assert b"Accept-Encoding: identity" in req


@pytest.mark.parametrize(
    "response",
    [
        b"HTTP/1.1 404 Not Found\r\nContent-Type: application/json\r\n"
        b"Content-Length: 11\r\n\r\n" + _BODY,
        b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: 11\r\n\r\n" + _BODY,
        b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n"
        b"Content-Length: 11\r\n\r\n" + _BODY,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Type: application/json\r\nContent-Length: 11\r\n\r\n" + _BODY,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Encoding: gzip\r\nContent-Length: 11\r\n\r\n" + _BODY,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Range: bytes 0-10/11\r\nContent-Length: 11\r\n\r\n" + _BODY,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: 11\r\nContent-Length: 11\r\n\r\n" + _BODY,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: +11\r\n\r\n" + _BODY,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: 20\r\n\r\n" + _BODY,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: 5\r\n\r\n" + _BODY,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n" + _BODY,
    ],
    ids=[
        "status",
        "http10",
        "ctype",
        "dup-ctype",
        "encoding",
        "range",
        "dup-length",
        "signed-length",
        "short",
        "long",
        "no-length",
    ],
)
def test_rejected_responses_and_headers(pki, serve, response):
    c = cfg(pki)
    serve(c, response)
    with pytest.raises(OnlineError):
        wire.fetch(c, IEC_ID)


def test_rejected_large_declared(pki, serve):
    c = cfg(pki)
    serve(
        c,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: 262145\r\n\r\n" + b"a" * 262145,
    )
    with pytest.raises(OnlineError):
        wire.fetch(c, IEC_ID)


def test_rejected_large_chunked(pki, serve):
    c = cfg(pki)
    chunk = b"10000\r\n" + b"a" * 0x10000 + b"\r\n"
    serve(
        c,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n\r\n" + chunk * 5 + b"0\r\n\r\n",
    )
    with pytest.raises(OnlineError):
        wire.fetch(c, IEC_ID)


@pytest.mark.parametrize(
    "headers,body",
    [
        (b"Transfer-Encoding: chunked\r\nContent-Length: 11\r\n", _BODY),
        (b"Transfer-Encoding: gzip, chunked\r\n", b"b\r\n" + _BODY + b"\r\n0\r\n\r\n"),
        (b"Transfer-Encoding: chunked\r\n", b"zz\r\n" + _BODY + b"\r\n0\r\n\r\n"),
        (b"Transfer-Encoding: chunked\r\n", b"b\r\n" + _BODY),
    ],
    ids=["te-and-cl", "te-gzip", "bad-size", "truncated"],
)
def test_rejected_chunked(pki, serve, headers, body):
    c = cfg(pki)
    serve(
        c,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        + headers
        + b"\r\n"
        + body,
    )
    with pytest.raises(OnlineError):
        wire.fetch(c, IEC_ID)


@pytest.mark.parametrize("ident", ["0112/2///61987#ABA123", "x", ECLASS_ID])
def test_forced_off_network_no_external_request(pki, monkeypatch, ident):
    calls = []

    def _deny(*a, **k):
        calls.append(a)
        raise AssertionError("network attempted")

    monkeypatch.setattr(wire.socket, "create_connection", _deny)
    monkeypatch.setattr(
        wire, "_destination", lambda c: calls.append(c) or ("192.0.2.1", 9)
    )
    with pytest.raises(OnlineError):
        wire.fetch(cfg(pki), ident)
    assert calls == []


def test_tls_rejects_bad_ca_file(pki, serve):
    c = cfg(pki, ca=pki / "rogue.pem")
    seen = serve(c, _OK)
    with pytest.raises(OnlineError):
        wire.fetch(c, IEC_ID)
    assert seen == [] or not any(s.startswith(b"GET ") for s in seen)


def test_chunked_success(pki, serve):
    c = cfg(pki)
    serve(
        c,
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
        b"b\r\n" + _BODY + b"\r\n0\r\n\r\n",
    )
    assert wire.fetch(c, IEC_ID) == _BODY


def test_tls_rejects_wrong_san(pki, serve):
    c = cfg(pki)
    seen = serve(c, _OK)
    with pytest.raises(OnlineError):
        wire.fetch(cfg(pki, host="other.testing.org"), IEC_ID)
    assert not any(s.startswith(b"GET ") for s in seen)


def test_tls_rejects_rogue_client(pki, serve):
    c = cfg(pki, client="bad-client")
    seen = serve(c, _OK)
    with pytest.raises(OnlineError):
        wire.fetch(c, IEC_ID)
    assert seen == []


def test_rejects_redirect(pki, serve):
    c = cfg(pki)
    seen = serve(
        c,
        b"HTTP/1.1 302 Found\r\nLocation: https://evil.test/\r\n"
        b"Content-Type: application/json\r\nContent-Length: 11\r\n\r\n" + _BODY,
    )
    with pytest.raises(OnlineError):
        wire.fetch(c, IEC_ID)
    assert len(seen) == 1


def test_timeout_silent_server(pki, monkeypatch):
    lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    lsock.bind(("127.0.0.1", 0))
    lsock.listen(1)
    port = lsock.getsockname()[1]
    monkeypatch.setattr(wire, "_destination", lambda _c: ("127.0.0.1", port))
    try:
        with pytest.raises(OnlineError):
            wire.fetch(cfg(pki, timeout_seconds=1), IEC_ID)
    finally:
        lsock.close()


def test_tls_rejects_invalid_client_key(pki, serve, tmp_path):
    bad = tmp_path / "bad.key"
    bad.write_bytes(b"-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n")
    c = cfg(pki, key=bad)
    seen = serve(c, _OK)
    with pytest.raises(OnlineError):
        wire.fetch(c, IEC_ID)
    assert seen == [] or not any(s.startswith(b"GET ") for s in seen)


def _org(base, pki, prov, **kw):
    host, rel = _HOSTS[prov]
    d = base / "org-a" / prov
    d.mkdir(parents=True, exist_ok=True)
    for p in (base, base / "org-a", d):
        os.chmod(p, 0o700)
    conf = dict(
        provider=prov,
        org="org-a",
        enabled=True,
        release=rel,
        host=host,
        licence="lic-1",
        rights="internal-use",
        rights_until=4102444800,
        daily_limit=10,
        minute_limit=5,
        cache_seconds=600,
        allow_cache=True,
        timeout_seconds=5,
    )
    conf.update(kw)
    for n, b in (
        ("online.json", json.dumps(conf).encode()),
        ("client.pem", (pki / "client.pem").read_bytes()),
        ("client-key.pem", (pki / "client.key").read_bytes()),
    ):
        (d / n).write_bytes(b)
        os.chmod(d / n, 0o600)
    return json.dumps(conf).encode()


def _http(body: bytes) -> bytes:
    return (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body)
    ) + body


def _gets(seen):
    return [s for s in seen if s.startswith(b"GET ")]


@pytest.mark.parametrize("prov", ["eclass", "iec_cdd"])
def test_service_resolve_end_to_end(pki, serve, tmp_path, prov):
    base = type(tmp_path)(os.path.realpath(tmp_path)) / "online"
    base.mkdir()
    good = _org(base, pki, prov)
    c = online_config.load(base, "org-a", prov, int(time.time()))
    rel = c.release
    ident, path, body = _synthetic(prov, rel)
    secrets = [(pki / "client.key").read_text()]

    seen = serve(c, _http(body))
    r = online_service.resolve(base, "org-a", prov, ident, rel)
    gets = _gets(seen)
    assert len(gets) == 1
    assert gets[0].split(b"\r\n", 1)[0] == f"GET {path} HTTP/1.1".encode()
    assert r["cached"] is False and r["entry"]["canonicalId"] == ident
    assert r["sourceSha256"] == hashlib.sha256(body).hexdigest()
    assert r["release"] == rel and r["provider"] == prov
    assert r["internalUseOnly"] is True and r["embeddable"] is False
    if prov == "iec_cdd":
        assert r["entry"]["canonicalId"] == "0112/2///61987#ABA123#001"
        with pytest.raises(OnlineError):  # malformed (no version): refused, no GET
            online_service.resolve(base, "org-a", prov, "0112/2///61987#ABA123", rel)

    # cache hit: no new GET, same digest, one charged slot
    r2 = online_service.resolve(base, "org-a", prov, ident, rel)
    assert r2["cached"] is True and r2["sourceSha256"] == r["sourceSha256"]
    assert len(_gets(seen)) == 1
    st = online_service.status(base, "org-a", prov)
    assert st["remainingDaily"] == 9 and st["cachedCount"] == 1

    # release mismatch: refused, nothing charged
    with pytest.raises(OnlineError) as e:
        online_service.resolve(base, "org-a", prov, ident, rel + "x")
    assert str(e.value) == "unavailable"
    assert online_service.status(base, "org-a", prov)["remainingDaily"] == 9

    # expired rights refused, then restored
    _org(base, pki, prov, rights_until=1)
    with pytest.raises(OnlineError):
        online_service.resolve(base, "org-a", prov, ident, rel)
    (base / "org-a" / prov / "online.json").write_bytes(good)
    assert online_service.resolve(base, "org-a", prov, ident, rel)["cached"] is True
    assert len(_gets(seen)) == 1

    # bad data on wire: charged, not cached
    other = ident[:-1] + "2"
    seen2 = serve(c, _http(b'{"nope":1}'))
    with pytest.raises(OnlineError) as e2:
        online_service.resolve(base, "org-a", prov, other, rel)
    assert len(_gets(seen2)) == 1
    st = online_service.status(base, "org-a", prov)
    assert st["remainingDaily"] == 8 and st["cachedCount"] == 1

    text = repr(r) + repr(r2) + str(e.value) + str(e2.value) + repr(e2.value.__cause__)
    for s in secrets:
        assert s not in text
    assert "PRIVATE KEY" not in text


def _deadline_server(pki, monkeypatch, handler):
    stem = "srv-iec"
    sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    sctx.minimum_version = ssl.TLSVersion.TLSv1_2
    sctx.load_cert_chain(str(pki / f"{stem}.pem"), str(pki / f"{stem}.key"))
    sctx.verify_mode = ssl.CERT_REQUIRED
    sctx.load_verify_locations(cafile=str(pki / "ca.pem"))
    lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    lsock.bind(("127.0.0.1", 0))
    lsock.listen(1)
    lsock.settimeout(5)
    port = lsock.getsockname()[1]
    monkeypatch.setattr(wire, "_destination", lambda _c: ("127.0.0.1", port))
    stop, seen = threading.Event(), []

    def run():
        try:
            raw, _ = lsock.accept()
        except OSError:
            return
        try:
            raw.settimeout(5)
            handler(sctx, raw, stop, seen)
        except OSError:  # includes ssl.SSLError: expected client refusal
            pass
        finally:
            raw.close()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return lsock, t, stop, seen


def _finish(lsock, t, stop):
    stop.set()
    lsock.close()
    t.join(timeout=5)
    assert not t.is_alive()


def test_deadline_delayed_tls_handshake(pki, serve, monkeypatch):
    def handler(sctx, raw, stop, seen):
        stop.wait(5)  # hold TCP open, never start TLS until cleanup

    lsock, t, stop, _ = _deadline_server(pki, monkeypatch, handler)
    try:
        start = time.monotonic()
        with pytest.raises(OnlineError):
            wire.fetch(cfg(pki, timeout_seconds=1), IEC_ID)
        assert time.monotonic() - start < 2.5
    finally:
        _finish(lsock, t, stop)


def test_deadline_trickled_partial_body(pki, serve, monkeypatch):
    def handler(sctx, raw, stop, seen):
        with sctx.wrap_socket(raw, server_side=True) as conn:
            seen.append(_read_request(conn))
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b"Content-Length: 100\r\nConnection: close\r\n\r\n{"
            )
            while not stop.wait(0.2):
                conn.sendall(b" ")

    lsock, t, stop, seen = _deadline_server(pki, monkeypatch, handler)
    try:
        start = time.monotonic()
        with pytest.raises(OnlineError):
            wire.fetch(cfg(pki, timeout_seconds=1), IEC_ID)
        assert time.monotonic() - start < 2.5
    finally:
        _finish(lsock, t, stop)
    assert len(seen) == 1
    assert seen[0].startswith(f"GET {IEC_PATH} HTTP/1.1\r\n".encode())


_ISS, _AUD, _KID = "https://idp.test.invalid", "semantic-api", "k1"
_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_JWK = {**RSAAlgorithm.to_jwk(_KEY.public_key(), as_dict=True), "kid": _KID}


def _tok(org="org-a", perms=(ps._READ, ps._ONLINE)):
    c = {
        "iss": _ISS,
        "aud": _AUD,
        "sub": "u-1",
        "org": org,
        "exp": int(time.time()) + 600,
        "permissions": list(perms),
    }
    return {
        "Authorization": "Bearer "
        + jwt.encode(c, _KEY, algorithm="RS256", headers={"kid": _KID})
    }


def _synthetic(prov, rel):
    if prov == "eclass":
        return (
            ECLASS_ID,
            ECLASS_PATH,
            json.dumps(
                {
                    "irdi": ECLASS_ID,
                    "release": rel,
                    "preferredName": {"en": "FictionLength"},
                    "definition": {"en": "Fiction only."},
                    "propertyType": "non-dependent",
                    "propertyDataType": "String",
                }
            ).encode(),
        )
    return (
        IEC_ID,
        IEC_PATH,
        json.dumps(
            {
                "format": "studio-iec-cdd-property/1",
                "release": rel,
                "property": {
                    "canonicalId": IEC_ID,
                    "kind": "property",
                    "preferredName": {"en": "FictionWidth"},
                },
            }
        ).encode(),
    )


@pytest.fixture
def online_api(tmp_path, monkeypatch):
    base = type(tmp_path)(os.path.realpath(tmp_path)) / "online-api"
    base.mkdir()
    settings = get_settings()
    for name, value in dict(
        oidc_enabled=True,
        semantic_enabled=True,
        oidc_issuer_url=_ISS,
        oidc_audience=_AUD,
        semantic_online_enabled=True,
        semantic_online_root=base,
    ).items():
        monkeypatch.setattr(settings, name, value)
    validator = OIDCValidator(settings)
    validator._jwks_cache = {"keys": [_JWK]}
    monkeypatch.setitem(app.dependency_overrides, get_oidc_validator, lambda: validator)
    yield base, TestClient(app)


@pytest.mark.parametrize("prov", ["eclass", "iec_cdd"])
def test_api_online_end_to_end(pki, serve, online_api, prov):
    base, client = online_api
    _org(base, pki, prov)
    c = online_config.load(base, "org-a", prov, int(time.time()))
    ident, path, body = _synthetic(prov, c.release)
    seen = serve(c, _http(body))
    req = {"provider": prov, "identifier": ident, "release": c.release, "confirm": True}

    st = client.get("/api/semantic/private/online/status", headers=_tok())
    assert st.status_code == 200
    item = {i["provider"]: i for i in st.json()["providers"]}[prov]
    assert item["health"] == "ready" and item["remainingDaily"] == 10

    # strict: string "true" refused before any network
    bad = client.post(
        "/api/semantic/private/online", headers=_tok(), json={**req, "confirm": "true"}
    )
    assert bad.status_code == 422 and _gets(seen) == []

    # missing online permission: 403, no network
    r = client.post(
        "/api/semantic/private/online",
        headers=_tok(perms=("semantic:private:read",)),
        json=req,
    )
    assert r.status_code == 403 and _gets(seen) == []

    # org-b with correct permission cannot use org-a config
    r = client.post("/api/semantic/private/online", headers=_tok("org-b"), json=req)
    assert r.status_code == 503 and _gets(seen) == []
    st_b = client.get(
        "/api/semantic/private/online/status", headers=_tok("org-b")
    ).json()["providers"]
    assert all(i["health"] == "unavailable" for i in st_b)

    r = client.post("/api/semantic/private/online", headers=_tok(), json=req)
    assert r.status_code == 200, r.text
    d = r.json()
    gets = _gets(seen)
    assert len(gets) == 1
    assert gets[0].split(b"\r\n", 1)[0] == f"GET {path} HTTP/1.1".encode()
    assert d["cached"] is False and d["entry"]["canonicalId"] == ident
    assert d["sourceSha256"] == hashlib.sha256(body).hexdigest()

    # cache hit: no new GET, budget charged once
    r2 = client.post("/api/semantic/private/online", headers=_tok(), json=req)
    assert r2.status_code == 200 and r2.json()["cached"] is True
    assert len(_gets(seen)) == 1
    item = {
        i["provider"]: i
        for i in client.get(
            "/api/semantic/private/online/status", headers=_tok()
        ).json()["providers"]
    }[prov]
    assert item["remainingDaily"] == 9 and item["cachedCount"] == 1

    # daily budget exhausted -> 429, no GET
    _org(base, pki, prov, daily_limit=1)
    r3 = client.post(
        "/api/semantic/private/online",
        headers=_tok(),
        json={**req, "identifier": ident[:-1] + "2"},
    )
    assert r3.status_code == 429 and len(_gets(seen)) == 1
    assert "PRIVATE KEY" not in r.text + r2.text + r3.text
