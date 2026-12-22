#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""The exchange worker of one company: supplier or buyer.

    python exchange_worker.py SETTINGS.json check
    python exchange_worker.py SETTINGS.json run

One settings file, readable by its owner alone, says everything this process may use.
It holds no secret itself, only where the files with secrets are. `docs/reference/
exchange-worker.md` explains every entry.
"""

import argparse
import json
import os
import re
import secrets
import signal
import socket
import stat
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import worker as W
import buyer
import inspector
import receipts
import supplier
import wire
from app.services.exchange import backup, operations
from app.services.exchange.material import Blobs
from app.services.exchange.store import Conflict, Unavailable, canonical, sha
from delivery import AUD
from inspection.ledger import Ledger

SIDES = {"supplier": supplier.SIDE, "buyer": buyer.SIDE}
# What the code calls these places, and which side may have them in its settings.
PLACES = {
    "registry": ("http://dtr:8080", SIDES),
    "repository": ("http://basyx:8081", ("supplier",)),
    "download": (AUD, ("buyer",)),
}
COMMON = {"side", "organization", "store", "database", "keys", "ca", "addresses"}
OWN = {
    "supplier": {"files", "receipts"},
    "buyer": {"partner", "partnerCa", "inspector", "outbox"},
}
DESK = {"listen", "certificate", "key", "ledger", "buyerKey", "forbidden"}
IDLE, BUSY = 5, 0.2  # seconds between two looks


class Unusable(Exception):
    """The settings cannot be used. The text says which entry."""


def _exactly(found, wanted, where):
    if not isinstance(found, dict) or set(found) != set(wanted):
        got = set(found) if isinstance(found, dict) else set()
        raise Unusable(
            f"{where}: missing {sorted(set(wanted) - got)}, unknown {sorted(got - set(wanted))}"
        )


def read(path: Path) -> dict:
    """The settings, complete and with nothing in them that is not understood."""
    try:
        given = json.loads(wire.private(path).read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise Unusable(f"settings: {exc}") from None
    side = given.get("side") if isinstance(given, dict) else None
    if side not in SIDES:
        raise Unusable("side: supplier or buyer")
    _exactly(given, COMMON | OWN[side], "settings")
    places = {"connector"} | {k for k, (_, who) in PLACES.items() if side in who}
    _exactly(given["addresses"], places, "addresses")
    if side == "supplier":
        _exactly(given["receipts"], DESK, "receipts")
    return given


def _path(given, name, *, folder=False):
    try:
        path = Path(given[name])
        if not path.is_absolute():
            raise ValueError("a full path is needed")
        return wire.private(path, folder=folder)
    except (OSError, TypeError, ValueError) as exc:
        raise Unusable(f"{name}: {exc}") from None


def _pem(given, name) -> bytes:
    """A public key or certificate. Anybody may read it, nobody else may change it."""
    try:
        path, own = Path(given[name]), (0, os.geteuid())
        for p in (path, path.parent, path.resolve().parent):
            st = p.stat()
            # In a folder such as /tmp, others can add files but not replace this one.
            sticky = p != path and st.st_mode & stat.S_ISVTX
            if (st.st_mode & 0o022 and not sticky) or st.st_uid not in own:
                raise ValueError("others can change this file")
        return path.read_bytes()
    except (OSError, TypeError, ValueError) as exc:
        raise Unusable(f"{name}: {exc}") from None


def _authority(given, name):
    """The file for `ssl`, or None for what this computer trusts."""
    if given[name] is not None:
        _pem(given, name)
    return given[name]


def site(given, *, listening=False) -> W.Site:
    """Everything one worker uses. Only a running supplier opens its receipt desk."""
    side, more = given["side"], {}
    routes = {f"http://{side}:8188/management": given["addresses"]["connector"]}
    for name, (address, who) in PLACES.items():
        if side in who:
            routes[address] = given["addresses"][name]
    keys, ca = _path(given, "keys", folder=True), _authority(given, "ca")
    # The download is the partner's, so the partner's authority vouches for it. That one
    # must not be able to pose as one of our own services.
    theirs = _authority(given, "partnerCa") if side == "buyer" else None
    try:
        reach = wire.Direct(side, keys, routes, ca, {AUD: theirs})
    except (AttributeError, TypeError, ValueError) as exc:
        raise Unusable(f"addresses: {exc}") from None
    store = _path(given, "store", folder=True)
    database = given["database"] and _path(given, "database")
    if side == "supplier":
        root, desk = _path(given, "files", folder=True), given["receipts"]
        pem = _pem(desk, "buyerKey")
        more["desk"] = receipts.Desk(
            Ledger(Path(desk["ledger"])), pem, sha(pem), frozenset(desk["forbidden"])
        )
    else:
        root = keys.parent
        if keys.name != "keys":
            raise Unusable("keys: the buyer's folder has to be called keys")
        try:
            more["partner"] = receipts.Far(wire.base(given["partner"]), theirs)
            more["box"] = inspector.Remote(given["inspector"])
        except (AttributeError, TypeError, ValueError) as exc:
            raise Unusable(f"partner or inspector: {exc}") from None
        more["outbox"] = Ledger(Path(given["outbox"]))
    return W.Site(
        side=SIDES[side],
        store=backup.stores(store, database)[0],
        blobs=Blobs(store),
        org=given["organization"],
        services=reach,
        connector=reach,
        root=root,
        **more,
    )


def open_desk(given, made):
    """The supplier's listener for receipts."""
    desk = given["receipts"]
    host, _, port = desk["listen"].rpartition(":")
    if not host or not re.fullmatch(r"[0-9]{1,5}", port):
        raise Unusable("listen: address:port")
    key = _path(desk, "key")
    try:
        where = host.strip("[]"), int(port)
        return receipts.listen(made.desk, where, desk["certificate"], key)
    except (OSError, ValueError) as exc:
        raise Unusable(f"receipts: {exc}") from None


