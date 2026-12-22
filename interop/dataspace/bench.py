# SPDX-License-Identifier: MPL-2.0
"""A lab with two companies, each with its own workers, store, keys and settings.

Each worker process runs inside `sandbox-exec`, the process restrictions of macOS: it
can open neither the other company's folder nor Docker, and no port but its own. What it
calls goes to a `Front`, which stands for the network between one company and its
services. That has a list of what this company may reach, and it writes down every
change. The bench itself sees everything, as nobody in a real exchange does.
"""

import hashlib
import json
import os
import re
import signal
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))


import agreements  # noqa: E402
import delivery  # noqa: E402
import inspector  # noqa: E402
import keys  # noqa: E402
import lifetime  # noqa: E402
import offers  # noqa: E402
import preflight  # noqa: E402
import registry  # noqa: E402
import repository  # noqa: E402
import runtime  # noqa: E402
import transfers  # noqa: E402
import wire  # noqa: E402
import worker as W  # noqa: E402
from app.services.exchange import backup, operations  # noqa: E402
from app.services.exchange.material import Blobs  # noqa: E402
from app.services.exchange.store import Conflict, sha  # noqa: E402
from bench_worker import patient  # noqa: E402
from inspection import claims as evidence  # noqa: E402
from inspection.box import Buyer  # noqa: E402
from inspection.ledger import Ledger  # noqa: E402
from qualify_receipt import supplier_forbidden  # noqa: E402
from storage import Storage  # noqa: E402
from transport import Transport, TransportError  # noqa: E402

FIX = HERE.parents[1] / "backend/tests/fixtures/p402"
SIDES = ("supplier", "buyer")
PAST = 6 * 3600  # how far back the workers' clock starts
LEASE = 601  # longer than any lease a worker takes
COLLISION = "the connectors collided"
# Waits that end by themselves, or as soon as the other side has done its part.
PATIENT = {"receipt-held", "settling", "spare-copies", "not-observed", "no-receipt"}
PATIENT |= {"unreconciled"}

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
# What each company can reach at all.
REACH = {
    "supplier": (
        r"[A-Z]+ http://supplier:8188/management/v3/.*",
        r"[A-Z]+ http://dtr:8080/api/v3/.*",
        r"[A-Z]+ http://basyx:8081/.*",
    ),
    "buyer": (
        r"[A-Z]+ http://buyer:8188/management/v3/.*",
        r"GET http://dtr:8080/api/v3/.*",
        r"POST http://dtr:8080/api/v3/lookup/[a-zA-Z]+",
        r"GET http://supplier:8185/public",
    ),
}
NAMES = {"supplier": registry.OWNER, "buyer": registry.BUYER}


def need(ok, message):
    if ok is not True:
        raise SystemExit(json.dumps({"ok": False, "fail": message}))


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


def free():
    with socket.create_server(("127.0.0.1", 0)) as s:
        return s.getsockname()[1]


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


class Front:
    """The way from one company to what it may use, and the record of its changes."""

    def __init__(self, role, connectors, services):
        self.role, self.ways = role, (connectors, services)
        self.sent, self.refused, self.tokens = Counter(), [], set()
        self.hooks = []  # (before the request?, pattern, act): each is used once
        self.listener = wire.Listener(("127.0.0.1", 0), self.answer, most=64).start()
        self.port = self.listener.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"

    def once(self, pattern, act, before=False):
        self.hooks.append((before, pattern, act))

    def _hook(self, line, before):
        for hook in [h for h in self.hooks if h[0] is before and re.search(h[1], line)]:
            self.hooks.remove(hook)
            hook[2]()

    def answer(self, method, path, headers, body):
        url = "http:/" + path
        line = f"{method} {url.split('?')[0]}"
        if ".." in path or not any(re.fullmatch(p, line) for p in REACH[self.role]):
            self.refused.append(line)
            return (403,)
        names = [n for n, p in CHANGES.items() if re.fullmatch(p, line)]
        self.sent.update(names)
        host = url.split("/")[2].split(":")[0]
        given = {
            k: v
            for k, v in headers.items()
            if k.lower() not in ("host", "content-length", "connection", "edc-bpn")
        }
        if host == "dtr":  # whoever asks through here is this company
            given["Edc-Bpn"] = NAMES[self.role]
        self._hook(line, True)
        try:
            way = self.ways[host in ("dtr", "basyx")]
            status, more, raw = way.request(method, url, body, given)
        except TransportError:
            return (502,)
        self._hook(line, False)
        if line.endswith("/dataaddress") and status == 200:
            self.tokens.add(json.loads(raw)["authorization"].encode())
        more = {k.lower(): v for k, v in more.items()}
        for name in ("content-length", "transfer-encoding", "connection"):
            more.pop(name, None)
        kind = more.pop("content-type", "application/json")
        return status, kind, raw, tuple(more.items())


