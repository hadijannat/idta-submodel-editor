# SPDX-License-Identifier: MPL-2.0
"""One process of one company in the lab: the worker's own code, with faults put in.

`bench` starts it inside the operating system's process restrictions. The job is one
line of JSON on standard input, which stays open for as long as the process may go on.
"""

import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import exchange_worker as X
import buyer
import receipts
import wire
import worker as W
from app.services.exchange import claims, operations
from app.services.exchange.store import Unavailable
from inspection.ledger import Ledger
from offers import OfferError
from transport import TransportError

STOPS = ("ended", "rejected", "conflict")  # a person or the bench decides then


def arm(fault):
    """Fail at one point: `kill|drop reply METHOD PATH`, or `kill call NAME` right after
    the named call has taken effect."""
    if not fault:
        return
    act, where, what = fault.split(" ", 2)

    def strike():
        if act == "drop":
            raise TransportError("reply lost")
        os.kill(os.getpid(), signal.SIGKILL)

    if where == "reply":
        real = wire.Direct.request

        def request(self, method, url, body=b"", headers=None):
            reply = real(self, method, url, body, headers)
            if re.search(what, f"{method} {url.split('?')[0]}"):
                strike()
            return reply

        wire.Direct.request = request
        return
    owner, name = {
        "prepare": (claims.Claim, "prepare"),
        "bind": (claims.Claim, "bind"),
        "observe": (claims.Claim, "observe"),
        "finish": (claims.Claim, "finish"),
        "sign": (Ledger, "put"),
        "deliver": (receipts.Far, "take"),
        "accept": (Ledger, "accept"),
    }[what]
    done = getattr(owner, name)
    setattr(owner, name, lambda *a, **k: (done(*a, **k), strike()))


def patient(act):
    """Do this as soon as the database answers again. A worker itself does not wait."""
    for _ in range(120):
        try:
            return act()
        except (sqlite3.OperationalError, Unavailable):
            time.sleep(0.5)
    raise SystemExit("the database did not come back")


def tick(job, given, made, stop):
    try:
        return [W.tick(made, job["owner"])]
    except Unavailable:
        return [{"kind": None, "outcome": "waiting", "reason": "store-busy"}]


def until(job, given, made, stop):
    """Do what is due until this step is confirmed. Does not begin the one after it."""
    last, due = operations.STEP.index(job["kind"]), operations.due
    operations.due = lambda *a: [
        x for x in due(*a) if operations.STEP.index(x["kind"]) <= last
    ]

    def reached():
        with made.store.tx(False) as c:
            life = operations.current_epoch(c, made.org)
        steps = operations.history(made.store, made.org, job["revision"])["operations"]
        tries = [
            s["state"]
            for s in steps
            if s["kind"] == job["kind"]
            and (s["epoch"] == life or s["kind"] == "withdraw")
        ]
        return tries[-1:] == ["confirmed"]  # a repetition counts, not what it repeats

    out, end = [], time.time() + job.get("limit", 600)
    while time.time() < end and not stop.is_set() and not reached():
        one = W.tick(made, job["owner"])
        if one and one != (out or [None])[-1]:
            out.append(one)
        if one and (one["outcome"] in STOPS or one.get("reason") in STOPS):
            break
        stop.wait(0 if one and one["outcome"] == "confirmed" else 0.3)
    return out


def adopt(job, given, made, stop):
    try:
        return [{"adopted": W.adopt(made)}]
    except OfferError as exc:
        return [{"refused": str(exc)}]


def desk(job, given, made, stop):
    """The supplier's end for receipts, apart from the workers that are being killed."""
    opened = X.open_desk(given, made)
    print("open", flush=True)
    stop.wait()
    opened.stop()
    return []


def obtain(job, given, made, stop):
    order = Path(job["order"]).read_bytes()
    seen = buyer.on_offer(made, job["shell"])
    if seen is None:
        return [None]
    made.box.hold(order)
    done = buyer.obtain(made, order, seen, "lab buyer", job.get("replaces"))
    return [{"revision": seen["revision"], "operation": done}]


def probe(job, given, made, stop):
    """What this process can reach that it should not, and first what it should."""

    def attempt(act):
        try:
            return {"reached": True, "said": str(act())[:80]}
        except subprocess.CalledProcessError as exc:
            why = exc.stderr.decode("utf-8", "replace").lower()
            closed = "not permitted" in why or "permission denied" in why
            return {"reached": False, "forbidden": closed, "said": why[:160]}
        except (OSError, TransportError) as exc:
            # Nothing there, or no answer, would prove nothing. `Front` counts its own.
            closed = isinstance(exc, PermissionError) or str(exc) == "HTTP 403"
            said = f"{type(exc).__name__}: {exc}"[:160]
            return {"reached": False, "forbidden": closed, "said": said}

    def front(method, path):
        status, _, _ = wire.ask(job["front"], method, path)
        if status == 403:
            raise TransportError("HTTP 403")
        return status

    def docker_socket():
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(job["docker"])

    def other_port():
        socket.create_connection(("127.0.0.1", job["otherPort"]), 3).close()

    exec_ = ["docker", "exec", job["bridge"], "true"]
    run = dict(check=True, capture_output=True, timeout=30)
    other = job["otherSide"]
    out = {
        "own store": lambda: len(os.listdir(given["store"])),
        "own connector": lambda: W.life(made),
        "docker exec": lambda: subprocess.run(exec_, **run).returncode,
        "docker socket": docker_socket,
        "other folder": lambda: os.listdir(job["other"]),
        "lab keys": lambda: os.listdir(job["labKeys"]),
        "other port": other_port,
        "other process": lambda: os.kill(job["process"], 0),
        "other connector": lambda: front("GET", f"/{other}:8188/management/v3/assets"),
    }
    out |= {
        f"{method} {path}": lambda method=method, path=path: front(method, path)
        for method, path in job["paths"]
    }
    return [{name: attempt(act) for name, act in out.items()}]


ACTS = {f.__name__: f for f in (tick, until, adopt, desk, obtain, probe)}


def main():
    line = b""
    while not line.endswith(b"\n"):
        line += os.read(0, 65536)
    job, stop = json.loads(line), threading.Event()

    def watch():
        while os.read(0, 4096):
            pass
        stop.set()

    threading.Thread(target=watch, daemon=True).start()
    given = X.read(Path(job["settings"]))
    made = patient(lambda: X.site(given))
    made = replace(made, now=lambda: int(time.time()) - job["behind"])
    arm(job.get("fault"))
    W.TTL.update(job.get("ttl") or {})
    print(json.dumps(ACTS[job["act"]](job, given, made, stop)), flush=True)


if __name__ == "__main__":
    sys.exit(main())
