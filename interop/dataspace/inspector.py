#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""The buyer's inspection as a service of its own, on a local socket.

It alone may start containers and use the volume with the buyer's signing key. The
buyer's worker asks it through a socket. By default only this user can reach that. Give
the inspector a user of its own, and name a group that may use the socket:

    ... --socket /run/inspector/s --group studio-buyer    # the folder has mode 0710

    python inspector.py --kit KIT --home FOLDER --order ORDER.json   # creates the key
    python inspector.py --kit KIT --home FOLDER                      # goes on with it
"""

import argparse
import base64
import grp
import json
import os
import re
import signal
import sys
import threading
from pathlib import Path

import wire
from inspection.box import Buyer
from inspection.claims import Refused, Unfit, canonical, parse
from runtime import LabError
from transport import TransportError

LIMIT = 48 * 1024 * 1024  # a package of 32 MiB in Base64, and its binding
SOCKET, STATE = "inspector.sock", "buyer.json"
WAIT = 1300  # two runs of a container, one after the other


def _64(text) -> bytes:
    return base64.b64decode(text, validate=True)


def serve(box: Buyer, where, group=None) -> wire.Listener:
    one = threading.Lock()  # a run needs half a gigabyte of memory

    def answer(method, path, headers, body):
        if (method, path) == ("GET", "/key"):
            return 200, "application/json", canonical({"pem": box.public_pem.decode()})
        if method != "POST":
            return (404,)
        given = parse(body)
        with one:
            try:
                if path == "/hold":
                    done = {"orderSha256": box.hold(_64(given["order"]))}
                elif path == "/candidate":
                    done = box.candidate(_64(given["product"]), given["order"])
                elif path == "/inspect":
                    done = box.inspect(_64(given["product"]), given["binding"])
                else:
                    return (404,)
            except Refused as exc:
                said = {"refused": str(exc), "unfit": isinstance(exc, Unfit)}
                return 422, "application/json", canonical(said)
            except LabError:
                return (503,)
        return 200, "application/json", json.dumps(done).encode()

    more = dict(limit=LIMIT, wait=WAIT, most=4, group=group)
    return wire.Listener(where, answer, **more).start()


class Remote:
    """The same calls as `Buyer`, for a worker that may start no container."""

    def __init__(self, where: str):
        self._where = wire.base(where)
        self.public_pem = self._ask("GET", "/key")["pem"].encode("ascii")

    @property
    def trusted(self) -> str:
        from inspection.claims import sha

        return sha(self.public_pem)

    def _ask(self, method, path, data=None):
        body = canonical(data) if data is not None else b""
        more = dict(limit=LIMIT, whole=WAIT)
        status, _, raw = wire.ask(self._where, method, path, body, **more)
        if status == 422:
            said = json.loads(raw)
            raise (Unfit if said["unfit"] else Refused)(said["refused"])
        if status != 200:
            raise TransportError(f"inspection {path} -> HTTP {status}")
        return json.loads(raw)

    @staticmethod
    def _text(raw: bytes) -> str:
        return base64.b64encode(raw).decode("ascii")

    def hold(self, order: bytes) -> str:
        return self._ask("POST", "/hold", {"order": self._text(order)})["orderSha256"]

    def candidate(self, product: bytes, order: str) -> dict:
        asked = {"product": self._text(product), "order": order}
        return self._ask("POST", "/candidate", asked)

    def inspect(self, product: bytes, binding: dict) -> dict:
        asked = {"product": self._text(product), "binding": binding}
        return self._ask("POST", "/inspect", asked)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--kit", type=Path, required=True, help="the offline inspection kit")
    p.add_argument("--home", type=Path, required=True, help="private folder")
    p.add_argument("--order", type=Path, help="the first order: creates a new key")
    p.add_argument("--socket", type=Path, help="default: in the private folder")
    p.add_argument("--group", help="may use the socket, in a folder with mode 0710")
    a = p.parse_args()
    group = grp.getgrnam(a.group).gr_gid if a.group else None
    home = wire.private(a.home, folder=True)
    state = home / STATE
    if a.order:
        if state.exists():
            p.error("this folder has a key already")
        box = Buyer(a.kit, a.order.read_bytes()).__enter__()
        kept = {"volume": box.volume, "pem": box.public_pem.decode()}
        fd = os.open(state, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(kept, f)
    else:
        box, kept = Buyer(a.kit, b""), json.loads(wire.private(state).read_text())
        if not re.fullmatch(r"studio-receipt-[0-9a-f]{16}", kept["volume"]):
            p.error("buyer.json names no volume of the inspector")
        box.volume, box.public_pem = kept["volume"], kept["pem"].encode()
    done = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: done.set())
    where = a.socket or home / SOCKET
    listener = serve(box, where, group)
    print(json.dumps({"inspector": f"unix://{where}"}), flush=True)
    done.wait()
    listener.stop()


if __name__ == "__main__":
    sys.exit(main())