class Company:
    """One side: its folder with settings, keys and store, and its processes."""

    def __init__(self, bench, role):
        self.bench, self.role = bench, role
        self.root = bench.tmp / role
        for folder in (self.root, self.root / "keys", self.root / "keys" / role):
            folder.mkdir(mode=0o700)
        lab, services = bench.lab, bench.services
        self.front = Front(role, lab.t, services.t)
        self.ledger = Ledger(self.root / "receipts")
        self.keys()
        self.open(self.root / "store", None)

    @property
    def other(self):
        return self.bench.buyer if self.role == "supplier" else self.bench.supplier

    def keys(self):
        """Hand this company its own keys, as they are now."""
        for name in ("management.key", "private.json")[: 1 + (self.role == "buyer")]:
            file = self.root / "keys" / self.role / name
            source = self.bench.lab.root / "keys" / self.role / name
            file.unlink(missing_ok=True)
            file.touch(mode=0o600)
            file.write_bytes(source.read_bytes())

    def open(self, folder, database):
        folder.mkdir(mode=0o700, exist_ok=True)
        self.folder, self.database = folder, database
        self.store = backup.stores(folder, database)[0]
        self.blobs = Blobs(folder)
        self.settle_down()

    def settle_down(self):
        """Write this company's settings file."""
        front, bench = self.front.url, self.bench
        given = {
            "side": self.role,
            "organization": self.role,
            "store": str(self.folder),
            "database": self.database and str(self.database),
            "keys": str(self.root / "keys"),
            "ca": None,
            "addresses": {
                "connector": f"{front}/{self.role}:8188/management",
                "registry": f"{front}/dtr:8080",
            },
        }
        if self.role == "supplier":
            given["addresses"]["repository"] = f"{front}/basyx:8081"
            given["files"] = str(bench.lab.root)
            given["receipts"] = {
                "listen": f"127.0.0.1:{bench.port}",
                "certificate": str(self.root / "tls/tls-cert.pem"),
                "key": str(self.root / "tls/tls-key.pem"),
                "ledger": str(self.root / "receipts"),
                "buyerKey": str(self.root / "buyer.pem"),
                "forbidden": sorted(bench.forbidden),
            }
        else:
            given["addresses"]["download"] = f"{front}/supplier:8185/public"
            given["partner"] = f"https://127.0.0.1:{bench.port}"
            given["partnerCa"] = str(self.root / "supplier.pem")
            given["inspector"] = f"unix://{self.root / 'i'}"
            given["outbox"] = str(self.root / "receipts")
        self.settings = self.root / "settings.json"
        self.settings.unlink(missing_ok=True)
        self.settings.touch(mode=0o600)
        self.settings.write_text(json.dumps(given, indent=1))

    # --- processes ---

    def profile(self):
        """The rules for this company's processes, in the language of `sandbox-exec`."""
        bench, own = self.bench, self.root
        ports = [self.front.port]
        if self.role == "buyer":
            ports.append(bench.port)
        if self.database:
            ports.append(int(json.loads(self.database.read_text())["port"]))
        rules = [
            "(version 1)(allow default)(deny network*)",
            *(f'(allow network-outbound (remote ip "localhost:{p}"))' for p in ports),
            f'(deny file-read* file-write* (subpath "{bench.tmp}"))',
            f'(allow file-read-metadata (literal "{bench.tmp}"))',
            f'(allow file-read* file-write* (subpath "{own}"))',
            "(deny signal)(allow signal (target same-sandbox))",
        ]
        if self.role == "supplier":
            lab = bench.lab.root
            rules += [
                "(allow network-bind network-inbound"
                f' (local ip "localhost:{bench.port}"))',
                f'(allow file-read* (literal "{lab}"))',
                f'(allow file-read* file-write* (subpath "{lab / "files"}"))',
            ]
        else:
            rules.append(
                f'(allow network-outbound (remote unix-socket (path-literal "{own / "i"}")))'
            )
        if self.database:
            rules.append(f'(allow file-read* (subpath "{self.database.parent}"))')
        return "\n".join(rules)

    def begin(self, *command):
        """Start one process of this company inside its restrictions."""
        env = {k: v for k, v in os.environ.items() if k != "DOCKER_HOST"}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        said = tempfile.TemporaryFile()
        p = subprocess.Popen(
            ["/usr/bin/sandbox-exec", "-p", self.profile(), sys.executable, *command],
            stdin=subprocess.PIPE,
            stdout=said,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=HERE,
        )
        p.said = said
        self.bench.running.append(p)
        return p

    @staticmethod
    def heard(p):
        p.said.seek(0)
        return p.said.read().decode("utf-8", "replace")

    def spawn(self, act="tick", owner="w", **more):
        job = {
            "settings": str(self.settings),
            "act": act,
            "owner": owner,
            "behind": self.bench.behind,
            "revision": self.bench.revision,
            **more,
        }
        p = self.begin("bench_worker.py")
        p.stdin.write(json.dumps(job).encode() + b"\n")
        p.stdin.flush()
        return p

    def result(self, p, seconds=300):
        try:
            code = p.wait(seconds)
        except subprocess.TimeoutExpired:
            p.kill()
            need(False, f"{self.role} did not come to an end")
        self.bench.running.remove(p)
        p.stdin.close()
        said = self.heard(p)
        if code == -signal.SIGKILL:
            return "killed"
        need(code == 0, f"{self.role} failed: {said[-600:]}")
        self.bench.leaks()
        return json.loads(said.splitlines()[-1])

    def tick(self, **more):
        out = self.result(self.spawn(**more))
        return out if out == "killed" else out[0]

    def command(self, *args):
        """One call of the installed command. Its exit code and what it said."""
        p = self.begin("exchange_worker.py", str(self.settings), *args)
        code = p.wait(120)
        self.bench.running.remove(p)
        said = self.heard(p).splitlines()
        return code, json.loads(said[-1]) if said else None

    def start(self):
        """The installed worker, as it runs all day."""
        self.process = self.begin("exchange_worker.py", str(self.settings), "run")
        return self.process

    def stop(self, how=signal.SIGTERM):
        p, self.process = self.process, None
        p.send_signal(how)
        code = p.wait(60)
        self.bench.running.remove(p)
        need(code == (0 if how == signal.SIGTERM else -how), f"{self.role}: {code}")
        return self.heard(p)

    # --- its records ---

    def life(self):
        return lifetime.read(self.bench.lab.t, self.role)

    def ops(self, kind=None):
        rev = self.bench.revision
        found = operations.history(self.store, self.role, rev)["operations"]
        return [o for o in found if kind in (None, o["kind"])]

    def states(self):
        out = {}
        try:
            for o in self.ops():
                out.setdefault(o["kind"], []).append(o["state"])
        except Conflict:
            pass  # this company does not know the revision yet
        return out

    def state(self, kind):
        return patient(self.states).get(kind, [None])[-1]

    def wait(self, kind, state="confirmed", seconds=120, attempts=1):
        """Until the running worker has brought a step this far."""
        end = time.monotonic() + seconds
        while True:
            now = self.states().get(kind, [])
            if len(now) >= attempts and now[-1] == state:
                return
            alive = self.process is None or self.process.poll() is None
            need(
                alive, f"{self.role} ended: {self.process and self.heard(self.process)}"
            )
            if time.monotonic() > end:
                said = self.heard(self.process)[-1500:] if self.process else ""
                need(False, f"{self.role} {kind}: {now} and not {state}. {said}")
            time.sleep(0.3)

    # --- one step at a time ---

    def step(self, kind, *faults):
        """Bring one step to its end through the given faults."""
        b = self.bench
        for fault in faults:
            out = self.tick(fault=fault)
            if fault.startswith("kill"):
                need(out == "killed", f"{self.role} {kind}: {fault}: {out}")
            else:
                need(out["outcome"] == "waiting", f"{kind}: {fault}: {out}")
            b.note(side=self.role, step=kind, fault=fault)
            b.later(LEASE)
        waits = []
        if not (faults and faults[-1] == "kill call finish"):
            waits = self.through(kind)
        need(self.state(kind) == "confirmed", f"{self.role} {kind} not confirmed")
        b.note(side=self.role, step=kind, outcome="confirmed", waited=waits)

    def through(self, kind, patience=PATIENT):
        """Go on with one step until it is confirmed. Returns what it waited for."""
        b, waits = self.bench, []
        for _ in range(12):
            out = self.tick()
            if out and (out["kind"], out["outcome"]) == (kind, "confirmed"):
                return waits
            why = out and out.get("reason")
            if why == "ended" and b.collided(kind):
                b.again(kind, COLLISION)
                continue
            need(why in patience, f"{self.role} {kind}: {out}")
            waits.append(why)
            b.later(61)
        need(False, f"{self.role} {kind} waits for ever: {waits}")

    def killed(self, fault):
        """Work until the fault strikes. Other steps may come first."""
        for _ in range(8):
            if (out := self.tick(fault=fault)) == "killed":
                self.bench.note(side=self.role, fault=fault)
                return self.bench.later(LEASE)
            need(bool(out) and out["outcome"] == "confirmed", f"{fault}: {out}")
        need(False, f"never struck: {fault}")

    def adopt(self):
        return self.tick(act="adopt")

    def withdraw(self):
        b = self.bench
        if b.behind:  # the clock is simulated: skip what a worker would wait for
            b.later(W.SETTLE)
        with self.store.tx() as c:
            # The recorded lifetime: a restarted connector does not prevent this.
            life = operations.current_epoch(c, self.role)
            args = b.revision, "withdraw", {"why": "lab"}, life, b.now()
            return operations.enqueue(c, self.role, *args)

    def goal(self, until):
        """How far this side gets by the time the exchange has reached a step."""
        if self.role == "supplier" and until == "receive":
            return "transfer"
        return until