def say(**what):
    """One line of JSON for each event. Never a token, a key or a file."""
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(json.dumps({"at": at, **what}, sort_keys=True), flush=True)


def first(made):
    """A new store takes the connector it finds. Later only a person decides that."""
    with made.store.tx(False) as c:
        known = operations.current_epoch(c, made.org)
    if known is None:
        W.adopt(made)
        say(event="adopted", reason="first start")


def run(given, stop):
    """Do what is due until told to stop. A step that has begun is finished first."""
    made = site(given)
    desk = open_desk(given, made) if given["side"] == "supplier" else None
    owner = f"{socket.gethostname()[:40]}-{secrets.token_hex(6)}"
    say(event="started", side=given["side"], owner=owner)
    before, told, at = None, 0, 0.0
    try:
        while not stop.is_set():
            try:
                first(made)
                out = W.tick(made, owner)
            except Unavailable:
                out = {"kind": None, "outcome": "waiting", "reason": "store-busy"}
            except tuple(W.FAILURES) as exc:
                out = {"kind": None, "outcome": "waiting", "reason": W._reason(exc)}
            except Exception as exc:  # a defect in one step must not stop the others
                out = {"kind": None, "outcome": "defect", "error": type(exc).__name__}
            if out and out != before:  # a wait that lasts is told once
                say(event="step", **out)
            before = out
            if desk and desk.refused > told and time.monotonic() - at >= 60:
                told, at = desk.refused, time.monotonic()
                say(event="receipts-turned-away", total=told)
            moved = out and out["outcome"] in ("confirmed", "conflict", "rejected")
            stop.wait(BUSY if moved else IDLE)
    finally:
        if desk:
            desk.stop()
    say(event="stopped", side=given["side"], owner=owner)


def closed(made):
    """The download is there, and gives nothing to somebody without a token."""
    status, _, _ = made.services.request("GET", AUD)
    if status not in (400, 401, 403):
        raise ValueError(f"HTTP {status}")


