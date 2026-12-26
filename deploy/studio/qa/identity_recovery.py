# SPDX-License-Identifier: MPL-2.0
"""A local cold restore of a synthetic Keycloak database with Studio kept offline."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
from cryptography.fernet import Fernet, InvalidToken
from database_lab import ISSUER, POSTGRES, DatabaseLab
from lab import KEYCLOAK, LOGIN, LOOPBACK
from rehearse import browser, check_audit, image_id, web_log

ADMIN = "recovery-fixture"
USERS = "/admin/realms/site/users"


class IdentityLab(DatabaseLab):
    """No connection parameters, accounts or realm data from outside the lab."""

    def __init__(self):
        super().__init__(workers=2)
        self.admin_secret = secrets.token_urlsafe(36)
        self.subjects: dict[str, str] = {}

    def start_identity(self):
        realm = json.loads(self.realm.read_text())
        realm["clients"].append(
            {
                "clientId": ADMIN,
                "secret": self.admin_secret,
                "serviceAccountsEnabled": True,
                "publicClient": False,
                "standardFlowEnabled": False,
                "directAccessGrantsEnabled": False,
                "protocol": "openid-connect",
            }
        )
        realm["users"].append(
            {
                "username": "service-account-" + ADMIN,
                "serviceAccountClientId": ADMIN,
                "enabled": True,
                "clientRoles": {"realm-management": ["manage-users"]},
            }
        )
        self.realm.write_text(json.dumps(realm))
        super().start_identity()

    @contextmanager
    def _operator(self):
        client = httpx.Client(
            base_url=f"https://{LOOPBACK}:{self.login_port}",
            verify=self.trust,
            headers={"Host": f"{LOGIN}:{self.login_port}"},
            trust_env=False,
            timeout=10,
        )
        try:
            token = client.post(
                ISSUER + "/protocol/openid-connect/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": ADMIN,
                    "client_secret": self.admin_secret,
                },
            )
            if token.status_code != 200:
                raise RuntimeError("The fixture operator could not sign in.")
            client.headers["authorization"] = "Bearer " + token.json()["access_token"]
            yield client
        finally:
            client.close()

    def accounts(self) -> dict[str, bool]:
        with self._operator() as client:
            response = client.get(USERS)
            if response.status_code != 200:
                raise RuntimeError("The fixture operator could not list accounts.")
            items = response.json()
        ids = {x["username"]: x["id"] for x in items}
        if (
            set(ids) != set(self.users)
            or len(items) != len(ids)
            or len(set(ids.values())) != len(ids)
            or not all(re.fullmatch(r"[a-f0-9-]{36}", key) for key in ids.values())
            or (self.subjects and self.subjects != ids)
            or any(type(x["enabled"]) is not bool for x in items)
        ):
            raise RuntimeError("The recovered account identities changed.")
        self.subjects = ids
        return {x["username"]: x["enabled"] for x in items}

    def disable(self, name):
        if name not in ("trial-00", "trial-01"):
            raise ValueError("Only disposable revocation fixtures may be disabled.")
        with self._operator() as client:
            response = client.put(
                USERS + "/" + self.subjects[name], json={"enabled": False}
            )
            if response.status_code != 204:
                raise RuntimeError(
                    f"The fixture change was refused ({response.status_code})."
                )

    def sessions(self) -> dict[str, set[str]]:
        result = {}
        with self._operator() as client:
            for name, subject in self.subjects.items():
                response = client.get(f"{USERS}/{subject}/sessions")
                if response.status_code != 200:
                    raise RuntimeError("Could not verify the ordinary login sessions.")
                result[name] = {item["id"] for item in response.json()}
        return result

    def _end_sessions(self):
        with self._operator() as client:
            for subject in self.subjects.values():
                if client.post(f"{USERS}/{subject}/logout").status_code != 204:
                    raise RuntimeError("The fixture operator could not revoke access.")
        if any(self.sessions().values()):
            raise RuntimeError("A recovered login session remained active.")

    def _signing_keys(self):
        with self._operator() as client:
            keys = client.get(ISSUER + "/protocol/openid-connect/certs")
            if keys.status_code != 200:
                raise RuntimeError("No public signing keys.")
            result = {
                json.dumps(key, sort_keys=True)
                for key in keys.json()["keys"]
                if key["use"] == "sig" and key["alg"] == "RS256"
            }
        if not result:
            raise RuntimeError("Unexpected signing key set.")
        return result

    def checkpoint(self):
        if not all(self.accounts().values()):
            raise RuntimeError("Unexpected initial account state.")
        self.disable("trial-00")
        self.before = self.accounts()
        self.keys = self._signing_keys()
        self.active = self.sessions()
        if self.before["trial-00"] or not self.active["author"]:
            raise RuntimeError("Expected a revocation and active user sessions.")

        # Use the beginning of the consistent dump as the recovery point.
        self.checkpoint_time = time.monotonic()
        dump = subprocess.run(
            [
                "docker",
                "exec",
                self.database,
                "pg_dump",
                "--format=custom",
                "--no-owner",
                "--no-privileges",
                "-U",
                "studio_identity",
                "-d",
                "identity",
            ],
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout
        if not dump.startswith(b"PGDMP"):
            raise RuntimeError("Expected a PostgreSQL archive.")
        self.cipher = Fernet(Fernet.generate_key())
        encrypted = self.cipher.encrypt(dump)
        self.backup = self.root / "standby" / "identity.enc"
        self.backup.parent.mkdir(mode=0o700)
        with self.backup.open("xb") as file:
            file.write(encrypted)
            file.flush()
            os.fsync(file.fileno())
        self.receipt = hashlib.sha256(encrypted).digest()
        if self.open_copy() != dump:
            raise RuntimeError("The checkpoint differs from the original archive.")
        self.disable("trial-01")
        self.authorised = self.accounts()
        if pending(self.before, self.authorised) != ["trial-01"]:
            raise RuntimeError("Expected one revocation after the checkpoint.")

    def open_copy(self):
        return open_backup(self.backup.read_bytes(), self.receipt, self.cipher)

    def replace_identity(self):
        self.events = web_log(self)
        self.incident = time.monotonic()
        age = self.incident - self.checkpoint_time
        if not 0 <= age <= 900:
            raise RuntimeError("The recovery point is too old.")
        self.stop("web")
        self.stop("idp")
        self.stop("database")
        self._new_store()
        # Restore just the protected snapshot into the empty database. Never
        # supply the fixture import to the second Keycloak installation.
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                self.database,
                "pg_restore",
                "--single-transaction",
                "--exit-on-error",
                "--no-owner",
                "--no-privileges",
                "-U",
                "studio_identity",
                "-d",
                "identity",
            ],
            input=self.open_copy(),
            capture_output=True,
            check=True,
            timeout=60,
        )
        after_tls = self._start_server(provision=False)
        recovered = self.accounts()
        if (
            recovered != self.before
            or self.sessions() != self.active
            or self._signing_keys() != self.keys
            or self.web
        ):
            raise RuntimeError(
                "The restored identity state does not match the checkpoint."
            )
        changes = pending(recovered, self.authorised)
        if changes != ["trial-01"]:
            raise RuntimeError("A missing revocation escaped the access comparison.")
        for name in changes:
            self.disable(name)
        self._end_sessions()
        if self.accounts() != self.authorised:
            raise RuntimeError("Account state still differs from the approved list.")

        cutoff = int(time.time())
        with self.env.open("a") as file:
            file.write(f"STUDIO_REJECT_TOKENS_THROUGH={cutoff}\n")
        self.start_web(self.target)
        while time.time() < cutoff + 1:
            time.sleep(0.1)
        self.result = {
            "checkpointAgeSeconds": round(age, 2),
            "readySeconds": round(time.monotonic() - self.incident, 2),
            "accountsMatched": len(recovered),
            "tlsConnections": [self.before_tls, after_tls],
            "sameSigningKeys": True,
            "restoredDisabled": sum(not enabled for enabled in recovered.values()),
            "missingRevocationsReconciled": len(changes),
            "quarantinedDuringReconciliation": True,
            "recoveredSessionsClosed": sum(map(len, self.active.values())),
            "remainingSessionsBeforeReopening": 0,
            "checkpointBytes": self.backup.stat().st_size,
            "throughEpochSeconds": cutoff,
        }


def pending(recovered: dict, expected: dict) -> list:
    """Only automatic action in this fixture is removal of obsolete access."""
    if recovered.keys() != expected.keys() or any(
        type(value) is not bool for value in [*recovered.values(), *expected.values()]
    ):
        raise ValueError("Unexpected set of accounts.")
    if any(expected[name] and not enabled for name, enabled in recovered.items()):
        raise ValueError("Never re-enable an account during a restore.")
    return sorted(
        name for name, enabled in recovered.items() if enabled and not expected[name]
    )


def open_backup(payload: bytes, receipt: bytes, cipher: Fernet) -> bytes:
    if hashlib.sha256(payload).digest() != receipt:
        raise ValueError("The stored file differs from its receipt.")
    try:
        archive = cipher.decrypt(payload)
    except InvalidToken:
        raise ValueError("The protected backup could not be opened.") from None
    if not archive.startswith(b"PGDMP"):
        raise ValueError("Expected a PostgreSQL archive.")
    return archive


def measure(image: str):
    target = image_id(image)
    result = {
        "started": datetime.now(UTC).isoformat(),
        "scope": "Disposable PostgreSQL, Keycloak and Studio on one host. Synthetic accounts. Backup key and access register in the test process.",
        "image": target,
        "identityImage": KEYCLOAK,
        "databaseImage": POSTGRES,
    }
    with IdentityLab() as lab:
        lab.target = target
        lab.start_web(target)
        observed = []
        print("Checking original roles and browser delivery", flush=True)
        first = browser(lab, witness=observed)
        archive = first.pop("archive")
        print("Saving the database and changing access", flush=True)
        lab.checkpoint()
        print("Replacing the database and identity service", flush=True)
        second = browser(
            lab, rotate=True, recovery=True, replay=archive, witness=observed
        )
        if (
            second["disabledAccountsRefused"] != 2
            or second["rotation"]
            != {
                "replacement": 200,
                "sameWorkspace": True,
                "oldCredentialAfterRefresh": 401,
            }
            or first["deliverySha256"] != second["recovered"]["originalDelivery"]
            or first["productSha256"] != second["productSha256"]
            or first["requestSha256"] != second["requestSha256"]
        ):
            raise RuntimeError(
                "The recovered credential, workspace or delivery differed."
            )
        lab.result["verifiedSeconds"] = round(time.monotonic() - lab.incident, 2)
        print("Verifying all roles again after restore", flush=True)
        fresh = browser(lab, witness=observed)
        fresh.pop("archive")
        if any(
            fresh[key] != first[key]
            for key in ("permissions", "roles", "requestSha256", "productSha256")
        ):
            raise RuntimeError("Fresh permissions or product changed after recovery.")
        result.update(
            recovery=lab.result,
            audit=check_audit(lab, lab.events + "\n" + web_log(lab), observed),
            initial=first,
            restored=second,
            fresh=fresh,
        )
    result["finished"] = datetime.now(UTC).isoformat()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new report file.")
    result = measure(args.image)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