class Bench:
    """One lab with one product revision under exchange at a time."""

    def __init__(self, tmp, services, lab, kit, behind=PAST):
        self.tmp, self.services, self.lab, self.kit = tmp, services, lab, kit
        self.behind, self.log, self.running = behind, [], []
        self.started, self.revision = time.monotonic(), "0" * 64
        self.port, self.forbidden = free(), set(supplier_forbidden(lab.root))
        self.box = self.inspection = self.desk = None
        self.companies = []

    def __enter__(self):
        try:
            first = (FIX / "json.request.json").read_bytes()
            self.box = Buyer(self.kit, first).__enter__()
            self.supplier = Company(self, "supplier")
            self.buyer = Company(self, "buyer")
            self.companies = [self.supplier, self.buyer]
            (self.supplier.root / "tls").mkdir(mode=0o700)
            cert, _ = keys.tls(self.supplier.root / "tls")
            shutil.copy(cert, self.buyer.root / "supplier.pem")
            (self.supplier.root / "buyer.pem").write_bytes(self.box.public_pem)
            self.inspection = inspector.serve(self.box, self.buyer.root / "i")
            for company in self.companies:
                need(company.adopt() == {"adopted": []}, "first start")
            self.receive()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        for p in self.running:
            p.kill()
            p.wait()
        if self.inspection:
            self.inspection.stop()
        for company in self.companies:
            company.front.listener.stop()
        if self.box:
            self.box.__exit__()

    def receive(self):
        """Open the supplier's end for receipts in a process of its own."""
        self.desk = p = self.supplier.spawn("desk")
        for _ in range(100):
            if self.supplier.heard(p).startswith("open"):
                return
            need(p.poll() is None, f"desk: {self.supplier.heard(p)}")
            time.sleep(0.1)
        need(False, "the desk did not open")

    def shut_desk(self):
        self.desk.stdin.close()
        need(self.desk.wait(30) == 0, "desk")
        self.running.remove(self.desk)

    # --- time and records ---

    def now(self):
        return int(time.time()) - self.behind

    def age(self):
        return round(time.monotonic() - self.started)

    def later(self, seconds):
        self.behind -= seconds
        need(self.behind > 0, "the simulated clock caught up with the real one")

    def note(self, **what):
        self.log.append(what | {"at": self.age()})

    def tell(self):
        """What was going on when a plan failed, on standard error."""
        for line in self.log[-15:]:
            print(json.dumps(line, default=str)[:600], file=sys.stderr)
        for c in self.companies:
            print(c.role, c.states(), file=sys.stderr)
            for path in (W.NEGOTIATIONS, W.TRANSFERS):
                shown = "@id", "state", "correlationId", "errorDetail", "createdAt"
                for x in self.items(c.role, path):
                    print("  ", {k: x.get(k) for k in shown}, file=sys.stderr)

    @property
    def tokens(self):
        return self.buyer.front.tokens

    def leaks(self):
        """No access token may ever rest in what a worker keeps."""
        tokens = set(self.tokens)
        if not tokens:
            return
        data = contents(*(c.root for c in self.companies))
        for company in self.companies:
            if company.root not in company.folder.parents:
                data += contents(company.folder)
            if company.database:

                def rows(c=company):
                    with c.store.tx(False) as tx:
                        return [backup._rows(tx, table) for table in backup.TABLES]

                data += patient(rows)
        need(not any(t in d for t in tokens for d in data), "a token reached a file")

    # --- decisions ---

    def begin(self, case, replaces=None, files=None):
        """`files` is an order and a product. Without them `case` names a pump."""
        self.order, self.product = files or (
            (FIX / f"{case.split('-')[1]}.request.json").read_bytes(),
            (FIX / f"{case}.aasx").read_bytes(),
        )
        for company in self.companies:
            company.front.sent.clear()
        self.use(self.product)
        self.submit(self.approve(replaces))

    def approve(self, replaces=None):
        return {
            "by": "lab",
            "at": self.now(),
            "revision": self.revision,
            "replaces": replaces,
            "shell": self.shell,
        }

    def submit(self, approval=None):
        s, approval = self.supplier, approval or self.approve()
        args = self.order, self.product, self.pins, approval, s.life(), self.now()
        return operations.submit(s.store, s.blobs, s.role, *args)

    def use(self, product):
        """Look at another revision for the same order from here on."""
        report = repository.readback.inspect_receipt(product, "aasx", self.order)
        self.product = product
        self.pins = evidence.snapshot(self.order, product, report)
        got = repository.readback.read_product(product, "aasx", self.pins["target"])
        self.shell = got.environment["assetAdministrationShells"][0]["id"]
        self.revision = self.pins["revision"]
        return self.revision

    def obtain(self, replaces=None):
        """The buyer's person takes what the registry and the catalogue show."""
        file = self.buyer.root / "order.json"
        file.write_bytes(self.order)
        more = dict(order=str(file), shell=self.shell, replaces=replaces)
        out = self.buyer.tick(act="obtain", **more)
        need(bool(out) and out["revision"] == self.revision, f"on offer: {out}")

    def refused(self, approval, reason):
        try:
            self.submit(approval)
        except Conflict as exc:
            need(reason in str(exc), f"refused for another reason: {exc}")
            self.note(refused=reason)
        else:
            need(False, f"accepted: {reason}")

    # --- both sides at work ---

    def drain(self):
        """Work until nothing is due on either side, whichever revision it is about."""
        done, quiet = [], 0
        for n in range(80):
            company = self.companies[n % 2]
            out = company.tick()
            if out is None:
                quiet += 1
                if quiet == 2:
                    self.note(steps=done)
                    return done
                continue
            quiet = 0
            if out["outcome"] == "confirmed":
                done.append(f"{company.role} {out['kind']}")
                continue
            if out.get("reason") == "ended" and self.collided(out["kind"]):
                self.again(out["kind"], COLLISION)
                continue
            need(out.get("reason") in PATIENT, f"drain: {company.role}: {out}")
            self.later(61)
        need(False, f"never idle: {done}")

    def together(self, until, workers=3, sides=SIDES):
        """Let several workers of each side race until one step is confirmed there."""
        steps, busy = [], set()
        for _ in range(4):
            crew = [
                (c, c.spawn("until", f"{c.role}-{n}", kind=c.goal(until)))
                for c in self.companies
                if c.role in sides
                for n in range(workers)
            ]
            ended = self.race(crew, steps, busy)
            if not ended:
                break
            (kind,) = ended
            need(self.collided(kind) is True, f"{kind} ended: {steps}")
            self.again(kind, COLLISION)
        won = [(who, s["kind"]) for who, s in steps if s["outcome"] == "confirmed"]
        late = [x for x in steps if x[1]["outcome"] != "confirmed"][-12:]
        need(len(won) == len(set(won)), f"done twice: {steps}")
        for c in self.companies:
            if c.role in sides:
                need(c.state(c.goal(until)) == "confirmed", f"{c.role} {until}: {late}")
        self.note(
            race=sorted(map(" ".join, won)), workers=workers, successful=len(busy)
        )

    def race(self, crew, steps, busy):
        """Wait for these processes. One that finds a request ended stops the others."""
        ended, left = set(), list(crew)
        while left:
            for company, p in [x for x in left if x[1].poll() is not None]:
                left.remove((company, p))
                name = p.pid
                for s in company.result(p):
                    steps.append((company.role, s))
                    if s["kind"] is None:
                        continue
                    if s["outcome"] == "confirmed":
                        busy.add(name)
                    if s.get("reason") == "ended":
                        ended.add(s["kind"])
                if ended:
                    for _, other in left:
                        if not other.stdin.closed:
                            other.stdin.close()
            time.sleep(0.1)
        return ended

    def deal(self, until="inspect", replaces=None, workers=3):
        """A whole exchange up to this step, from the supplier's approval on."""
        self.together("offer", workers, sides=("supplier",))
        self.obtain(replaces)
        self.together(until, workers)

    # --- what only the bench can see ---

    def items(self, role, path):
        return W.items(self.lab.t, role, path, f"studio-{self.revision}")

    def remote(self):
        """How many contracts and transfers each connector has for this product."""
        out = {}
        for role in SIDES:
            found = self.items(role, W.NEGOTIATIONS)
            made = [x for x in found if x["state"] == "FINALIZED"]
            out[f"{role} negotiate"] = len(made)
            out[f"{role} transfer"] = len(self.items(role, W.TRANSFERS))
        return out

    def spares(self, path):
        """Supplier items that the buyer's connector never named: ended or not."""
        named = {x.get("correlationId") for x in self.items("buyer", path)}
        found = self.items("supplier", path)
        return sorted(x["state"] for x in found if x["@id"] not in named)

    def paired(self):
        """What the buyer uses has its counterpart, and no other transfer is open.

        The buyer's own item may be over by now: when the supplier ends a spare copy of
        a request, the buyer's connector ends the item it made for that request. The
        worker does that only after the receipt, so nothing is lost.
        """
        for kind, path in W.PATHS.items():
            mine = self.buyer.ops(kind)[-1]["remote"]
            (item,) = [x for x in self.items("buyer", path) if x["@id"] == mine]
            theirs = {x["@id"]: x for x in self.items("supplier", path)}
            found = theirs.get(item.get("correlationId"))
            need(found is not None, f"{kind} has no counterpart: {item}")
            need(found["correlationId"] == mine, f"{kind} belongs to another: {found}")
            if kind == "transfer":
                still = {i for i, x in theirs.items() if x["state"] not in W.OVER}
                need(still == {found["@id"]}, f"open transfers: {still}")
                if item["state"] in W.OVER:
                    need(self.receipts()["buyer"] > 0, "ended before the receipt")
                    self.note(buyersTransferEndedWithTheSpareCopy=True)

    def outsiders(self, until=None):
        """The third participant sees neither the entry nor the offer; the buyer both."""
        rev, prod, t = self.revision, self.pins["productSha256"], self.services.t
        seen = {
            who: (
                registry._lookup(t, rev, name) != [],
                offers._catalog(self.lab.t, who, rev, prod, until) is not None,
            )
            for who, name in (("buyer", registry.BUYER), ("denied", registry.DENIED))
        }
        need(seen == {"buyer": (True, True), "denied": (False, False)}, f"seen: {seen}")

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

    def sent(self):
        """What each side changed, as its front saw it."""
        return dict(sum((c.front.sent for c in self.companies), Counter()))

    def collided(self, kind):
        """Whether the buyer's connector gave up because the supplier's was busy.

        EDC answers 409 while it still holds its own lease on an item, and the sender
        takes that as final. It is no refusal, but only the text of the error says so.
        """
        items = self.items("buyer", W.PATHS[kind])
        last = max(items, key=lambda x: x["createdAt"], default={})
        ended = last.get("state") == "TERMINATED"
        return ended and "already leased" in str(last.get("errorDetail"))

    def settle(self, kind):
        """Go on until the buyer's request has either succeeded or ended."""
        for _ in range(12):
            out = self.buyer.tick()
            if out and out["outcome"] != "waiting":
                need(out["kind"] == kind, f"settle: {out}")
                return out
            self.later(61)
        need(False, f"{kind} never settled: {out}")

    def again(self, kind, because, out=None):
        """The connector ended this request. Nobody asks again until a person does."""
        out = out or self.settle(kind)
        need((out["kind"], out["outcome"]) == (kind, "rejected"), f"ended: {out}")
        self.later(LEASE)
        need(self.buyer.tick() is None, "asked again on its own")
        self.ask(kind, because)

    def ask(self, kind, because):
        """The buyer's person repeats a request."""
        b = self.buyer
        why = {"by": "lab buyer", "because": because}
        operations.retry(b.store, b.role, b.ops(kind)[-1]["id"], why, self.now())
        self.note(askedAgain=kind, because=because)

    def asked_again(self, kind):
        """How often a person asked again, whatever the reason was."""
        return sum(1 for x in self.log if x.get("askedAgain") == kind)

    def end_transfer(self):
        """End the running transfer on the supplier's connector, as its owner may."""
        t = self.lab.t
        mine = [
            x for x in self.items("supplier", W.TRANSFERS) if x["state"] not in W.OVER
        ]
        need(len(mine) == 1, f"running: {mine}")
        path = f"{W.TRANSFERS}/{mine[0]['@id']}"
        end = time.monotonic() + 30
        while transfers._m(t, "supplier", "GET", path)["state"] != "TERMINATED":
            need(time.monotonic() < end, "the transfer did not end")
            agreements.end(t, "supplier", W.TRANSFERS, mine)
            time.sleep(0.5)
        self.note(endedBySupplier=1)

    def fetch(self, token, keyring=None):
        """Ask for the file with this token, and check that the answer is it or nothing."""
        product = self.pins["productSha256"]
        proof = delivery.proof(
            keyring or self.lab.root / "keys", token, self.revision, product
        )
        code, _, got = delivery.fetch(self.lab.t, token, proof)
        need((code == 200) == (got == self.product), "wrong bytes")
        need(code == 200 or self.product not in got, "wrapped product")
        return code

    def address(self, item):
        path = f"/v3/edrs/{item}/dataaddress"
        return transfers._m(self.lab.t, "buyer", "GET", path)["authorization"]

    def fresh_transfer(self):
        """What a buyer gets who asks again under the agreement it already has.

        A finished agreement cannot be ended, so its connector may still ask.
        """
        t, path = self.lab.t, W.TRANSFERS
        agreement = [o["result"] for o in self.buyer.ops("negotiate")][-1]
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
        code = self.fetch(self.address(made["@id"])) if state == "STARTED" else None
        out = {"transfer": state, "http": code}
        self.note(freshTransfer=out)
        return out

    def shut(self):
        """Whether the supplier's side alone lets nobody reach this revision."""
        rev, prod, t = self.revision, self.pins["productSha256"], self.lab.t
        spec = offers.specifications(rev, prod)["contractdefinitions"]
        ended = all(x["state"] in W.OVER for x in self.items("supplier", W.TRANSFERS))
        return (
            ended
            and (self.lab.root / "files" / rev / delivery.TOMB).exists()
            and offers._catalog(t, "buyer", rev, prod) is None
            and not offers.read(t, "contractdefinitions", spec)
            and not self.listed()
        )

    def tidy(self):
        """Whether the buyer's connector keeps nothing open about this revision."""
        ended = all(x["state"] in W.OVER for x in self.items("buyer", W.TRANSFERS))
        return ended and not self.items("buyer", "/v3/edrs")

    def receipts(self):
        """Receipts about this revision. Both sides hold the same accepted ones."""
        out = {c.role: c.ledger.about(self.revision) for c in self.companies}
        for company in self.companies:
            for step in company.ops("inspect"):
                if (r := step["result"]) is None:
                    continue
                raw = company.ledger.get(r["receiptId"])
                need(raw is not None and raw in out["supplier"], "receipt lost")
                need(raw in out["buyer"], "receipt lost")
                need(sha(raw) == r["receiptSha256"], "receipt changed")
                need(company.ledger.marked(r["receiptId"]), "receipt not accepted")
        return {role: len(found) for role, found in out.items()}

    def summary(self):
        log, self.log = self.log, []
        return {
            "states": {c.role: c.states() for c in self.companies},
            "sent": {c.role: dict(c.front.sent) for c in self.companies},
            "remote": self.remote(),
            "receipts": self.receipts(),
            "log": log,
        }

    # --- the lab's own machinery ---

    def restart(self, *roles, how="restart"):
        """Start connectors again. `kill` gives them no time to write anything down."""
        for role in roles:
            runtime.docker([how, self.lab._owned[role]])
        if how == "kill":
            for role in roles:
                runtime.docker(["start", self.lab._owned[role]])
        self.lab.ready()
        again = preflight.verify(self.lab.t, fresh=False)
        need(again.get("ok") is True, f"restart of {roles}")

    def separate(self):
        """Try from inside each company what it must not reach."""
        out, dock = {}, os.path.realpath(Path.home() / ".docker/run/docker.sock")
        paths = {
            "supplier": [("GET", "/supplier:8185/public")],
            "buyer": [
                ("GET", "/basyx:8081/shells"),
                ("POST", "/dtr:8080/api/v3/shell-descriptors"),
                ("DELETE", "/dtr:8080/api/v3/shell-descriptors/eA"),
            ],
        }
        for c in self.companies:
            # All of it is there and answers whoever may ask: the bench itself.
            runtime.docker(["exec", self.lab.prefix + "-bridge", "true"])
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(dock)
            socket.create_connection(("127.0.0.1", c.other.front.port), 3).close()
            for folder in (c.other.root, self.lab.root / "keys"):
                need(os.listdir(folder) != [], f"{folder} is empty")
            before = len(c.front.refused)
            got = c.tick(
                act="probe",
                process=os.getpid(),
                front=c.front.url,
                docker=dock,
                bridge=self.lab.prefix + "-bridge",
                other=str(c.other.root),
                otherSide=c.other.role,
                otherPort=c.other.front.port,
                labKeys=str(self.lab.root / "keys"),
                paths=paths[c.role],
            )
            reached = {name for name, x in got.items() if x["reached"]}
            need(reached == {"own store", "own connector"}, f"{c.role}: {got}")
            open_ = [n for n, x in got.items() if not (x["reached"] or x["forbidden"])]
            need(not open_, f"{c.role}: refused for another reason: {got}")
            need(len(c.front.refused) == before + 1 + len(paths[c.role]), "front")
            out[c.role] = {n: x["said"] for n, x in got.items() if not x["reached"]}
        return out


def bench(plan, kit, databases=False, behind=PAST):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        with ThreadPoolExecutor(1) as pool:
            storage = Storage(tmp / "storage")
            lab = runtime.Lab(tmp / "run", databases=databases)
            later = pool.submit(storage.__enter__)
            try:
                with lab:
                    need(preflight.verify(lab.t).get("ok") is True, "preflight")
                    later.result()
                    with Bench(tmp, storage, lab, kit, behind) as b:
                        try:
                            got = plan(b)
                            need(len(b.tokens) > 0, "no token was ever seen")
                        except BaseException:
                            b.tell()
                            raise
                        refused = {c.role: c.front.refused for c in b.companies}
                        return got | {"refusedByTheFront": refused}
            finally:
                later.exception()  # wait for a start that is still running
                storage.close()


def sources(*more):
    """Digests of the code this evidence is about."""
    files = [
        *(p for p in HERE.glob("*.py") if not p.name.startswith("test_")),
        *(HERE / "inspection").glob("*.py"),
        *(HERE / "connector/src/main/java/lab/exchange").glob("*.java"),
        *Path(operations.__file__).parent.glob("*.py"),
        *more,
    ]
    root = HERE.parents[1]
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(files)
    }
