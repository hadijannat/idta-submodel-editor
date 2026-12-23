# SPDX-License-Identifier: MPL-2.0
"""What the PostgreSQL store does without a database: faults and encrypted sign-in."""

import datetime
import json
import socket
import sqlite3
import ssl
import threading
import time

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.services.exchange import postgres
from app.services.exchange.store import Unavailable, database_fault

pytest.importorskip("pg8000")


@pytest.mark.parametrize(
    ("code", "again"),
    [
        *((c, True) for c in ("08006", "57P01", "57P03", "53300", "55P03", "40001")),
        *((c, True) for c in ("40P01", "25P03", "57014", "28P01", "28000", "3D000")),
        *((c, True) for c in ("25006", "0A000", "")),  # "": the connection broke
        *((c, False) for c in ("42601", "42501", "22P05", "XX000")),
    ],
)
def test_which_faults_are_worth_another_try(code, again):
    given = {"C": code, "M": "secret value"} if code else "broken pipe"
    fault = postgres._fault(postgres.exceptions.DatabaseError(given))
    assert isinstance(fault, sqlite3.OperationalError) and "secret" not in str(fault)
    with pytest.raises(Unavailable if again else sqlite3.OperationalError) as caught:
        database_fault(fault)
    assert isinstance(caught.value, Unavailable) is again


@pytest.mark.parametrize("code", ["23505", "23503", "23514", "P0001"])
def test_a_refused_row_is_never_temporary(code):
    fault = postgres._fault(postgres.exceptions.DatabaseError({"C": code, "M": "x"}))
    assert isinstance(fault, sqlite3.IntegrityError)


def certificate(folder, name, host, issuer=None):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    made = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer[0].subject if issuer else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(hours=1))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=issuer is None, path_length=None), True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), False)
    )
    if issuer is None:
        usage = dict.fromkeys(
            "digital_signature content_commitment key_encipherment data_encipherment"
            " key_agreement encipher_only decipher_only".split(),
            False,
        )
        made = made.add_extension(
            x509.KeyUsage(key_cert_sign=True, crl_sign=True, **usage), True
        ).add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False
        )
    else:
        made = made.add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer[0].public_key()),
            False,
        )
    cert = made.sign(issuer[1] if issuer else key, hashes.SHA256())
    pem = serialization.Encoding.PEM
    path = folder / f"{name}.pem"
    path.write_bytes(
        cert.public_bytes(pem)
        + key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    return cert, key, path


def settings(tmp_path, port, **more):
    path = tmp_path / "s.json"
    path.write_text(
        json.dumps(
            {"host": "localhost", "port": str(port), "database": "d"}
            | {"user": "service", "password": "the-password"}
            | more
        )
    )
    path.chmod(0o600)
    return path


@pytest.mark.parametrize("case", ["right", "wrong CA", "wrong host", "no TLS"])
def test_the_password_only_goes_to_the_right_server(tmp_path, case):
    ca = certificate(tmp_path, "ca", "ca")
    other = certificate(tmp_path, "other", "ca")
    host = "elsewhere" if case == "wrong host" else "localhost"
    mine = certificate(tmp_path, "server", host, ca)[2]
    trusted = (other if case == "wrong CA" else ca)[2]
    got: list[bytes] = []
    listener = socket.create_server(("127.0.0.1", 0))

    def serve():
        conn, _ = listener.accept()
        with conn:
            conn.settimeout(10)
            assert len(conn.recv(8)) == 8  # asks for TLS
            if case == "no TLS":
                conn.sendall(b"N")
                got.append(conn.recv(4096))
                return
            conn.sendall(b"S")
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(mine)
            try:
                with context.wrap_socket(conn, server_side=True) as safe:
                    got.append(safe.recv(4096))
                    safe.sendall(b"R\x00\x00\x00\x08\x00\x00\x00\x03")  # the password?
                    got.append(safe.recv(4096))
            except OSError:
                pass

    t = threading.Thread(target=serve)
    t.start()
    with listener, pytest.raises((sqlite3.OperationalError, OSError)):
        postgres._open(settings(tmp_path, listener.getsockname()[1], ca=str(trusted)))
    t.join(20)
    assert (b"the-password" in b"".join(got)) is (case == "right"), got


def test_a_silent_server_is_given_up(tmp_path, monkeypatch):
    monkeypatch.setattr(postgres, "TIMEOUT", 0.3)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        path = settings(tmp_path, listener.getsockname()[1], host="127.0.0.1")
        began = time.monotonic()
        with pytest.raises(sqlite3.OperationalError) as caught:
            postgres._open(path)
    assert time.monotonic() - began < 5
    assert caught.value.sqlite_errorcode == sqlite3.SQLITE_BUSY
