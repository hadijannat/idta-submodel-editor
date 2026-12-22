# SPDX-License-Identifier: MPL-2.0
"""Isolated lab key provisioning."""

import datetime
import ipaddress
import json
import os
import re
import secrets
import uuid
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from jwt.algorithms import RSAAlgorithm

ROLES = ("supplier", "buyer", "denied")


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=3072)


def _mkdir(p: Path) -> None:
    p.mkdir(mode=0o700)  # raises FileExistsError if present
    os.chmod(p, 0o700)


def _write(p: Path, data: bytes) -> None:
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(p, 0o600)


def _replace(p: Path, data: bytes) -> None:
    """Readers see the old file or the new one, never half of it."""
    new = p.with_name(f".new-{p.name}")
    new.unlink(missing_ok=True)  # of a run that was killed
    _write(new, data)
    os.replace(new, p)


def _jwk(key, kid: str) -> bytes:
    d = json.loads(RSAAlgorithm.to_jwk(key))
    d.update(kid=kid, alg="RS256", use="sig")
    return json.dumps(d).encode()


def _pkcs8(key) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _cert(key, cn: str) -> bytes:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM)


def tls(folder: Path, address: str = "127.0.0.1") -> tuple[Path, Path]:
    """A certificate for a listener on this computer. It is its own authority."""
    key, name = _key(), x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "lab")])
    now, hour = (
        datetime.datetime.now(datetime.timezone.utc),
        datetime.timedelta(hours=1),
    )
    who = x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))])
    made = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - hour)
        .not_valid_after(now + 24 * hour)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(who, critical=False)
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    _write(folder / "tls-cert.pem", made.public_bytes(serialization.Encoding.PEM))
    _write(folder / "tls-key.pem", _pkcs8(key))
    return folder / "tls-cert.pem", folder / "tls-key.pem"


def management(root: Path, role: str) -> None:
    """The key for the management address alone, for the worker of that side."""
    for line in (root / role / "runtime.properties").read_text("utf-8").splitlines():
        name, _, value = line.partition("=")
        if name == "web.http.management.auth.key":
            _replace(root / role / "management.key", value.encode())


def provision(root: Path) -> None:
    root = Path(root)
    _mkdir(root)

    signing = {r: _key() for r in ROLES}
    for role in ROLES:
        d = root / role
        _mkdir(d)
        _write(d / "private.json", _jwk(signing[role], role))
        for peer in ROLES:
            _write(d / f"{peer}.public.json", _jwk(signing[peer].public_key(), peer))
        transfer = _key()
        _write(d / "transfer-key.pem", _pkcs8(transfer))
        _write(d / "transfer-cert.pem", _cert(transfer, f"{role}-transfer"))

    inspector = root / "inspector"
    _mkdir(inspector)
    receipt = _key()
    _write(inspector / "receipt-key.pem", _pkcs8(receipt))
    _write(
        root / "receipt-public.pem",
        receipt.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ),
    )


def configure(root: Path, databases: dict | None = None) -> None:
    """`databases` holds the password of each connector that has a database."""
    root = Path(root)
    for role in ROLES:
        h = f"http://{role}"
        props = {
            "edc.participant.id": role,
            "edc.hostname": role,
            "web.http.port": "8181",
            "web.http.path": "/api",
            "web.http.management.port": "8188",
            "web.http.management.path": "/management",
            "web.http.management.auth.type": "tokenbased",
            "web.http.management.auth.key": secrets.token_hex(32),
            "web.http.control.port": "8183",
            "web.http.control.path": "/control",
            "web.http.protocol.port": "8184",
            "web.http.protocol.path": "/protocol",
            "edc.dsp.callback.address": f"{h}:8184/protocol",
            "edc.control.endpoint": f"{h}:8183/control",
            "edc.dpf.selector.url": f"{h}:8183/control/v1/dataplanes",
            "edc.transfer.proxy.token.signer.privatekey.alias": "private-key",
            "edc.transfer.proxy.token.verifier.publickey.alias": "public-key",
            "edc.transfer.send.retry.limit": "3",
            "edc.transfer.send.retry.base-delay.ms": "500",
            "edc.transfer.state-machine.iteration-wait-millis": "50",
            "edc.negotiation.send.retry.limit": "1",
            "edc.negotiation.send.retry.base-delay.ms": "100",
            "edc.negotiation.state-machine.iteration-wait-millis": "50",
            "edc.data.plane.selector.state-machine.iteration-wait-millis": "100",
            "edc.dataplane.send.retry.limit": "1",
            "edc.dataplane.state-machine.iteration-wait-millis": "50",
            "edc.core.retry.retries.max": "1",
            "edc.policy.monitor.period": "PT2S",
        }
        if role in (databases or {}):
            props |= {
                "edc.datasource.default.url": f"jdbc:postgresql://db-{role}:5432/edc",
                "edc.datasource.default.user": "edc",
                "edc.datasource.default.password": databases[role],
                "edc.sql.schema.autocreate": "true",
                "lab.vault.file": "/state/vault",
                # Owner of the leases in the database. The same one after a restart, so
                # the connector goes on at once with what it was working on.
                "edc.runtime.id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"lab:{role}")),
            }
        body = "".join(f"{k}={v}\n" for k, v in props.items())
        _write(root / role / "runtime.properties", body.encode())
        management(root, role)


def renew(root: Path, role: str) -> None:
    """New signing, transfer and management keys for one participant.

    Workers read them for every request. A connector reads its own keys and those of its
    peers only when it starts.
    """
    root = Path(root)
    path = root / role / "runtime.properties"
    text, found = re.subn(
        r"(?m)^(web\.http\.management\.auth\.key)=.*$",
        lambda m: f"{m[1]}={secrets.token_hex(32)}",
        path.read_text("utf-8"),
    )
    if found != 1:
        raise ValueError("no management key to renew")
    signing, transfer = _key(), _key()
    _replace(root / role / "private.json", _jwk(signing, role))
    for peer in ROLES:
        public = _jwk(signing.public_key(), role)
        _replace(root / peer / f"{role}.public.json", public)
    _replace(root / role / "transfer-key.pem", _pkcs8(transfer))
    _replace(root / role / "transfer-cert.pem", _cert(transfer, f"{role}-transfer"))
    _replace(path, text.encode())
    management(root, role)
