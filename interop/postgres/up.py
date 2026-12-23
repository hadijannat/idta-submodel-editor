# SPDX-License-Identifier: MPL-2.0
"""Start a throwaway PostgreSQL for the exchange tests, in memory only.

Writes `admin.json` and `service.json` with new passwords into the given private
folder. Set `EXCHANGE_TEST_DATABASE` to it. The printed
`docker stop` command removes the container and everything in it.
"""

import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

from pg8000 import dbapi

# PostgreSQL 16, Alpine. Fetch it once: it is never pulled from here.
IMAGE = (
    "postgres@sha256:ef2235fd13b6cb29728a98ee17862ff5c9b7d20515a9b34804da4a45062695f6"
)


def docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def private(path: Path, text: str) -> Path:
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    return path


def main(folder: Path) -> None:
    folder = folder.resolve()
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.stat().st_mode & 0o077:
        raise SystemExit("the folder must be private (mode 0700)")
    name, owner, service = (secrets.token_hex(n) for n in (4, 24, 24))
    name = f"exchange-test-{name}"
    given = private(folder / "owner.password", owner)
    docker(
        *("run", "-d", "--rm", "--pull", "never", "--name", name),
        *("--tmpfs", "/var/lib/postgresql/data", "--memory", "1g"),
        *("-v", f"{given}:/run/owner.password:ro"),
        *("-e", "POSTGRES_PASSWORD_FILE=/run/owner.password"),
        *("-e", "POSTGRES_USER=owner", "-e", "POSTGRES_DB=exchange"),
        *("-p", "127.0.0.1::5432", IMAGE),
    )
    port = docker("port", name, "5432/tcp").rsplit(":", 1)[1]
    where = {"host": "127.0.0.1", "port": port, "database": "exchange"}
    for _ in range(60):
        try:
            db = dbapi.connect(
                "owner", password=owner, timeout=5, **where | {"port": int(port)}
            )
            break
        except Exception:
            time.sleep(0.5)
    else:
        docker("stop", name)
        raise SystemExit("PostgreSQL did not start")
    db.cursor().execute(f"CREATE ROLE service LOGIN PASSWORD '{service}'")
    db.commit()
    db.close()
    for role, password in (("owner", owner), ("service", service)):
        file = "admin.json" if role == "owner" else "service.json"
        private(folder / file, json.dumps(where | {"user": role, "password": password}))
    private(folder / "container", name)
    print(f"docker stop {name}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
