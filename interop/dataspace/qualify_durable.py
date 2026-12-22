# SPDX-License-Identifier: MPL-2.0
"""Drive whole exchanges with real workers, real services and real crashes.

Usage: python qualify_durable.py --kit KIT [--output FILE] [--only PLAN] [--database DIR]

Every worker is its own process. Each plan has its own isolated lab, and at most three
run at the same time:

- `crashes`: a worker is killed with SIGKILL, or loses a reply, at each point where a
  step could be repeated or lost. Then a request is prepared but never sent.
- `lifetimes`: one lease expires in real time, workers race for each step, the supplier
  ends a transfer, and both connectors lose their state in two restarts.
- `silences`: the supplier stops answering during a negotiation and during a transfer.
- `rotation`: while a contract is open, the registry gets a new database password and
  both connectors get new signing, transfer and management keys. The old management
  keys, the buyer's old signing key and the supplier's old transfer key are refused.
  Then the approved revision is exchanged again.
- `revisions`: a second revision replaces the first and is itself replaced, with
  workers killed during it. Then every service and connector restarts.
- `database`: records in PostgreSQL, whose processes are killed and whose password is
  changed while workers run. Then all of it is lost and an older backup restored. It
  runs only with `--database`, the folder that `interop/postgres/up.py` fills.

Apart from that one lease, waiting is simulated: workers get a clock that starts in the
past and is moved forward.
"""

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import jwt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))


import delivery  # noqa: E402
import keys  # noqa: E402
import offers  # noqa: E402
import preflight  # noqa: E402
import registry  # noqa: E402
import repository  # noqa: E402
import runtime  # noqa: E402
import transfers  # noqa: E402
import worker as W  # noqa: E402
from app.services.exchange import backup, claims, operations, postgres  # noqa: E402
from app.services.exchange.material import Blobs  # noqa: E402
from app.services.exchange.store import (  # noqa: E402
    Conflict,
    Unavailable,
    canonical,
    sha,
)
from inspection import claims as evidence  # noqa: E402
from inspection.box import Buyer  # noqa: E402
from inspection.ledger import Ledger  # noqa: E402
from offers import OfferError  # noqa: E402
from storage import Storage  # noqa: E402
from transport import Transport, TransportError  # noqa: E402

FIX = HERE.parents[1] / "backend/tests/fixtures/p402"
ORG, RECIPIENT = "supplier", "buyer"
PAST = 6 * 3600  # how far back the workers' clock starts
LEASE = 601  # longer than any lease a worker takes
# Long enough for the buyer's connector to send its request again. The supplier then has
# several copies to answer. What comes of that differs from run to run: the request may
# succeed or end, and the supplier may start more than one item for it.
SILENCE = 75
SHORT = 70  # a lease that really runs out: just above the worker's margin

# Requests that create or end something remotely. Each must be sent once per exchange.
CHANGES = {
    "upload": r"POST .*/upload$",
    "register": r"POST .*/shell-descriptors$",
    "replace entry": r"PUT .*/shell-descriptors/[^/]+$",
    "remove": r"DELETE .*:8081/(shells|submodels)/[^/]+$",
    "publish": r"POST .*/v3/contractdefinitions$",
    "negotiate": r"POST .*/v3/contractnegotiations$",
    "transfer": r"POST .*/v3/transferprocesses$",
    "terminate": r"POST .*/v3/transferprocesses/[^/]+/terminate$",
    "unpublish": r"DELETE .*/v3/contractdefinitions/[^/]+$",
    "unregister": r"DELETE .*/shell-descriptors/[^/]+$",
}


def need(ok, message):
    if ok is not True:
        raise SystemExit(json.dumps({"ok": False, "fail": message}))


def lifetime(containers):
    """One lifetime of both participants' connectors: container ids and start times."""
    starts = [
        runtime.docker(["inspect", "-f", "{{.Id}} {{.State.StartedAt}}", c])
        for c in containers
    ]
    return sha(canonical(starts).encode())


# --- the worker process --------------------------------------------------------


def arm(fault, wires, log):
    """Record changes, and fail at one point: `kill|drop reply METHOD PATH` or
    `kill call NAME`, right after the named call has taken effect."""
    act, where, what = fault.split(" ", 2) if fault else (None, None, None)

    def strike():
        if act == "drop":
            raise TransportError("reply lost")
        os.kill(os.getpid(), signal.SIGKILL)

    for wire in wires:

        def request(method, url, body=b"", headers=None, real=wire.request):
            line = f"{method} {url.split('?')[0]}"
            for name, pattern in CHANGES.items():
                if re.fullmatch(pattern, line):
                    with open(log, "a") as f:
                        f.write(name.replace(" ", "-") + "\n")
            reply = real(method, url, body, headers)
            if where == "reply" and re.search(what, line):
                strike()
            return reply

        wire.request = request
    if where == "call":
        owner, name = {
            "prepare": (claims.Claim, "prepare"),
            "bind": (claims.Claim, "bind"),
            "finish": (claims.Claim, "finish"),
            "sign": (Ledger, "put"),
            "deliver": (W, "deliver"),
        }[what]
        real = getattr(owner, name)
        setattr(owner, name, lambda *a, **k: (real(*a, **k), strike()))


COLLISION = "the connectors collided"


def patient(act):
    """Do this as soon as the database answers again. A worker itself does not wait."""
    for _ in range(120):
        try:
            return act()
        except (sqlite3.OperationalError, Unavailable):
            time.sleep(0.5)
    need(False, "the database did not come back")


def contents(*folders):
    """Every file in these folders.

    SQLite removes its side files when the last worker closes the database, and what
    they held is then in a file that was read before. So all of it is read again.
    """
    for _ in range(20):
        try:
            files = [p for d in folders for p in d.rglob("*") if p.is_file()]
            return [p.read_bytes() for p in files]
        except FileNotFoundError:
            time.sleep(0.1)
    need(False, "the files never stood still")