def check(given):
    """Ask everything this worker needs one harmless question."""
    made, bad = site(given), []
    name = given["side"]

    def wrong(what, act):
        try:
            act()
        except Exception as exc:
            bad.append(f"{what}: {exc}")

    wrong("connector", lambda: W.life(made))
    query = "http://dtr:8080/api/v3/shell-descriptors?limit=1"
    bpn = W.registry.OWNER if name == "supplier" else W.registry.BUYER
    head = {"Accept": "application/json", "Edc-Bpn": bpn}

    def answers(url, headers):
        status, _, _ = made.services.request("GET", url, b"", headers)
        if status != 200:
            raise ValueError(f"HTTP {status}")

    wrong("registry", lambda: answers(query, head))
    if name == "supplier":
        url = "http://basyx:8081/shells?limit=1"
        wrong("repository", lambda: answers(url, {"Accept": "application/json"}))
    else:
        wrong("partner", lambda: made.partner.look("0" * 64))
        wrong("download", lambda: closed(made))
        key = made.root / "keys" / "buyer" / "private.json"
        wrong("proof key", lambda: json.loads(wire.private(key).read_text()))
    with made.store.tx(False) as c:
        known = operations.current_epoch(c, made.org)
    say(event="checked", problems=bad, adopted=known is not None)
    return bool(bad)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("settings", type=Path)
    act = p.add_subparsers(dest="act", required=True)
    act.add_parser("run", help="do what is due, until stopped")
    act.add_parser("check", help="try every address and key once")
    act.add_parser("adopt", help="go on with a connector that lost its records")
    look = act.add_parser("look", help="buyer: what is offered for a product")
    look.add_argument("shell")
    take = act.add_parser("obtain", help="buyer: order what `look` showed")
    take.add_argument("shell")
    take.add_argument("--revision", required=True, help="as `look` showed it")
    take.add_argument("--order", type=Path, required=True)
    take.add_argument("--by", required=True, help="who decided this")
    take.add_argument("--replaces", help="the revision held until now")
    for name, text in (
        ("again", "buyer: repeat a step that was refused"),
        ("give-up", "buyer: end all access to a revision"),
        ("history", "what is recorded about a revision"),
    ):
        one = act.add_parser(name, help=text)
        one.add_argument("revision")
        if name == "again":
            one.add_argument("kind", choices=("negotiate", "transfer"))
        if name != "history":
            one.add_argument("--by", required=True)
    a = p.parse_args(argv)
    try:
        given = read(a.settings)
        if a.act in ("look", "obtain", "again", "give-up") and given["side"] != "buyer":
            raise Unusable("the supplier decides in Supplier Studio")
        return _do(a, given)
    except (Unusable, Conflict, Unavailable, *W.FAILURES) as exc:
        say(event="refused", error=str(exc))
        return 2


def _do(a, given):
    if a.act == "run":
        stop = threading.Event()
        for name in (signal.SIGTERM, signal.SIGINT):
            signal.signal(name, lambda *_: stop.set())
        return run(given, stop)
    if a.act == "check":
        return check(given)
    made = site(given)
    now = made.now()
    if a.act == "adopt":
        return say(event="adopted", closed=W.adopt(made))
    if a.act == "look":
        return say(event="offered", offer=buyer.on_offer(made, a.shell))
    if a.act == "obtain":
        seen = buyer.on_offer(made, a.shell)
        if seen is None or seen["revision"] != a.revision:
            raise Unusable("this revision is not offered")
        order = a.order.read_bytes()
        made.box.hold(order)
        done = buyer.obtain(made, order, seen, a.by, a.replaces)
        return say(event="ordered", revision=a.revision, operation=done)
    if a.act == "history":
        found = operations.history(made.store, made.org, a.revision)
        return print(canonical(found))
    if a.act == "again":
        steps = operations.history(made.store, made.org, a.revision)["operations"]
        asked = [s["id"] for s in steps if s["kind"] == a.kind]
        if not asked:
            raise Unusable(f"nothing was asked yet: {a.kind}")
        why = {"by": a.by}
        done = operations.retry(made.store, made.org, asked[-1], why, now)
    else:
        with made.store.tx() as c:
            life = operations.current_epoch(c, made.org)
            args = a.revision, "withdraw", {"by": a.by}, life, now
            done = operations.enqueue(c, made.org, *args)
    return say(event="decided", act=a.act, revision=a.revision, operation=done)


if __name__ == "__main__":
    sys.exit(main())
