# SPDX-License-Identifier: MPL-2.0
"""A local Keycloak server with an isolated, TLS-only PostgreSQL backend."""

from __future__ import annotations

import json
import secrets
import subprocess
import time

from lab import IMPORT, IMPORT_REALM, KEYCLOAK, LOGIN, LOOPBACK, Lab, docker

POSTGRES = "postgres:18-bookworm@sha256:d010eedf02d9fddccef1645e12d6ea4154b2b412606e130bc2149740613fcbc0"
STORE = "identity-store"
ISSUER = "/realms/site"


class DatabaseLab(Lab):
    """Empty, memory-backed storage and keys scoped to this lab only."""

    extra_hosts = (("postgres", STORE),)

    def __init__(self, *, workers: int = 0):
        super().__init__(workers=workers)
        self.database = ""

    def start_identity(self):
        self.stack.callback(self.stop, "database")
        self._new_store()
        self.before_tls = self._start_server(provision=True)

    def restart_identity(self):
        """Start the stopped IdP against its existing store, without a realm import."""
        return self._start_server(provision=False)

    def replace_identity(self):
        raise RuntimeError("Use the database recovery procedure for this profile.")

    def sql(self, command: str) -> str:
        # Even generated credentials stay out of command arguments and reports.
        result = subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                self.database,
                "psql",
                "-XAtq",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "postgres",
                "-d",
                "postgres",
            ],
            check=False,
            input=command,
            text=True,
            capture_output=True,
            timeout=30,
        )
        if result.returncode:
            raise RuntimeError("The disposable database check failed.")
        return result.stdout.strip()

    def _new_store(self):
        if self.database:
            raise RuntimeError("A database is already running.")
        self.database_secret = secrets.token_urlsafe(36)
        hba = self.root / "postgres" / "client.conf"
        hba.write_text(
            "local all all trust\nhostssl identity studio_identity all scram-sha-256\n"
        )
        hba.chmod(0o644)
        self.database = self._start_private(
            "--network-alias",
            STORE,
            "--user=postgres",
            "--cap-drop=ALL",
            "--read-only",
            "--memory=1024m",
            "--cpus=2",
            "--tmpfs",
            "/var/lib/postgresql:rw,nosuid,nodev,noexec,uid=999,gid=999,mode=0700,size=512m",
            "--tmpfs",
            "/var/run/postgresql:rw,nosuid,nodev,noexec,uid=999,gid=999,mode=0700,size=4m",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,noexec,size=16m",
            "-v",
            f"{self.root}/postgres:/tls:ro",
            image=POSTGRES,
            uid=999,
            prepare="IFS= read -r POSTGRES_PASSWORD; export POSTGRES_PASSWORD",
            lines=(secrets.token_urlsafe(36),),
            command=(
                "sh",
                "-ec",
                (
                    "umask 077; cp /tls/tls.key /tmp/key; "
                    "exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/tls/tls.crt "
                    "-c ssl_key_file=/tmp/key -c hba_file=/tls/client.conf"
                ),
            ),
        )
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if docker("inspect", "-f", "{{.State.Running}}", self.database) != "true":
                raise RuntimeError("The temporary database did not start.")
            try:
                # The entrypoint first runs a setup-only server on a local socket.
                if self.sql("SHOW listen_addresses;"):
                    break
            except RuntimeError:
                pass
            time.sleep(0.25)
        else:
            raise TimeoutError("The temporary database never accepted connections.")
        self.sql(
            f"CREATE ROLE studio_identity LOGIN PASSWORD '{self.database_secret}';\n"
            "CREATE DATABASE identity OWNER studio_identity;\n"
        )

    def _start_server(self, *, provision: bool):
        if self.idp or not self.database:
            raise RuntimeError("Unexpected identity service state.")
        port = self.login_port
        prepare = "IFS= read -r KC_DB_PASSWORD; export KC_DB_PASSWORD"
        lines = (self.database_secret,)
        if provision:
            prepare += "; " + IMPORT_REALM
            lines += (json.dumps(self.realm),)
        self.idp = self._start_private(
            "--memory=1536m",
            "--network-alias",
            LOGIN,
            "-p",
            f"{LOOPBACK}:{port}:{port}",
            "-v",
            f"{self.root}/login:/tls:ro",
            "-v",
            f"{self.ca}:/trust/ca.pem:ro",
            *(("--tmpfs", IMPORT) if provision else ()),
            image=KEYCLOAK,
            uid=1000,
            prepare=prepare,
            lines=lines,
            command=(
                "/opt/keycloak/bin/kc.sh",
                "start",
                "--cache=local",
                "--db=postgres",
                f"--db-url=jdbc:postgresql://{STORE}:5432/identity?sslmode=verify-full&sslrootcert=/trust/ca.pem",
                "--db-username=studio_identity",
                "--http-enabled=false",
                f"--hostname=https://{LOGIN}:{port}",
                f"--https-port={port}",
                "--https-certificate-file=/tls/tls.crt",
                "--https-certificate-key-file=/tls/tls.key",
                *(["--import-realm"] if provision else []),
            ),
        )
        self._wait(
            self.idp,
            f"https://{LOOPBACK}:{port}{ISSUER}/.well-known/openid-configuration",
        )
        return self.database_tls_connections()

    def database_tls_connections(self):
        sessions = self.sql(
            "SELECT count(*), count(*) FILTER (WHERE ssl) "
            "FROM pg_stat_activity JOIN pg_stat_ssl USING (pid) "
            "WHERE usename='studio_identity' AND datname='identity';"
        )
        count, encrypted = map(int, sessions.split("|"))
        if count < 1 or count != encrypted:
            raise RuntimeError("Expected only TLS database connections.")
        return count