def work(job):
    """Run one step, or as many as there are. Prints what each one came to."""
    root, buyer = Path(job["exchange"]), Buyer(Path(job["kit"]), b"")
    buyer.volume, buyer.trusted = job["buyer"]["volume"], job["buyer"]["trusted"]
    buyer.public_pem = job["buyer"]["pem"].encode()
    lab, services = Path(job["lab"]), Path(job["services"])
    database = job["database"] and Path(job["database"])
    site = W.Site(
        store=patient(lambda: backup.stores(root, database)[0]),
        blobs=Blobs(root),
        org=ORG,
        recipient=RECIPIENT,
        services=Transport(job["verifier"], services / "keys"),
        connectors=Transport(job["bridge"], lab / "keys"),
        root=lab,
        buyer=buyer,
        outbox=Ledger(Path(job["ledgers"]) / "outbox"),
        inbox=Ledger(Path(job["ledgers"]) / "inbox"),
        forbidden=frozenset(job["forbidden"]),
        epoch=lambda: lifetime(job["containers"]),
        now=lambda: int(time.time()) - job["behind"],
    )
    arm(job.get("fault"), (site.services, site.connectors), job["log"])
    W.TTL.update(job.get("ttl", {}))
    tokens, authorize = [], transfers.authorize

    def watched(*a, **k):
        summary, secret = authorize(*a, **k)
        tokens.append(secret.reveal().encode())
        return summary, secret

    transfers.authorize = watched
    if job.get("adopt"):
        try:
            out = [{"adopted": W.adopt(site)}]
        except OfferError as exc:
            out = [{"refused": str(exc)}]
    elif job.get("until"):
        # Do not begin the step after the last one: the caller has plans for it.
        last, due = operations.STEP.index(job["until"]), operations.due
        operations.due = lambda *a: [
            x for x in due(*a) if operations.STEP.index(x["kind"]) <= last
        ]
        out, end = [], time.time() + 150
        while time.time() < end and not finished(site.store, job["revision"], job):
            one = W.tick(site, job["owner"])
            out += [one] if one else []
            time.sleep(0 if one else 0.3)
    else:
        try:
            out = [W.tick(site, job["owner"])]
        except Unavailable:
            out = [{"kind": None, "outcome": "store-busy"}]
    data = contents(root, Path(job["ledgers"]))
    if database:

        def rows():
            with site.store.tx(False) as c:
                return [backup._rows(c, table) for table in backup.TABLES]

        data += patient(rows)
    leaked = any(t in d for t in tokens for d in data)
    print(json.dumps({"steps": out, "tokens": len(tokens), "leaked": leaked}))


def finished(store, revision, job):
    life = lifetime(job["containers"])
    return any(
        o["kind"] == job["until"]
        and o["state"] == "confirmed"
        and (o["epoch"] == life or o["kind"] == "withdraw")
        for o in operations.history(store, ORG, revision)["operations"]
    )


# --- the bench -----------------------------------------------------------------


class Counted(Transport):
    """Counts the requests that change something, and does not send them."""

    def __init__(self, inner):
        self._container, self._keys = inner._container, inner._keys
        self.changes = 0

    def request(self, method, url, body=b"", headers=None):
        if method != "GET":
            self.changes += 1
            raise TransportError("this only looks")
        return super().request(method, url, body, headers)


