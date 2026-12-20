# SPDX-License-Identifier: MPL-2.0
import base64
import json
import math
import pathlib
import re
import subprocess

ROLES = frozenset({"supplier", "buyer", "denied"})
_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}$")
_PATH = re.compile(r"^/v3/[A-Za-z0-9/_.-]*$")
_KEY = re.compile(r"^[\x21-\x7e]{8,512}$")


class TransportError(RuntimeError):
    pass


def _pairs(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("duplicate key")
        d[k] = v
    return d


def _const(_):
    raise ValueError("non-finite constant")


def _float(s):
    f = float(s)
    if not math.isfinite(f):
        raise ValueError("numeric overflow")
    return f


def strict_loads(raw):
    return json.loads(
        raw, object_pairs_hook=_pairs, parse_constant=_const, parse_float=_float
    )


class Transport:
    def __init__(self, container: str, keys: pathlib.Path):
        if not _NAME.match(container):
            raise TransportError("invalid container name")
        self._container = container
        self._keys = pathlib.Path(keys).resolve(strict=True)

    def request(self, method, url, body: bytes = b"", headers: dict | None = None):
        payload = json.dumps(
            {
                "method": method,
                "url": url,
                "headers": headers or {},
                "body": base64.b64encode(body).decode("ascii") if body else "",
            },
            allow_nan=False,
        ).encode()
        try:
            p = subprocess.run(
                [
                    "docker",
                    "exec",
                    "-i",
                    self._container,
                    "python",
                    "-I",
                    "/opt/bridge.py",
                ],
                input=payload,
                capture_output=True,
                timeout=30,
                check=False,
            )
            out = strict_loads(p.stdout)
            if not isinstance(out, dict) or not isinstance(out["headers"], dict):
                raise TypeError
            status = out["status"]
            if type(status) is not int or not 100 <= status <= 599:
                raise TypeError
            hdrs = {str(k): str(v) for k, v in out["headers"].items()}
            data = base64.b64decode(out["body"], validate=True)
        except (
            subprocess.SubprocessError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
        ):
            raise TransportError("bridge failure") from None
        if p.returncode != 0:
            raise TransportError("bridge rejected request")
        return status, hdrs, data

    def _key(self, role: str) -> str:
        try:
            f = (self._keys / role / "runtime.properties").resolve(strict=True)
            if f != self._keys / role / "runtime.properties":
                raise TransportError("key path escape")
            text = f.read_text("utf-8")
        except (OSError, ValueError):
            raise TransportError(f"key unreadable for role {role}") from None
        for line in text.splitlines():
            k, sep, v = line.partition("=")
            if sep and k.strip() in (
                "edc.api.auth.key",
                "web.http.management.auth.key",
            ):
                v = v.strip()
                if _KEY.match(v):
                    return v
        raise TransportError(f"no valid key for role {role}")

    def management(
        self,
        role,
        method,
        path,
        data: dict | list | None = None,
        expected=(200, 201, 204),
    ):
        if role not in ROLES:
            raise TransportError("role not allowed")
        if not _PATH.match(path) or ".." in path.split("/"):
            raise TransportError("path not allowed")
        if data is not None and not isinstance(data, (dict, list)):
            raise TransportError("invalid body type")
        hdrs = {
            "X-Api-Key": self._key(role),
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        try:
            body = (
                json.dumps(data, allow_nan=False).encode() if data is not None else b""
            )
        except (ValueError, TypeError, RecursionError):
            raise TransportError("invalid body") from None
        status, _, raw = self.request(
            method, f"http://{role}:8188/management{path}", body, hdrs
        )
        del hdrs
        if status not in expected:
            raise TransportError(f"{method} {role}{path} -> HTTP {status}")
        if not raw.strip():
            return None
        try:
            return strict_loads(raw)
        except (ValueError, RecursionError):
            raise TransportError(f"{method} {role}{path}: invalid JSON") from None
