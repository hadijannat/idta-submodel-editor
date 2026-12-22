# SPDX-License-Identifier: MPL-2.0
"""Isolated local P402 repository: PostgreSQL + Tractus-X DTR + BaSyx."""

import os
import secrets
import time

import runtime
from runtime import HARDEN, HERE, LABEL, PY, LabError, _bind, _ID, _local_only, docker
from transport import Transport, TransportError

PG = "postgres@sha256:ef2235fd13b6cb29728a98ee17862ff5c9b7d20515a9b34804da4a45062695f6"
DTR = "tractusx/sldt-digital-twin-registry@sha256:56c525fc277f8ddde3106aeaaa5c6b12031b7fba15d23bf9adf8d4779d8e315c"
BASYX = "eclipsebasyx/aas-environment@sha256:8b4dcb8a5d1652185fb230a052a5cacd4eea58e4c79ab145e21352afe89f00b3"
MONGO = "mongo@sha256:8de574ce88c80b8bf7b839c3f327fabe271445dd05ea0ad8761e396a7d551ba2"
TENANT = "BPNL000000000001"  # test only
BOUND = 160.0
_HEALTH = {
    "dtr": "http://dtr:8080/actuator/health",
    "basyx": "http://basyx:8081/shells",
}
assert HARDEN  # applied by runtime.Lab.run