class Bench:
    """One lab with one product revision under exchange at a time."""

    def __init__(self, tmp, services, lab, kit):
        self.tmp, self.services, self.lab, self.kit = tmp, services, lab, kit
        self.behind, self.tokens, self.log = PAST, 0, []
        self.started = time.monotonic()
        self.open(tmp / "exchange", None)
        self.containers = [lab._owned[r] for r in ("supplier", "buyer")]
        import qualify_receipt

        self.forbidden = sorted(qualify_receipt.supplier_forbidden(lab.root))

    def open(self, root, database):
        root.mkdir(mode=0o700, exist_ok=True)
        self.root, self.database = root, database
        self.store, self.blobs = backup.stores(root, database)[0], Blobs(root)

    def now(self):
        return int(time.time()) - self.behind

    def age(self):
        return round(time.monotonic() - self.started)

    def later(self, seconds):
        self.behind -= seconds
        need(self.behind > 0, "the simulated clock caught up with the real one")

    def begin(self, case, replaces=None, files=None):
        """`files` is an order and a product. Without them `case` names a pump."""
        self.order, self.product = files or (
            (FIX / f"{case.split('-')[1]}.request.json").read_bytes(),
            (FIX / f"{case}.aasx").read_bytes(),
        )
        report = repository.readback.inspect_receipt(self.product, "aasx", self.order)
        self.pins = evidence.snapshot(self.order, self.product, report)
        self.revision = self.pins["revision"]
        self.ledgers = self.tmp / f"ledgers-{case}"
        self.ledgers.mkdir(mode=0o700)
        self.changes = self.tmp / f"changes-{case}"
        self.changes.touch()
        self.submit(self.approve(replaces))

    def approve(self, replaces=None):
        target = self.pins["target"]
        got = repository.readback.read_product(self.product, "aasx", target)
        return {
            "by": "lab",
            "at": self.now(),
            "revision": self.revision,
            "replaces": replaces,
            "shell": got.environment["assetAdministrationShells"][0]["id"],
        }

    def submit(self, approval=None):
        life, approval = lifetime(self.containers), approval or self.approve()
        args = self.order, self.product, self.pins, approval, life, self.now()
        return operations.submit(self.store, self.blobs, ORG, *args)

    def use(self, product):
        """Look at another revision for the same order from here on."""
        report = repository.readback.inspect_receipt(product, "aasx", self.order)
        self.product, self.pins = (
            product,
            evidence.snapshot(self.order, product, report),
        )
        self.revision = self.pins["revision"]
        return self.revision

    def refused(self, approval, reason):
        try:
            self.submit(approval)
        except Conflict as exc:
            need(reason in str(exc), f"refused for another reason: {exc}")
            self.log.append({"refused": reason})
        else:
            need(False, f"accepted: {reason}")

    def killed(self, fault):
        """Work until the fault strikes. Other steps may come first."""
        for _ in range(6):
            if (out := self.tick(fault=fault)) == "killed":
                self.log.append({"fault": fault, "at": self.age()})
                return self.later(LEASE)
            need(out[0] and out[0]["outcome"] == "confirmed", f"{fault}: {out}")
        need(False, f"never struck: {fault}")

    def drain(self):
        """Work until nothing is due, whichever revision it belongs to."""
        done = []
        for _ in range(20):
            out = self.tick()[0]
            if out is None:
                self.log.append({"steps": done, "at": self.age()})
                return done
            need(out["outcome"] == "confirmed", f"drain: {out}")
            done.append(out["kind"])
        need(False, "never idle")

    def shared(self):
        """Whether the repository holds this package and the registry names it."""
        before = Counted(self.services.t)
        try:
            repository.store(before, self.product, self.order)
        except repository.readback.ReadbackError:
            need(before.changes == 0, "looking changed the repository")
            return False, self.listed()
        need(before.changes == 0, "looking changed the repository")
        return True, self.listed()

    def listed(self):
        return registry._lookup(self.services.t, self.revision, registry.BUYER) != []

    def withdraw(self):
        self.later(W.SETTLE)  # simulated, like every other wait but the first lease
        with self.store.tx() as c:
            # The recorded lifetime: a restarted connector does not prevent this.
            life = operations.current_epoch(c, ORG)
            args = self.revision, "withdraw", {"why": "lab"}, life, self.now()
            return operations.enqueue(c, ORG, *args)

    def spawn(self, owner="w", **extra):
        job = {
            "exchange": str(self.root),
            "database": self.database and str(self.database),
            "ledgers": str(self.ledgers),
            "log": str(self.changes),
            "lab": str(self.lab.root),
            "services": str(self.services.root),
            "bridge": self.lab.prefix + "-bridge",
            "verifier": self.services.prefix + "-verifier",
            "containers": self.containers,
            "kit": str(self.kit),
            "buyer": {
                "volume": self.buyer.volume,
                "trusted": self.buyer.trusted,
                "pem": self.buyer.public_pem.decode(),
            },
            "forbidden": self.forbidden,
            "revision": self.revision,
            "behind": self.behind,
            "owner": owner,
            **extra,
        }
        env = {k: v for k, v in os.environ.items() if k != "DOCKER_HOST"}
        p = subprocess.Popen(
            [sys.executable, __file__, "--worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        p.stdin.write(json.dumps(job).encode())
        p.stdin.close()
        p.stdin = None
        return p

    def result(self, p):
        out, err = p.communicate(timeout=300)
        if p.returncode == -signal.SIGKILL:
            return "killed"
        need(p.returncode == 0, f"worker failed: {err.decode()[-400:]}")
        got = json.loads(out)
        need(got["leaked"] is False, "an access token reached a file")
        self.tokens += got["tokens"]
        return got["steps"]

    def tick(self, **extra):
        return self.result(self.spawn(**extra))

    def step(self, kind, *faults):
        """Run one step to its end through the given faults."""
        for fault in faults:
            out = self.tick(fault=fault)
            if fault.startswith("kill"):
                need(out == "killed", f"{kind}: {fault}: {out}")
            else:
                need(out[0]["outcome"] == "waiting", f"{kind}: {fault}: {out}")
            self.log.append({"step": kind, "fault": fault, "at": self.age()})
            self.later(LEASE)
        if not (faults and faults[-1] == "kill call finish"):
            out = self.tick()
            if out[0] and out[0].get("reason") == "ended" and self.collided(kind):
                self.again(kind, COLLISION)
                out = self.tick()
            done = out[0] and (out[0]["kind"], out[0]["outcome"])
            need(done == (kind, "confirmed"), f"{kind}: {out}")
            self.log.append({"step": kind, "outcome": "confirmed", "at": self.age()})
        need(self.states()[kind][-1] == "confirmed", f"{kind} not confirmed")

    def together(self, until, workers=3):
        """Let several workers race for every step until one kind is confirmed."""
        steps, busy = [], set()
        for _ in range(3):
            ps = [self.spawn(owner=f"w{n}", until=until) for n in range(workers)]
            runs = [self.result(p) for p in ps]
            steps += [s for r in runs for s in r]
            busy |= {
                n for n, r in enumerate(runs) for s in r if s["outcome"] == "confirmed"
            }
            ended = {s["kind"] for r in runs for s in r if s.get("reason") == "ended"}
            if len(ended) != 1 or not self.collided(*ended):
                break
            self.again(*ended, COLLISION)
        won = [s["kind"] for s in steps if s["outcome"] == "confirmed"]
        need(len(won) == len(set(won)) and until in won, f"race: {steps}")
        self.log.append(
            {
                "race": sorted(won),
                "workers": workers,
                "successful": len(busy),
                "at": self.age(),
            }
        )

    def states(self):
        out = {}
        for o in operations.history(self.store, ORG, self.revision)["operations"]:
            out.setdefault(o["kind"], []).append(o["state"])
        return out

    def sent(self):
        lines = self.changes.read_text().split()
        names = {n: n.replace(" ", "-") for n in CHANGES}
        return {n: lines.count(k) for n, k in names.items() if k in lines}

    def remote(self):
        """How many contracts and transfers each connector has for this product."""
        asset, t, out = f"studio-{self.revision}", self.lab.t, {}
        for role in ("supplier", "buyer"):
            found = W._assets(t, role, W.NEGOTIATIONS, asset)
            made = [x for x in found if x["state"] == "FINALIZED"]
            out[f"{role} negotiate"] = len(made)
            out[f"{role} transfer"] = len(W._assets(t, role, W.TRANSFERS, asset))
        return out

    def spares(self, path):
        """Supplier items besides the ones the buyer's connector names: ended or not."""
        asset, t = f"studio-{self.revision}", self.lab.t
        pairs = {
            (x["@id"], x.get("correlationId"))
            for x in W._assets(t, "buyer", path, asset)
            if x["state"] != "TERMINATED"
        }
        return sorted(
            x["state"]
            for x in W._assets(t, "supplier", path, asset)
            if (x.get("correlationId"), x["@id"]) not in pairs
        )

    def settle(self, kind):
        """Go on until this request has either succeeded or ended."""
        for _ in range(12):
            out = self.tick()[0]
            if out and out["outcome"] != "waiting":
                need(out["kind"] == kind, f"settle: {out}")
                return out
            self.later(61)
        need(False, f"{kind} never settled: {out}")

    def collided(self, kind):
        """Whether the buyer's connector gave up because the supplier's was busy.

        EDC answers 409 while it still holds its own lease on an item, and the sender
        takes that as final. It is no refusal, but only the text of the error says so.
        """
        asset = f"studio-{self.revision}"
        items = W._assets(self.lab.t, "buyer", W.PATHS[kind], asset)
        last = max(items, key=lambda x: x["createdAt"], default={})
        ended = last.get("state") == "TERMINATED"
        return ended and "already leased" in str(last.get("errorDetail"))

    def again(self, kind, because, out=None):
        """The connector ended this request. Nobody asks again until a person does."""
        out = out or self.settle(kind)
        need((out["kind"], out["outcome"]) == (kind, "rejected"), f"ended: {out}")
        need(set(self.spares(W.PATHS[kind])) <= set(W.OVER), "still open")
        self.later(LEASE)
        need(self.tick() == [None], "asked again on its own")
        why = {"by": "lab", "because": because}
        operations.retry(self.store, ORG, out["id"], why, self.now())
        self.log.append({"askedAgain": kind, "because": because, "at": self.age()})

    def end_transfer(self):
        """End the running transfer on the supplier's connector, as its owner may."""
        asset, t = f"studio-{self.revision}", self.lab.t
        (mine,) = W._assets(t, "supplier", W.TRANSFERS, asset)
        body = {
            "@context": dict(transfers.CTX),
            "@type": "TerminateTransfer",
            "reason": "ended by the supplier",
        }
        path = f"{W.TRANSFERS}/{mine['@id']}"
        end, busy = time.monotonic() + 30, 0
        while True:
            # A connector that still works on the transfer answers 409: ask again.
            try:
                t.management("supplier", "POST", f"{path}/terminate", body, (204,))
                break
            except TransportError as exc:
                need("HTTP 409" in str(exc), f"end transfer: {exc}")
                busy += 1
            need(time.monotonic() < end, "the transfer could not be ended")
            time.sleep(0.5)
        while transfers._m(t, "supplier", "GET", path)["state"] != "TERMINATED":
            need(time.monotonic() < end, "the transfer did not end")
            time.sleep(0.5)
        self.log.append({"endedBySupplier": 1, "busyAnswers": busy})

    def fresh_transfer(self):
        """What a buyer gets who asks again under the agreement it already has.

        A finished agreement cannot be ended, so its connector may still ask.
        """
        t, path = self.lab.t, W.TRANSFERS
        history = operations.history(self.store, ORG, self.revision)["operations"]
        agreement = [o["result"] for o in history if o["kind"] == "negotiate"][-1]
        body = {
            "@context": dict(transfers.CTX),
            "@type": "TransferRequest",
            "counterPartyAddress": transfers.DSP,
            "contractId": agreement["buyerAgreementId"],
            "protocol": transfers.PROTO,
            "transferType": "HttpData-PULL",
        }
        made = t.management("buyer", "POST", path, body, expected=(200, 201))
        item, end = f"{path}/{made['@id']}", time.monotonic() + 30
        while True:
            state = transfers._m(t, "buyer", "GET", item)["state"]
            if state in ("STARTED", "TERMINATED") or time.monotonic() > end:
                break
            time.sleep(0.5)
        out = {"transfer": state, "http": None, "bytes": None}
        if state == "STARTED":
            address = f"/v3/edrs/{made['@id']}/dataaddress"
            token = transfers._m(t, "buyer", "GET", address)["authorization"]
            product, keys = self.pins["productSha256"], self.lab.root / "keys"
            proof = delivery.proof(keys, token, self.revision, product)
            out["http"], _, got = delivery.fetch(t, token, proof)
            out["bytes"] = got == self.product
            need(out["bytes"] or self.product not in got, "wrapped product")
        self.log.append({"freshTransfer": out})
        return out

    def closed(self):
        """Nothing about this revision can be found, offered or fetched any more."""
        rev, prod, t = self.revision, self.pins["productSha256"], self.lab.t
        spec = offers.specifications(rev, prod)["contractdefinitions"]
        asset, files = f"studio-{rev}", self.lab.root / "files" / rev
        ended = all(
            x["state"] == "TERMINATED"
            for role in ("supplier", "buyer")
            for x in W._assets(t, role, W.TRANSFERS, asset)
        )
        return (
            ended
            and not W._assets(t, "buyer", "/v3/edrs", asset)
            and (files / delivery.TOMB).exists()
            and offers._catalog(t, "buyer", rev, prod) is None
            and not offers.read(t, "contractdefinitions", spec)
            and registry._lookup(self.services.t, rev, registry.BUYER) == []
        )

    def receipts(self):
        out, inn = (Ledger(self.ledgers / n) for n in ("outbox", "inbox"))
        history = operations.history(self.store, ORG, self.revision)["operations"]
        results = [o["result"] for o in history if o["kind"] == "inspect"]
        for r in (r for r in results if r):
            raw = inn.get(r["receiptId"])
            need(raw is not None and raw == out.get(r["receiptId"]), "receipt lost")
            need(sha(raw) == r["receiptSha256"], "receipt changed")
        return {"supplier": inn.count(), "buyer": out.count()}

    def summary(self):
        log, self.log = self.log, []
        return {
            "states": self.states(),
            "sent": self.sent(),
            "remote": self.remote(),
            "receipts": self.receipts(),
            "log": log,
        }


ONCE = {n: 1 for n in CHANGES if n not in ("replace entry", "remove")}


def crashes(b):
    out = {}
    with Buyer(b.kit, (FIX / "json.request.json").read_bytes()) as b.buyer:
        b.begin("one-json")
        b.step("store", "kill reply POST .*/upload$")
        b.step("discover", "kill reply POST .*/shell-descriptors$")
        b.step("offer", "kill reply POST .*/v3/contractdefinitions$")
        b.step(
            "negotiate",
            "kill reply POST .*/v3/contractnegotiations$",
            "kill call bind",
            "kill call finish",
        )
        b.step("transfer", "drop reply POST .*/v3/transferprocesses$")
        b.step("receive", "kill reply GET .*:8185/")
        b.step("inspect", "kill call sign", "kill call deliver")
        need(b.closed() is False, "the offer should be live")
        b.withdraw()
        b.step(
            "withdraw",
            "kill reply DELETE .*/v3/contractdefinitions/",
            "kill reply POST .*/terminate$",
        )
        need(b.closed(), "still reachable after withdrawal")
        need(b.tick() == [None], "work left over")
        out["every step"] = got = b.summary()
        need(got["sent"] == ONCE, f"changes repeated: {got['sent']}")
        need(set(got["remote"].values()) == {1}, f"objects: {got['remote']}")
        need(got["receipts"] == {"supplier": 1, "buyer": 1}, "receipts")

        # A request that was prepared but never sent. This package has the identifiers of
        # the last one, so it is approved as its replacement.
        b.begin("five-json", b.revision)
        b.step("store")
        b.step("discover")
        b.step("offer")
        need(b.tick(fault="kill call prepare") == "killed", "prepare")
        b.later(LEASE)
        held = b.tick()[0]
        need(held["reason"] == "outcome-unknown", f"unsent: {held}")
        need(b.sent().get("negotiate") is None, "sent again")
        b.withdraw()
        seen = [held]
        for _ in range(4):
            b.later(301)
            seen += b.tick()
        b.log = [
            {k: s[k] for k in ("kind", "outcome", "reason") if k in s}
            for s in seen
            if s
        ]
        need(b.closed(), "unsent: still reachable")
        out["never sent"] = got = b.summary()
        need(got["states"]["negotiate"] == ["conflict"], f"unsent: {got}")
        need(got["states"]["withdraw"] == ["confirmed"], f"unsent: {got}")
        need(set(got["remote"].values()) == {0}, "unsent: objects")
    return out


def lifetimes(b):
    supplier = b.containers[0]
    with Buyer(b.kit, (FIX / "json.request.json").read_bytes()) as b.buyer:
        b.begin("one-json")
        b.step("store")

        # A worker dies while it holds a lease. Nothing but real time frees the step.
        started = time.monotonic()
        kill = "kill reply POST .*/shell-descriptors$"
        need(b.tick(fault=kill, ttl={"discover": SHORT}) == "killed", "lease holder")
        tries = 0
        while (out := b.tick()) == [None]:
            tries += 1
            time.sleep(3)
        waited = time.monotonic() - started
        need(out[0]["kind"] == "discover" and waited >= SHORT, f"lease: {waited}")
        b.log.append({"realLeaseSeconds": round(waited), "refusedMeanwhile": tries})

        b.together("negotiate")
        need(b.tick(fault="kill call bind") == "killed", "transfer bound")
        need(b.states()["transfer"] == ["bound"], "transfer not bound")
        first = b.remote()
        need(set(first.values()) == {1}, f"first lifetime: {first}")

        # Both connectors keep their state in memory. A restart loses it.
        b.later(LEASE)
        runtime.docker(["restart", supplier])
        b.lab.ready()
        need(preflight.verify(b.lab.t).get("ok") is True, "supplier restart")
        need(b.tick() == [None], "worked against an unknown connector")
        half = b.tick(adopt=True)[0]
        need("still holds" in half.get("refused", ""), f"half restart: {half}")
        runtime.docker(["restart", b.containers[1]])
        b.lab.ready()
        need(preflight.verify(b.lab.t).get("ok") is True, "buyer restart")
        lost = b.tick(adopt=True)[0]
        need(len(lost.get("adopted", [])) == 1, f"adopt: {lost}")
        need(b.states()["transfer"] == ["remote_lost"], "loss not recorded")
        need(set(b.remote().values()) == {0}, "state survived the restart")
        b.log.append({"restart": {"half": half["refused"], "remoteLost": 1}})

        # The same approved revision again. The supplier ends a transfer already begun.
        b.submit()
        b.together("negotiate")
        need(b.tick(fault="kill call bind") == "killed", "second transfer bound")
        b.end_transfer()
        b.later(LEASE)
        b.again("transfer", "the supplier ended it")
        b.together("inspect")
        second = b.remote()
        need(set(second.values()) == {1, 2}, f"second lifetime: {second}")

        # A complete exchange in a third lifetime, beside the one that is recorded.
        for c in b.containers:
            runtime.docker(["restart", c])
        b.lab.ready()
        need(preflight.verify(b.lab.t).get("ok") is True, "second restart")
        need(b.tick(adopt=True) == [{"adopted": []}], "completed work given up")
        b.submit()
        b.together("inspect")
        need(b.closed() is False, "the offer should be live")
        third = b.remote()
        need(set(third.values()) == {1}, f"third lifetime: {third}")
        # Only the supplier restarts. The buyer's connector still shows the transfer.
        runtime.docker(["restart", supplier])
        b.lab.ready()
        need(preflight.verify(b.lab.t).get("ok") is True, "supplier alone")
        left = b.remote()
        need((left["supplier transfer"], left["buyer transfer"]) == (0, 1), "one side")
        b.withdraw()
        b.together("withdraw")
        need(b.closed(), "still reachable after withdrawal")
        b.log.append({"withdrawnAfterOneSidedRestart": left})
        races = [x["successful"] for x in b.log if "race" in x]
        need(max(races) > 1, "no two workers ever shared the work")
        got = b.summary()
        need(got["receipts"] == {"supplier": 2, "buyer": 2}, "receipts")
        # Stored and registered once: neither service was restarted.
        need((got["sent"]["upload"], got["sent"]["register"]) == (1, 1), "stored twice")
        # One request per lifetime, and the one that was explicitly asked for again.
        need((got["sent"]["negotiate"], got["sent"]["transfer"]) == (3, 4), "requests")
        need(
            got["states"]["negotiate"] == ["confirmed"] * 3
            and got["states"]["transfer"]
            == ["remote_lost", "rejected", "confirmed", "confirmed"],
            f"attempts: {got['states']}",
        )
        return got


def silences(b):
    supplier = b.containers[0]
    with Buyer(b.kit, (FIX / "json.request.json").read_bytes()) as b.buyer:
        b.begin("one-json")
        b.together("offer")
        asked = {}
        for kind in ("negotiate", "transfer"):
            runtime.docker(["pause", supplier])
            since = time.monotonic()
            try:
                silent = b.tick()[0]
                time.sleep(max(0, SILENCE - (time.monotonic() - since)))
            finally:
                runtime.docker(["unpause", supplier])
            went = (silent["kind"], silent["outcome"])
            need(went == (kind, "waiting"), f"silent supplier: {silent}")
            asset, path = f"studio-{b.revision}", W.PATHS[kind]
            time.sleep(5)  # let the supplier work through what it received
            found = W._assets(b.lab.t, "supplier", path, asset)
            b.later(LEASE)
            out = b.settle(kind)
            b.log.append(
                {
                    "silence": kind,
                    "supplierItems": sorted(x["state"] for x in found),
                    "outcome": out["outcome"],
                    "at": b.age(),
                }
            )
            asked[kind] = 1
            if out["outcome"] == "rejected":
                b.again(kind, "the supplier did not answer", out)
                b.step(kind)
                asked[kind] = 2
            need(out["outcome"] in ("rejected", "confirmed"), f"silence: {out}")
            # Whatever happened, one agreement or transfer is in use, and every other
            # supplier item is over. A finished agreement cannot be ended: count those.
            spare = b.spares(path)
            need(set(spare) <= set(W.OVER), f"spare: {spare}")
            need(kind == "negotiate" or "FINALIZED" not in spare, "transfer state")
            gone = {
                x["@id"]
                for x in W._assets(b.lab.t, "supplier", path, asset)
                if x["state"] == "TERMINATED"
            }
            live = [
                x
                for x in W._assets(b.lab.t, "buyer", path, asset)
                if x["state"] != "TERMINATED" and x.get("correlationId") not in gone
            ]
            need(len(live) == 1, f"in use: {live}")
            b.log.append({"inUse": 1, "spare": spare})
        b.together("inspect")
        b.withdraw()
        b.together("withdraw")
        need(b.closed(), "still reachable after withdrawal")
        got = b.summary()
        need(got["sent"]["negotiate"] == asked["negotiate"], "negotiations")
        need(got["sent"]["transfer"] == asked["transfer"], "transfers")
        need(got["receipts"] == {"supplier": 1, "buyer": 1}, "receipts")
        return got


def rotation(b):
    """New keys and a new password while a contract is open and the file not yet sent."""
    from qualify_receipt import supplier_forbidden

    t, root = b.lab.t, b.lab.root / "keys"
    with Buyer(b.kit, (FIX / "json.request.json").read_bytes()) as b.buyer:
        b.begin("one-json")
        b.step("store")

        def between():
            out = b.tick()[0]
            need((out["kind"], out["outcome"]) == ("discover", "waiting"), f"{out}")
            log = subprocess.run(
                ["docker", "logs", b.services._owned["postgres"]],
                capture_output=True,
                timeout=30,
            ).stderr
            refused = b'password authentication failed for user "registry"' in log
            need(refused, "the registry was not refused")
            b.log.append({"registryWithOldPassword": out["reason"]})
            b.later(LEASE)

        b.services.renew_registry_password(between)
        b.step("discover")
        b.together("transfer")
        # Once more, now that there is an entry and a contract.
        b.services.renew_registry_password(lambda: None)
        need(b.listed(), "the registry lost the entry")

        old = b.tmp / "old-keys"
        for role in ("supplier", "buyer"):
            shutil.copytree(root / role, old / role)
        before = Transport(t._container, old)
        for role in ("supplier", "buyer"):
            keys.renew(root, role)
        b.forbidden = sorted({*b.forbidden, *supplier_forbidden(b.lab.root)})
        # The buyer signs with its new key, and the supplier still expects the old one.
        runtime.docker(["restart", b.lab._owned["buyer"]])
        b.lab.ready()
        refused = None
        try:
            t.management("buyer", "POST", "/v3/catalog/request", preflight.CAT_REQ)
        except TransportError as exc:
            refused = str(exc).rsplit(" ", 1)[1]
        need(refused == "502", f"the buyer with an unknown key: {refused}")
        # The supplier does answer a participant whose key it knows.
        t.management("denied", "POST", "/v3/catalog/request", preflight.CAT_REQ)
        need(b.tick() == [None], "worked against an unknown connector")
        for role in ("supplier", "denied"):
            runtime.docker(["restart", b.lab._owned[role]])
        b.lab.ready()
        need(preflight.verify(t).get("ok") is True, "new keys")
        path = "/v3/assets/request"
        for role in ("supplier", "buyer"):
            try:
                before.management(role, "POST", path, preflight.QUERY)
            except TransportError as exc:
                need(str(exc).endswith(("HTTP 401", "HTTP 403")), f"old key: {exc}")
            else:
                need(False, f"{role} still accepts its old management key")
        lost = b.tick(adopt=True)[0]
        need(len(lost.get("adopted", [])) == 1, f"adopt: {lost}")
        b.log.append({"buyerWithUnknownKey": refused, "givenUp": 1, "at": b.age()})

        b.submit()
        b.together("transfer")
        history = operations.history(b.store, ORG, b.revision)["operations"]
        item = [o["remote"] for o in history if o["kind"] == "transfer"][-1]
        address = f"/v3/edrs/{item}/dataaddress"
        token = transfers._m(t, "buyer", "GET", address)["authorization"]

        def fetch(token, signer):
            proof = delivery.proof(signer, token, b.revision, b.pins["productSha256"])
            code, _, got = delivery.fetch(t, token, proof)
            need((code == 200) == (got == b.product), "wrong bytes")
            need(code == 200 or b.product not in got, "wrapped product")
            return code

        def signed(keyring):
            return jwt.encode(
                jwt.decode(token, options={"verify_signature": False}),
                (keyring / "supplier/transfer-key.pem").read_bytes(),
                algorithm="RS256",
                headers=jwt.get_unverified_header(token),
            )

        got = {
            "old signing key": fetch(token, old),
            "old transfer key": fetch(signed(old), root),
            "new keys": fetch(signed(root), root),
        }
        wanted = {"old signing key": 403, "old transfer key": 403, "new keys": 200}
        need(got == wanted, f"download: {got}")
        b.log.append({"download": got})
        b.together("inspect")
        b.withdraw()
        b.together("withdraw")
        need(b.closed(), "still reachable after withdrawal")
        got = b.summary()
        need(got["receipts"] == {"supplier": 1, "buyer": 1}, "receipts")
        need((got["sent"]["upload"], got["sent"]["register"]) == (1, 1), "stored twice")
        for kind in ("negotiate", "transfer"):
            asked = sum(1 for x in got["log"] if x.get("askedAgain") == kind)
            need(got["sent"][kind] == 2 + asked, f"sent: {got['sent']}")
        return got


def changed(product, order, postcode):
    """The same product, one value different: same identifiers, another revision."""
    rb = repository.readback
    target = rb.inspect_receipt(product, "aasx", order)["target"]
    got = rb.read_product(product, "aasx", target)
    todo, found = [got.environment["submodels"]], 0
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            if x.get("idShort") == "PostalCode":
                x["value"], found = postcode, found + 1
            todo += x.values()
        elif isinstance(x, list):
            todo += x
    need(found == 1, f"{found} postal codes")
    return rb.pack(rb.serialize(got.environment, "json", target), "json", got.parts)


def revisions(b):
    with Buyer(b.kit, (FIX / "json.request.json").read_bytes()) as b.buyer:
        b.begin("one-json")
        one, first = b.product, b.revision
        two = changed(one, b.order, "52070")
        approved = operations.history(b.store, ORG, first)["operations"][0]
        approved = approved["intent"]["approval"]
        b.together("transfer")

        # The second revision is approved while the first contract is being fulfilled.
        second = b.use(two)
        need(second != first, "same revision")
        b.submit(b.approve(first))
        b.killed("kill reply DELETE .*:8081/(shells|submodels)/")
        b.killed("kill reply POST .*/upload$")
        b.killed("kill reply PUT .*/shell-descriptors/")
        b.drain()
        need(b.shared() == (True, True), "the second revision is not in place")
        need(b.closed() is False, "the second offer should be live")
        need(b.receipts() == {"supplier": 2, "buyer": 2}, "receipts")
        need(b.states()["inspect"] == ["confirmed"], "second receipt")
        b.use(one)
        need(b.shared() == (False, False), "the first revision is still in place")
        need(b.states()["inspect"] == ["confirmed"], "first receipt")
        need(b.remote()["buyer transfer"] == 1, "the first contract was cut off")
        # The agreement was not ended by the replacement. It still gives its bytes.
        need(b.fresh_transfer()["bytes"] is True, "the first agreement was cut off")
        history = operations.history(b.store, ORG, first)
        b.refused(approved, "out of date")
        b.use(changed(one, b.order, "10115"))
        b.refused(b.approve(first), "out of date")
        need(operations.history(b.store, ORG, first) == history, "history changed")

        # Back to the first one. Its offer still stands, so it is not made again.
        b.use(one)
        back = b.approve(second)
        b.submit(back)
        need(b.drain() == ["store", "discover"], "more than the shared places")
        need(b.shared() == (True, True), "the first revision is not back")
        b.use(two)
        need(b.shared() == (False, False), "the second revision is still in place")

        # Withdrawing the second one must not touch what now belongs to the first.
        b.withdraw()
        need(b.drain() == ["withdraw"], "withdrawal")
        need(b.closed(), "the second revision is still reachable")
        late = b.fresh_transfer()
        need(late["bytes"] is not True and late["http"] != 200, f"late: {late}")
        b.use(one)
        need(b.shared() == (True, True), "the withdrawal removed the first revision")
        need(b.closed() is False, "the withdrawal closed the first offer")

        for role in ("mongo", "basyx", "postgres", "dtr"):
            b.services.restart(role)
        need(b.shared() == (True, True), "the services lost the product")
        b.log.append({"servicesRestarted": 4, "at": b.age()})

        # Both connectors lose everything. The last decision goes on without a new one.
        for c in b.containers:
            runtime.docker(["restart", c])
        b.lab.ready()
        need(preflight.verify(b.lab.t).get("ok") is True, "restart")
        need(set(b.remote().values()) == {0}, "state survived the restart")
        need(b.tick(adopt=True) == [{"adopted": []}], "completed work given up")
        b.refused(approved, "out of date")
        b.submit(back)
        b.drain()
        need(b.shared() == (True, True) and b.closed() is False, "not live again")
        need(b.receipts() == {"supplier": 3, "buyer": 3}, "receipts")
        b.use(two)
        need(b.closed(), "the withdrawn revision came back")
        b.refused(b.approve(first), "withdrawn")
        got = {"second": b.states(), "receipts": b.receipts()}
        b.use(one)
        got |= {"first": b.states(), "sent": b.sent(), "log": b.log}
        need(got["sent"]["upload"] == 3 and got["sent"]["register"] == 1, "stored")
        need(got["sent"]["publish"] == 3, f"offers: {got['sent']}")
        need(got["sent"]["negotiate"] == got["sent"]["transfer"] == 3, "contracts")
        return got


def database(b):
    folder = DATABASE
    admin, service = folder / "admin.json", folder / "service.json"
    container = (folder / "container").read_text()

    def owner(*statements):
        raw = postgres._open(admin)
        for s in statements:
            raw.cursor().execute(s)
        raw.commit()
        raw.close()

    def crash():
        """The server loses all its processes and recovers from its log."""
        runtime.docker(["exec", container, "pkill", "-9", "-f", "checkpointer"])

    def rotate():
        """For two seconds the workers hold a password that is no longer valid."""
        new = secrets.token_hex(24)
        owner(
            f"ALTER ROLE service PASSWORD '{new}'",
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE usename = 'service'",
        )
        time.sleep(2)
        fd = os.open(folder / ".new", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(postgres.settings(service) | {"password": new}, f)
        os.replace(folder / ".new", service)

    def through(until, harm):
        """Workers go on while the database fails, until this step is confirmed."""
        struck, seen = 0, []
        for n in range(24):
            if state_of(until) == "confirmed":
                break
            p = b.spawn()
            time.sleep(1 + n % 6 * 0.4)
            if p.poll() is None and struck < 6:
                harm()
                struck += 1
            out = b.result(p)[0]
            seen.append((out or {}).get("reason") or (out or {}).get("outcome"))
            if out and out.get("reason") == "ended" and b.collided(out["kind"]):
                b.again(out["kind"], COLLISION)
            b.later(LEASE)
        need(state_of(until) == "confirmed", f"{until} through {harm}: {seen}")
        need(struck > 0, "nothing happened to the database")
        b.log.append(
            {harm.__name__: struck, "until": until, "came": seen, "at": b.age()}
        )

    def state_of(kind):
        return patient(b.states).get(kind, [None])[-1]

    owner("DROP SCHEMA IF EXISTS exchange CASCADE")
    need(postgres.prepare(admin, "exchange", "service") == "created", "tables")
    b.open(b.root, service)
    with Buyer(b.kit, (FIX / "json.request.json").read_bytes()) as b.buyer:
        b.begin("one-json")
        approval = operations.history(b.store, ORG, b.revision)["operations"][0]
        approval = approval["intent"]["approval"]
        through("offer", crash)
        through("negotiate", rotate)
        running = b.spawn()  # a backup does not wait for the workers
        saved = backup.save(b.root, b.tmp / "backup", service)
        b.result(running)
        b.later(LEASE)
        b.together("inspect")
        need(b.receipts() == {"supplier": 1, "buyer": 1}, "receipts")
        sent = b.sent()
        need(sent["negotiate"] == 1 + asked_again(b, "negotiate"), f"sent: {sent}")
        need(sent["transfer"] == 1 + asked_again(b, "transfer"), f"sent: {sent}")

        # The database and the files are gone. The backup knows no transfer yet.
        owner("DROP SCHEMA exchange CASCADE")
        need(postgres.prepare(admin, "exchange", "service") == "created", "tables")
        restored = b.tmp / "restored"
        restored.mkdir(mode=0o700)
        need(backup.restore(b.tmp / "backup", restored, admin) == saved, "restored")
        b.open(restored, service)
        need("inspect" not in b.states(), "the backup is not older")
        for c in b.containers:
            runtime.docker(["restart", c])
        b.lab.ready()
        need(preflight.verify(b.lab.t).get("ok") is True, "restart")
        lost = b.tick(adopt=True)
        need("adopted" in lost[0], f"new lifetime refused: {lost}")
        b.submit(approval)
        b.together("inspect")
        need(b.receipts() == {"supplier": 2, "buyer": 2}, "receipts")
        b.withdraw()
        b.together("withdraw")
        need(b.closed(), "still reachable after withdrawal")
        return b.summary() | {"backup": saved}


def asked_again(b, kind):
    """How often a person asked again, because the two connectors had collided."""
    return sum(1 for x in b.log if x.get("askedAgain") == kind)


DATABASE = None
PLANS = {p.__name__: p for p in (crashes, lifetimes, silences, rotation, revisions)}


def bench(plan, kit):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        with ThreadPoolExecutor(1) as pool:
            storage, lab = Storage(tmp / "storage"), runtime.Lab(tmp / "run")
            later = pool.submit(storage.__enter__)
            try:
                with lab:
                    need(preflight.verify(lab.t).get("ok") is True, "preflight")
                    later.result()
                    b = Bench(tmp, storage, lab, kit)
                    got = plan(b)
                    need(b.tokens > 0, "no token was ever seen")
                    return got
            finally:
                later.exception()  # wait for a start that is still running
                storage.close()


def sources(*more):
    """Digests of the code this evidence is about."""
    files = [
        *(p for p in HERE.glob("*.py") if not p.name.startswith("test_")),
        *(HERE / "inspection").glob("*.py"),
        *Path(operations.__file__).parent.glob("*.py"),
        *more,
    ]
    root = HERE.parents[1]
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(files)
    }


def main(kit, output, only=None):
    started = time.monotonic()
    known = PLANS | ({"database": database} if DATABASE else {})
    plans = [only] if only else known
    with ThreadPoolExecutor(3) as pool:
        runs = {n: pool.submit(bench, known[n], kit) for n in plans}
    failed = [str(r.exception()) for r in runs.values() if r.exception()]
    if failed:
        raise SystemExit("\n".join(failed))
    ev = {name: r.result() for name, r in runs.items()}
    ev["sources"] = sources()
    ev.update(ok=True, seconds=round(time.monotonic() - started))
    text = json.dumps(ev, sort_keys=True, indent=1)
    if output:
        with open(output, "x") as f:
            f.write(text + "\n")
    print(text)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--kit", type=Path)
    p.add_argument("--output")
    p.add_argument("--only", choices=[*PLANS, "database"])
    p.add_argument("--database", type=Path)
    p.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.worker:
        work(json.load(sys.stdin))
    else:
        need(a.kit is not None, "--kit is required")
        need(a.only != "database" or a.database is not None, "--database is required")
        DATABASE = a.database and a.database.resolve()
        main(a.kit.resolve(), a.output, a.only)
