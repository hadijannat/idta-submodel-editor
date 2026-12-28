# SPDX-License-Identifier: MPL-2.0
"""Ephemeral loopback TLS lab with an isolated, synthetic Keycloak realm.

Used only by the release rehearsal. No remote hosts, downloaded images, external
identity accounts or workstation trust store changes are needed at run time.
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import tempfile
import time
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

KEYCLOAK = "quay.io/keycloak/keycloak@sha256:5a236ae4dd8ece77490115bace15a11a4d15e9cbcf58a490b95a7da2cd71d32a"
LOGIN = "login.studio.localhost"
CLIENT = "studio-web"
AUDIENCE = "studio-api"
ROLES = ("issue", "author", "inspect", "monitor")
LOOPBACK = "127.0.0.1"
IMPORT = "/opt/keycloak/data/import:rw,nosuid,nodev,noexec,uid=1000,mode=0700,size=8m"
IMPORT_REALM = 'IFS= read -r realm; printf "%s" "$realm" > /opt/keycloak/data/import/site-realm.json'


def docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True, timeout=120
    ).stdout.strip()


def require_local() -> None:
    if "DOCKER_HOST" in os.environ or not docker(
        "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
    ).startswith("unix://"):
        raise RuntimeError("The rehearsal needs a local Docker socket.")


def _port() -> int:
    with socket.socket() as sock:
        sock.bind((LOOPBACK, 0))
        return sock.getsockname()[1]


def _certificates(
    folder: Path,
    extra: tuple[tuple[str, str], ...] = (),
    client_certs: frozenset[str] = frozenset(),
) -> dict[str, str]:
    """One temporary trust root, separate keys for login and application."""
    now = datetime.now(UTC)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Studio temporary lab")])

    def certificate(subject, public_key):
        return (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(name)
            .public_key(public_key)
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                critical=False,
            )
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=2))
        )

    ca = (
        certificate(name, ca_key.public_key())
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    (folder / "ca.pem").write_bytes(ca.public_bytes(pem))
    hashes_by_name = {}
    for service, host in [("web", "localhost"), ("login", LOGIN), *extra]:
        path = folder / service
        path.mkdir()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = key.public_key()
        leaf = (
            certificate(
                x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]), public
            )
            .add_extension(
                x509.BasicConstraints(ca=False, path_length=None), critical=True
            )
            .add_extension(
                x509.SubjectAlternativeName(
                    [x509.DNSName(host), x509.IPAddress(ipaddress.ip_address(LOOPBACK))]
                ),
                critical=False,
            )
            .add_extension(
                x509.ExtendedKeyUsage(
                    [
                        ExtendedKeyUsageOID.CLIENT_AUTH
                        if service in client_certs
                        else ExtendedKeyUsageOID.SERVER_AUTH
                    ]
                ),
                critical=False,
            )
            .sign(ca_key, hashes.SHA256())
        )
        (path / "tls.crt").write_bytes(leaf.public_bytes(pem))
        (path / "tls.key").write_bytes(
            key.private_bytes(
                pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
        spki = public.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        hashes_by_name[service] = base64.b64encode(
            hashlib.sha256(spki).digest()
        ).decode()
    return hashes_by_name


def _realm(origin: str, users: dict[str, str]) -> dict:
    assignments = {role: [role] for role in ROLES}
    assignments.update(full=["issue", "author", "inspect"], denied=[])
    return {
        "realm": "site",
        "enabled": True,
        "sslRequired": "all",
        "accessTokenLifespan": 600,
        "ssoSessionIdleTimeout": 1800,
        "ssoSessionMaxLifespan": 43200,
        "registrationAllowed": False,
        "roles": {"client": {AUDIENCE: [{"name": role} for role in ROLES]}},
        "clients": [
            {
                "clientId": AUDIENCE,
                "enabled": True,
                "bearerOnly": True,
                "protocol": "openid-connect",
            },
            {
                "clientId": CLIENT,
                "enabled": True,
                "protocol": "openid-connect",
                "publicClient": True,
                "standardFlowEnabled": True,
                "directAccessGrantsEnabled": False,
                "implicitFlowEnabled": False,
                "redirectUris": [origin + "/studio-assets/signed-in.html"],
                "webOrigins": [origin],
                "attributes": {"pkce.code.challenge.method": "S256"},
                "protocolMappers": [
                    {
                        "name": "Studio API",
                        "protocol": "openid-connect",
                        "protocolMapper": "oidc-audience-mapper",
                        "config": {
                            "included.client.audience": AUDIENCE,
                            "access.token.claim": "true",
                            "id.token.claim": "false",
                        },
                    }
                ],
            },
        ],
        "users": [
            {
                "id": str(uuid4()),
                "username": user,
                "firstName": "Synthetic",
                "lastName": user,
                "enabled": True,
                "email": f"{user}@example.invalid",
                "emailVerified": True,
                "credentials": [
                    {"type": "password", "value": password, "temporary": False}
                ],
                "clientRoles": {AUDIENCE: assignments.get(user, ["author"])},
            }
            for user, password in users.items()
        ],
    }


class Lab:
    """A unique project with explicit ownership of each disposable resource."""

    extra_hosts: tuple[tuple[str, str], ...] = ()
    client_certs: frozenset[str] = frozenset()

    def __init__(self, *, workers: int = 0):
        self.stack = ExitStack()
        self.id = "studio-qa-" + uuid4().hex[:12]
        self.web_port, self.login_port = _port(), _port()
        while self.web_port == self.login_port:
            self.login_port = _port()
        self.origin = f"https://localhost:{self.web_port}"
        self.issuer = f"https://{LOGIN}:{self.login_port}/realms/site"
        self.users = {
            name: secrets.token_urlsafe(24)
            for name in (
                *ROLES,
                "full",
                "denied",
                *(f"trial-{i:02}" for i in range(workers)),
            )
        }
        self.idp = self.web = self.peer = self.client = ""

    def __enter__(self):
        require_local()
        try:
            self.root = Path(
                self.stack.enter_context(tempfile.TemporaryDirectory(prefix=self.id))
            )
            self.pins = _certificates(self.root, self.extra_hosts, self.client_certs)
            self.ca = self.root / "ca.pem"
            self.trust = ssl.create_default_context(cafile=str(self.ca))
            self.realm = _realm(self.origin, self.users)
            self.env = self.root / "service.env"
            self.env.write_text(
                f"OIDC_ISSUER_URL={self.issuer}\nOIDC_AUDIENCE={AUDIENCE}\nOIDC_CLIENT_ID={CLIENT}\n"
                f"SECRET_KEY={secrets.token_urlsafe(48)}\nSSL_CERT_FILE=/trust/ca.pem\n"
            )
            # Non-root processes can read just their mounted file, the private
            # parent directory is mode 0700 and is never mounted into a container.
            for path in self.root.glob("*/tls.*"):
                path.chmod(0o644)
            docker("network", "create", "--label", f"studio.qa={self.id}", self.id)
            self.stack.callback(docker, "network", "rm", self.id)
            self.stack.callback(self.stop, "web")
            self.stack.callback(self.stop, "peer")
            self.stack.callback(self.stop, "idp")
            self.stack.callback(self.stop, "client")
            self.start_identity()
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self, *exc):
        self.stack.close()

    def stop(self, target: str) -> None:
        cid = getattr(self, target)
        if cid:
            self._remove_owned(cid)
            setattr(self, target, "")

    def _remove_owned(self, cid: str) -> None:
        if not re.fullmatch(r"[a-f0-9]{64}", cid):
            raise ValueError("Invalid container identity.")
        actual = docker("inspect", "-f", '{{index .Config.Labels "studio.qa"}}', cid)
        if actual != self.id:
            raise RuntimeError("Unexpected container owner.")
        docker("rm", "-f", cid)

    def _run(self, *args: str) -> str:
        cid = docker(
            "run",
            "--pull=never",
            "--detach",
            "--network",
            self.id,
            "--label",
            f"studio.qa={self.id}",
            "--security-opt=no-new-privileges",
            "--log-opt=max-size=8m",
            "--log-opt=max-file=3",
            *args,
        )
        if not re.fullmatch(r"[a-f0-9]{64}", cid):
            raise RuntimeError("Unexpected container ID.")
        return cid

    def _start_private(
        self,
        *options: str,
        image: str,
        uid: int,
        prepare: str,
        lines: tuple[str, ...],
        command: tuple[str, ...],
    ) -> str:
        """Send disposable credentials via stdin, outside argv and Docker metadata.

        The pinned image runs fixed setup commands under its service UID. Only
        applications requiring files use private tmpfs paths. Never interpolate
        a supplied value in the shell program.
        """
        if not lines or any(not v or any(c in v for c in "\r\n\0") for v in lines):
            raise ValueError("Expected complete, nonempty lines of lab input.")
        cid = self._run(
            *options,
            "--tmpfs",
            f"/run/studio:rw,nosuid,nodev,noexec,uid={uid},mode=0700,size=1m",
            "--entrypoint",
            "/bin/sh",
            image,
            "-ec",
            "umask 077; mkfifo /run/studio/input; "
            "exec 3</run/studio/input; rm /run/studio/input; "
            "{ " + prepare + '; } <&3; exec 3<&-; exec "$@"',
            "studio-lab",
            *command,
        )
        try:
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "-i",
                    cid,
                    "/bin/sh",
                    "-ec",
                    (
                        "until [ -p /run/studio/input ]; do sleep 0.1; done; "
                        "exec cat > /run/studio/input"
                    ),
                ],
                input=("\n".join(lines) + "\n").encode(),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=30,
            )
        except BaseException:
            self._remove_owned(cid)
            raise
        return cid

    def _wait(self, cid: str, url: str) -> None:
        deadline = time.monotonic() + 120
        with httpx.Client(verify=self.trust, timeout=4, trust_env=False) as client:
            while time.monotonic() < deadline:
                try:
                    if client.get(url).status_code == 200:
                        return
                except httpx.TransportError:
                    pass
                if docker("inspect", "-f", "{{.State.Running}}", cid) != "true":
                    raise RuntimeError("The isolated service stopped before readiness.")
                time.sleep(0.5)
        raise TimeoutError("The isolated service did not become ready.")

    def replace_identity(self) -> None:
        self.stop("idp")
        self.start_identity()

    def start_identity(self):
        if self.idp:
            raise RuntimeError("Stop the old identity service first.")
        port = self.login_port
        self.idp = self._start_private(
            "--memory=1536m",
            "--network-alias",
            LOGIN,
            "--network-alias",
            "identity-fixture",
            "-p",
            f"{LOOPBACK}:{port}:{port}",
            "-v",
            f"{self.root}/login:/tls:ro",
            "--tmpfs",
            IMPORT,
            image=KEYCLOAK,
            uid=1000,
            prepare=IMPORT_REALM,
            lines=(json.dumps(self.realm),),
            command=(
                "/opt/keycloak/bin/kc.sh",
                "start-dev",
                "--import-realm",
                "--http-enabled=false",
                f"--hostname=https://{LOGIN}:{port}",
                f"--https-port={port}",
                "--https-certificate-file=/tls/tls.crt",
                "--https-certificate-key-file=/tls/tls.key",
            ),
        )
        self._wait(
            self.idp,
            f"https://{LOOPBACK}:{port}/realms/site/.well-known/openid-configuration",
        )

    def start_web(
        self, image: str, *, paired_port: int | None = None, peer: bool = False
    ):
        """For the paired load trial only, assign each copy a dedicated loopback port."""
        if peer and paired_port is None:
            raise ValueError("A peer needs a separate port.")
        target = "peer" if peer else "web"
        if getattr(self, target):
            raise RuntimeError("Stop the old web service first.")
        port = self.web_port if paired_port is None else paired_port
        if type(port) is not int or not (1024 <= port <= 65535):
            raise ValueError("Use a local unprivileged port.")
        identifier = docker("image", "inspect", "--format", "{{.Id}}", image)
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", identifier):
            raise ValueError("Use one locally installed application image.")
        cid = self._run(
            "--network-alias",
            "peer-fixture" if peer else "web-fixture",
            "--read-only",
            "--cap-drop=ALL",
            "--memory=1536m",
            "--cpus=2" if paired_port is not None else "--cpus=3",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=128m",
            "--env-file",
            str(self.env),
            "-p",
            f"{LOOPBACK}:{port}:8443",
            "-v",
            f"{self.root}/web:/tls:ro",
            "-v",
            f"{self.ca}:/trust/ca.pem:ro",
            identifier,
        )
        setattr(self, target, cid)
        self._wait(cid, f"https://{LOOPBACK}:{port}/health/ready")