class Storage(runtime.Lab):
    def _envfile(self, name, pairs) -> str:
        d = self.root / "env"
        d.mkdir(mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
        path = d / f"{name}.env"
        for k, v in pairs.items():
            if "\n" in k + v or "\r" in k + v or "=" in k:
                raise LabError("unsafe env entry")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(f"{k}={v}\n" for k, v in pairs.items()))
        return str(path)

    def start(self) -> None:
        _local_only()
        self.root.mkdir(mode=0o700)  # exclusive
        os.chmod(self.root, 0o700)
        (self.root / "keys").mkdir(mode=0o700)
        nid = docker(
            [
                "network",
                "create",
                "--internal",
                "--label",
                f"{LABEL}={self.prefix}",
                self.prefix + "-net",
            ]
        )
        if not _ID.match(nid):
            raise LabError("unexpected network id")
        self.network = nid
        self.t = Transport(self.prefix + "-verifier", self.root / "keys")
        self.run(
            "verifier",
            PY,
            "--network-alias",
            "verifier",
            "--mount",
            _bind(HERE / "bridge.py", "/opt/bridge.py"),
            cmd=("tail", "-f", "/dev/null"),
        )
        pw = secrets.token_urlsafe(32)
        rpw = secrets.token_hex(32)
        pg_env = self._envfile(
            "postgres",
            {
                "POSTGRES_USER": "postgres",
                "POSTGRES_PASSWORD": pw,
            },
        )
        del pw
        self.run(
            "postgres",
            PG,
            "--user",
            "postgres",
            "--tmpfs",
            "/var/run/postgresql:rw,mode=1777",
            "--network-alias",
            "postgres",
            "--env-file",
            pg_env,
        )
        self._wait("postgres")
        self._sql(
            "CREATE ROLE registry LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE"
            f" NOREPLICATION NOBYPASSRLS PASSWORD '{rpw}';"
            "CREATE DATABASE dtr OWNER registry;"
            "REVOKE ALL ON DATABASE dtr FROM PUBLIC;"
        )
        self._registry(rpw)
        del rpw
        # internal net only, no published ports; image-declared /data/db + /data/configdb anonymous volumes persist across restart
        self.run(
            "mongo",
            MONGO,
            "--user",
            "mongodb",
            "--tmpfs",
            "/home/mongodb:rw,mode=1777",
            "--network-alias",
            "mongo",
            cmd=("mongod", "--bind_ip_all"),
        )
        self._wait("mongo")
        bx_env = self._envfile(
            "basyx",
            {
                "BASYX_BACKEND": "MongoDB",
                "SPRING_MONGODB_HOST": "mongo",
                "SPRING_MONGODB_PORT": "27017",
                "SPRING_MONGODB_DATABASE": "aasenvironment",
                "SPRING_DATA_MONGODB_HOST": "mongo",
                "SPRING_DATA_MONGODB_PORT": "27017",
                "SPRING_DATA_MONGODB_DATABASE": "aasenvironment",
            },
        )
        self.run("basyx", BASYX, "--network-alias", "basyx", "--env-file", bx_env)
        self._wait("dtr")
        self._wait("basyx")

    def _sql(self, statements) -> None:
        """As the owner of the server, without a trace of the passwords in its log."""
        sql = (
            "SET log_statement='none';SET log_min_error_statement=panic;"
            f"SET log_min_messages=panic;{statements}\n"
        ).encode()
        try:
            self.exec(
                "postgres",
                "psql",
                "-X",
                "-qAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "postgres",
                "-d",
                "postgres",
                data=sql,
            )
        except LabError:
            raise LabError("registry role change failed") from None

    def _registry(self, password) -> None:
        env = self._envfile(
            f"dtr-{secrets.token_hex(4)}",
            {
                "SPRING_PROFILES_ACTIVE": "local",
                "SERVER_PORT": "8080",
                "SPRING_DATASOURCE_URL": "jdbc:postgresql://postgres:5432/dtr",
                "SPRING_DATASOURCE_DRIVERCLASSNAME": "org.postgresql.Driver",
                "SPRING_DATASOURCE_USERNAME": "registry",
                "SPRING_DATASOURCE_PASSWORD": password,
                "SPRING_H2_CONSOLE_ENABLED": "false",
                "REGISTRY_IDM_OWNINGTENANTID": TENANT,
            },
        )
        self.run(
            "dtr",
            DTR,
            "--platform",
            "linux/amd64",
            "--network-alias",
            "dtr",
            "--env-file",
            env,
        )

    def renew_registry_password(self, between) -> None:
        """Change it in the database, then in the registry, which takes it at start.

        `between` runs while the registry still holds the old one.
        """
        password = secrets.token_hex(32)
        self._sql(
            f"ALTER ROLE registry PASSWORD '{password}';"
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE usename = 'registry';"
        )
        between()
        self.remove("dtr")
        self._registry(password)
        self._wait("dtr")

    def _wait(self, role) -> None:
        deadline = time.monotonic() + BOUND
        while time.monotonic() < deadline:
            st = docker(["inspect", "-f", "{{.State.Status}}", self._owned[role]])
            if st in ("exited", "dead", "removing"):
                raise LabError(f"{role} stopped unexpectedly ({st})")
            try:
                if role == "mongo":
                    self.exec(
                        "mongo",
                        "mongosh",
                        "--quiet",
                        "--host",
                        "127.0.0.1",
                        "--eval",
                        "db.adminCommand('ping')",
                    )
                    return
                if role == "postgres":
                    # TCP only: init-phase temp server listens on socket only
                    self.exec(
                        "postgres",
                        "pg_isready",
                        "-q",
                        "-h",
                        "127.0.0.1",
                        "-p",
                        "5432",
                        "-U",
                        "postgres",
                        "-d",
                        "postgres",
                    )
                    return
                status, _, _ = self.t.request("GET", _HEALTH[role])
                if status == 200:
                    return
            except (LabError, TransportError):
                pass
            time.sleep(2)
        raise LabError(f"{role} not healthy within {int(BOUND)}s")

    def restart(self, role) -> None:
        if role not in ("postgres", "mongo", "dtr", "basyx", "verifier"):
            raise LabError("role not allowed")
        cid = self._owned.get(role)
        if cid is None:
            raise LabError("container not owned by this lab")
        lbl = docker(["inspect", "-f", f'{{{{index .Config.Labels "{LABEL}"}}}}', cid])
        if lbl != self.prefix:
            raise LabError("label mismatch; refusing restart")
        docker(["restart", cid])  # anonymous data VOLUME persists
        if role != "verifier":
            self._wait(role)
