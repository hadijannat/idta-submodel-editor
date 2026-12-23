# SPDX-License-Identifier: MPL-2.0
"""Drive whole exchanges with real workers, real services and real crashes.

Usage: python qualify_durable.py --kit KIT [--output FILE] [--only PLAN] [--database DIR]

Supplier and buyer have workers, stores, keys and connectors of their own. Each worker
is its own process and cannot reach the other company: see `bench`. Each plan has its own
isolated lab. They run one after the other unless `--at-once` allows more:

- `crashes`: a worker is killed with SIGKILL, or loses a reply, at each point where a
  step could be repeated or lost, on both sides. The supplier withdraws while no worker
  of the buyer runs. Then a request is prepared but never sent.
- `lifetimes`: connectors without a database. One lease expires in real time, workers
  race for each step, the supplier ends a transfer, and each connector loses its records
  alone and then both together.
- `silences`: the supplier's connector stops answering during a negotiation and during a
  transfer.
- `restarts`: connectors with a database and the installed worker, in real time. Every
  connector is killed at the worst moments, and so are the workers. The contract goes on.
  Then an older copy of a connector's database is put back, and its worker stops.
- `rotation`: connectors with a database. While a contract is open, the registry gets a
  new database password and both companies get new signing, transfer and management keys.
  The old ones are refused, and the exchange is finished under the same contract.
- `revisions`: a second revision replaces the first and is itself replaced, with
  workers killed during it. Then every service and connector restarts.
- `database`: each company keeps its records in a PostgreSQL database of its own, whose
  processes are killed and whose passwords are changed while workers run. Then both are
  lost and older backups restored. It runs only with `--database`, the folder that
  `interop/postgres/up.py` fills.

Apart from `restarts` and that one lease, waiting is simulated: workers get a clock that
starts in the past and is moved forward.
"""

import argparse
import base64
import json
import os
import secrets
import shutil
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import jwt

import keys
import preflight
import repository
import runtime
import worker as W
from app.services.exchange import backup, operations, postgres
from bench import COLLISION, LEASE, SIDES, bench, need, sources
from qualify_receipt import supplier_forbidden
from transport import Transport, TransportError

# Long enough for the buyer's connector to send its request again. The supplier then has
# several copies to answer. What comes of that differs from run to run: the request may
# succeed or end, and the supplier may start more than one item for it.
SILENCE = 75
SHORT = 70  # a lease that really runs out: just above the worker's margin

ONCE = {
    "supplier": dict.fromkeys(("upload", "register", "publish"), 1),
    "buyer": dict.fromkeys(("negotiate", "transfer"), 1),
}


def once(b, more=None):
    """Every change was sent once, apart from what a person asked for again."""
    for role, wanted in ONCE.items():
        want = {k: n + b.asked_again(k) for k, n in wanted.items()} | (more or {})
        got = {k: dict(b.sent()).get(k, 0) for k in want}
        need(got == want, f"{role} sent {got} and not {want}")


def crashes(b):
    s, y, out = b.supplier, b.buyer, {"separation": b.separate()}
    b.begin("one-json")
    s.step("store", "kill reply POST .*/upload$")
    s.step("discover", "kill reply POST .*/shell-descriptors$")
    s.step("offer", "kill reply POST .*/v3/contractdefinitions$")
    b.outsiders()
    b.obtain()
    for kind in ("store", "discover", "offer"):
        y.step(kind, "kill call finish")
    y.step(
        "negotiate",
        "kill reply POST .*/v3/contractnegotiations$",
        "kill call bind",
        "kill call finish",
    )
    s.step("negotiate", "kill call observe", "kill call finish")
    y.step("transfer", "drop reply POST .*/v3/transferprocesses$")
    s.step("transfer", "kill call observe", "kill call finish")
    y.step("receive", "kill reply GET .*:8185/")
    need(b.shut() is False, "the offer should be live")
    for fault in ("kill call sign", "kill call deliver"):
        need(y.tick(fault=fault) == "killed", fault)
        b.note(side="buyer", step="inspect", fault=fault)
        b.later(LEASE)
    held = y.tick()
    need(held and held.get("reason") == "receipt-held", f"not accepted yet: {held}")
    b.later(61)
    s.step("receive", "kill call finish")
    s.step("inspect", "kill call accept")
    y.step("inspect")
    b.paired()
    b.outsiders()
    token = b.address(y.ops("transfer")[-1]["remote"])
    need(b.fetch(token) == 200, "the open contract gives no file")

    # No process of the buyer runs. The supplier closes every way on its own.
    s.withdraw()
    s.step(
        "withdraw",
        "kill reply DELETE .*/v3/contractdefinitions/",
        "kill reply POST .*/terminate$",
    )
    need(b.shut(), "still reachable after withdrawal")
    need(b.fetch(token) == 403, "a token from before still opens the file")
    need("withdraw" not in y.states(), "the buyer took part")
    y.withdraw()
    y.step("withdraw")
    need(b.tidy(), "the buyer's connector keeps something open")
    need((s.tick(), y.tick()) == (None, None), "work left over")
    once(b, {"unpublish": 1, "unregister": 1})
    out["every step"] = got = b.summary()
    need(set(got["remote"].values()) == {1}, f"objects: {got['remote']}")
    need(got["receipts"] == {"supplier": 1, "buyer": 1}, "receipts")

    # A request that was prepared but never sent. This package has the identifiers of
    # the last one, so it is approved as its replacement.
    first = b.revision
    b.begin("five-json", first)
    for kind in ("store", "discover", "offer"):
        s.step(kind)
    b.obtain(first)
    for kind in ("store", "discover", "offer"):
        y.step(kind)
    need(y.tick(fault="kill call prepare") == "killed", "prepare")
    b.later(LEASE)
    seen = [y.tick()]
    need(seen[0]["reason"] == "outcome-unknown", f"unsent: {seen}")
    need(b.sent().get("negotiate") is None, "sent again")
    s.withdraw()
    s.step("withdraw")
    need(b.shut(), "unsent: still reachable")
    y.withdraw()
    for _ in range(6):
        b.later(301)
        seen.append(y.tick())
        if y.state("withdraw") == "confirmed":
            break
    kept = "kind", "outcome", "reason"
    b.log = [{k: x[k] for k in kept if k in x} for x in seen if x]
    out["never sent"] = got = b.summary()
    need(got["states"]["buyer"]["negotiate"] == ["conflict"], f"unsent: {got}")
    need(got["states"]["buyer"]["withdraw"] == ["confirmed"], f"unsent: {got}")
    need(set(got["remote"].values()) == {0}, "unsent: objects")
    return out


def lifetimes(b):
    s, y = b.supplier, b.buyer
    b.begin("one-json")
    s.step("store")

    # A worker dies while it holds a lease. Nothing but real time frees the step.
    started = time.monotonic()
    kill = "kill reply POST .*/shell-descriptors$"
    need(s.tick(fault=kill, ttl={"discover": SHORT}) == "killed", "lease holder")
    tries = 0
    while (out := s.tick()) is None:
        tries += 1
        time.sleep(3)
    waited = time.monotonic() - started
    need(out["kind"] == "discover" and waited >= SHORT, f"lease: {waited}")
    b.note(realLeaseSeconds=round(waited), refusedMeanwhile=tries)

    b.deal("negotiate")
    first = b.remote()
    need(set(first.values()) == {0, 1}, f"first lifetime: {first}")

    # Only the supplier's connector loses its records. The buyer keeps its contract.
    b.restart("supplier")
    need(s.tick()["reason"] == "not-adopted", "worked against an unknown connector")
    lost = s.adopt()
    need(lost == {"adopted": []}, f"completed work given up: {lost}")
    b.submit()
    b.together("offer", sides=("supplier",))
    need(y.state("negotiate") == "confirmed", "the buyer's record changed")
    out = b.settle("transfer")
    need(out["outcome"] == "rejected", f"a contract the supplier forgot: {out}")
    b.later(LEASE)
    need(y.tick() is None, "asked again on its own")
    b.ask("negotiate", "the supplier's connector lost its records")
    b.together("negotiate")
    b.note(supplierLostItsRecords=True)

    # The supplier ends a transfer that has begun.
    need(y.tick(fault="kill call bind") == "killed", "transfer bound")
    b.end_transfer()
    b.later(LEASE)
    b.again("transfer", "the supplier ended it")
    b.together("inspect")
    b.paired()
    second = b.remote()
    need(b.receipts() == {"supplier": 1, "buyer": 1}, "receipts")

    # Only the buyer's connector loses its records, after everything was done.
    b.restart("buyer")
    need(y.tick()["reason"] == "not-adopted", "worked against an unknown connector")
    need(y.adopt() == {"adopted": []}, "completed work given up")
    need(s.tick() is None, "the supplier noticed something")
    b.obtain()
    need(y.tick(fault="kill call finish") == "killed", "third exchange begun")
    b.later(LEASE)
    b.together("receive", sides=("buyer",))
    need(y.tick()["reason"] == "receipt-held", "a receipt nobody has compared")
    # No step of the supplier waits for it: its own exchange is complete. Its worker
    # finds the receipt, ends the former transfer first and then accepts it.
    looks, end = 0, time.monotonic() + 60
    while s.ledger.waiting():
        need(s.tick() is None and time.monotonic() < end, "the second receipt")
        looks += 1
        time.sleep(1)
    b.later(LEASE)
    b.together("inspect", sides=("buyer",))
    b.paired()
    b.note(buyerLostItsRecords=True, supplierLooks=looks)

    # Both at once, and a person decides again on each side.
    b.restart(*SIDES)
    for c in (s, y):
        need(c.adopt() == {"adopted": []}, "completed work given up")
    need(set(b.remote().values()) == {0}, "state survived the restart")
    b.submit()
    b.deal("inspect")
    b.outsiders()
    third = b.remote()
    need(set(third.values()) == {1}, f"last lifetime: {third}")

    # Only the supplier restarts. The buyer's connector still shows the transfer.
    b.restart("supplier")
    left = b.remote()
    need((left["supplier transfer"], left["buyer transfer"]) == (0, 1), "one side")
    for c in (s, y):
        c.withdraw()
    b.together("withdraw")
    need(b.shut() and b.tidy(), "still reachable after withdrawal")
    b.note(withdrawnAfterOneSidedRestart=left)
    races = [x["successful"] for x in b.log if "race" in x]
    need(max(races) > 2, "no two workers of one side ever shared the work")
    asked = {k: b.asked_again(k) for k in ("negotiate", "transfer")}
    got = b.summary() | {"remoteBefore": [first, second, third]}
    need(got["receipts"] == {"supplier": 3, "buyer": 3}, f"receipts {got['receipts']}")
    sent = b.sent()
    # Stored and registered once: neither service was restarted.
    need((sent["upload"], sent["register"]) == (1, 1), "stored twice")
    # One request per decision, and one for each time a person asked again. The one that
    # the supplier had forgotten was asked for as well.
    need(sent["negotiate"] == 3 + asked["negotiate"], f"sent: {sent} {asked}")
    need(sent["transfer"] == 4 + asked["transfer"], f"sent: {sent} {asked}")
    return got


def silences(b):
    s, y = b.supplier, b.buyer
    connector = b.lab._owned["supplier"]
    b.begin("one-json")
    b.deal("offer")
    for kind in ("negotiate", "transfer"):
        runtime.docker(["pause", connector])
        since = time.monotonic()
        try:
            silent = y.tick()
            time.sleep(max(0, SILENCE - (time.monotonic() - since)))
        finally:
            runtime.docker(["unpause", connector])
        went = silent["kind"], silent["outcome"]
        need(went == (kind, "waiting"), f"silent supplier: {silent}")
        path = W.PATHS[kind]
        time.sleep(5)  # let the supplier work through what it received
        found = sorted(x["state"] for x in b.items("supplier", path))
        b.later(LEASE)
        out = b.settle(kind)
        need(out["outcome"] in ("rejected", "confirmed"), f"silence: {out}")
        b.note(silence=kind, supplierItems=found, outcome=out["outcome"])
        if out["outcome"] == "rejected":
            b.again(kind, "the supplier did not answer", out)
            y.step(kind)
        s.step(kind)
        b.note(spare=b.spares(path))
    b.together("inspect")
    # Whatever happened, one transfer is in use, and every other supplier item is over.
    # A finished agreement cannot be ended.
    b.paired()
    need(set(b.spares(W.NEGOTIATIONS)) <= set(W.OVER), "an open copy")
    need(b.receipts() == {"supplier": 1, "buyer": 1}, "receipts")
    s.withdraw()
    b.together("withdraw", sides=("supplier",))
    need(b.shut(), "still reachable after withdrawal")
    y.withdraw()
    b.together("withdraw", sides=("buyer",))
    need(b.tidy(), "the buyer's connector keeps something open")
    once(b)
    return b.summary()


def restarts(b):
    """The installed workers go on by themselves, whatever is restarted under them."""
    s, y = b.supplier, b.buyer
    b.shut_desk()  # the running supplier opens its own
    marks = {c.role: c.life() for c in b.companies}
    b.begin("one-json")
    for c in b.companies:
        c.start()

    def settled(kind, attempts=1):
        """Confirmed on the buyer's side, however often a person had to ask."""
        end = time.monotonic() + 600
        while True:
            now = y.states().get(kind, [])
            if len(now) >= attempts and now[-1] == "confirmed":
                return
            if now and now[-1] == "rejected":
                b.ask(kind, "ended by the restart")
            need(y.process.poll() is None, "the buyer's worker ended")
            need(time.monotonic() < end, f"{kind}: {now} {y.heard(y.process)[-900:]}")
            time.sleep(0.5)

    s.wait("offer")
    code, said = s.command("check")
    need((code, said["problems"]) == (0, []), f"check: {said}")
    before = older(b, "supplier")
    b.restart("supplier", how="kill")
    b.outsiders()

    # Right after the buyer's connector took the request, the supplier's is killed.
    y.front.once(
        "POST .*/v3/contractnegotiations$", lambda: b.restart("supplier", how="kill")
    )
    code, said = y.command("look", b.shell)
    need(said["offer"]["revision"] == b.revision, f"on offer: {said}")
    order = y.root / "order.json"
    order.write_bytes(b.order)
    code, said = y.command(
        *("obtain", b.shell, "--revision", b.revision),
        *("--order", str(order), "--by", "lab buyer"),
    )
    need(code == 0, f"obtain: {said}")
    settled("negotiate")
    b.note(killedDuring="negotiation", states=y.states()["negotiate"])

    # Both connectors are killed with a finished contract, and both workers as well.
    s.wait("negotiate")
    contract = y.ops("negotiate")[-1]["result"]["agreementId"]
    for c in b.companies:
        c.stop(signal.SIGKILL)
    b.restart(*SIDES, how="kill")
    # The buyer's is killed again right after it took the request for the file, and both
    # right before the download.
    y.front.once(
        "POST .*/v3/transferprocesses$", lambda: b.restart("buyer", how="kill")
    )
    y.front.once("GET .*:8185/", lambda: b.restart(*SIDES, how="kill"), before=True)
    for c in b.companies:
        c.start()
    settled("transfer")
    b.note(killedDuring="transfer", states=y.states()["transfer"])
    y.wait("inspect", seconds=900)
    s.wait("inspect", seconds=120)
    need(b.receipts() == {"supplier": 1, "buyer": 1}, "receipts")
    used = {c.ops("negotiate")[-1]["result"]["agreementId"] for c in b.companies}
    need(used == {contract}, "another contract")
    need({c.role: c.life() for c in b.companies} == marks, "another lifetime")
    b.paired()
    b.outsiders()
    once(b)
    rest = resting(b)
    b.note(finishedUnder="the same contract", askedAgain=b.asked_again("transfer"))

    # The buyer's worker is stopped. The supplier's alone closes every way.
    y.stop()
    token = b.address(y.ops("transfer")[-1]["remote"])
    need(b.fetch(token) == 200, "the open contract gives no file")
    s.withdraw()
    s.wait("withdraw", seconds=400)
    need(b.shut() and b.fetch(token) == 403, "still reachable")
    b.restart("supplier", how="kill")
    need(b.shut() and b.fetch(token) == 403, "a restart opened it again")
    s.stop()

    # An older copy of the supplier's database is put back: it offers what is withdrawn.
    # The file stays closed, and the worker does nothing until a person has decided.
    restore(b, "supplier", before)
    need(s.life() == marks["supplier"], "the copy has another lifetime")
    need(b.fetch(token) == 403, "the older database opened the file")
    out = s.tick()
    need(bool(out) and out["reason"] == "connector", f"older database: {out}")
    b.note(olderDatabase=out["error"])
    # The way out: an empty database, and a person registers it.
    restore(b, "supplier", None)
    need(s.tick()["reason"] == "not-adopted", "an empty database")
    need(s.adopt() == {"adopted": []} and s.tick() is None, "not usable again")
    need(b.shut(), "open again")

    y.start()
    code, said = y.command("give-up", b.revision, "--by", "lab buyer")
    need(code == 0, f"give up: {said}")
    y.wait("withdraw", seconds=400)
    y.stop()
    need(b.tidy(), "the buyer's connector keeps something open")
    b.receive()
    return b.summary() | {"tokensRestIn": rest}


def dump(b, role):
    args = "pg_dump", "-U", "edc", "-d", "edc", "--clean", "--if-exists"
    return b.lab.exec(f"db-{role}", *args)


def older(b, role):
    """A copy of one connector's database as it is now."""
    raw = dump(b, role)
    need(b"studio-lifetime" in raw, "an empty copy")
    return raw


def restore(b, role, raw):
    """Put a former copy in place of a connector's database, or an empty one."""
    if raw is None:
        raw = b"DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
    runtime.docker(["stop", b.lab._owned[role]])
    args = "psql", "-q", "-v", "ON_ERROR_STOP=1", "-U", "edc", "-d", "edc"
    b.lab.exec(f"db-{role}", *args, data=raw)
    runtime.docker(["start", b.lab._owned[role]])
    b.lab.ready()
    need(preflight.verify(b.lab.t, fresh=False).get("ok") is True, "restored connector")


def resting(b):
    """Where the lab's connectors keep access tokens. A worker keeps none."""
    out = {}
    for role in SIDES:
        state = b.lab.root / f"state-{role}"
        places = {
            "database": dump(b, role),
            "vault": b"".join(p.read_bytes() for p in state.iterdir()),
        }
        coded = {base64.b64encode(t)[: len(t) // 2] for t in b.tokens}
        for name, raw in places.items():
            plain = any(t in raw for t in b.tokens)
            words = (
                [base64.b64decode(w) for w in raw.split()] if name == "vault" else []
            )
            inside = any(t in w for w in words for t in b.tokens)
            out[f"{role} {name}"] = plain or inside or any(c in raw for c in coded)
    need(not out["supplier vault"], f"tokens: {out}")
    return out


def rotation(b):
    """New keys and a new password while a contract is open and the file not yet sent."""
    s, y, t, root = b.supplier, b.buyer, b.lab.t, b.lab.root / "keys"
    b.begin("one-json")
    s.step("store")

    def between():
        out = s.tick()
        need((out["kind"], out["outcome"]) == ("discover", "waiting"), f"{out}")
        log = subprocess.run(
            ["docker", "logs", b.services._owned["postgres"]],
            capture_output=True,
            timeout=30,
        ).stderr
        refused = b'password authentication failed for user "registry"' in log
        need(refused, "the registry was not refused")
        b.note(registryWithOldPassword=out["reason"])
        b.later(LEASE)

    b.services.renew_registry_password(between)
    s.step("discover")
    b.deal("transfer")
    # Once more, now that there is an entry and a contract.
    b.services.renew_registry_password(lambda: None)
    need(b.listed(), "the registry lost the entry")

    old = b.tmp / "old-keys"
    for role in SIDES:
        shutil.copytree(root / role, old / role)
    before = Transport(t._container, old)
    marks = {c.role: c.life() for c in b.companies}
    contract = y.ops("negotiate")[-1]["result"]["agreementId"]
    for role in SIDES:
        keys.renew(root, role)
    b.forbidden |= set(supplier_forbidden(b.lab.root))
    for c in b.companies:
        c.keys()
        c.settle_down()
    b.shut_desk()
    b.receive()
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
    b.restart("supplier", "denied")
    path = "/v3/assets/request"
    for role in SIDES:
        try:
            before.management(role, "POST", path, preflight.QUERY)
        except TransportError as exc:
            need(str(exc).endswith(("HTTP 401", "HTTP 403")), f"old key: {exc}")
        else:
            need(False, f"{role} still accepts its old management key")
    need({c.role: c.life() for c in b.companies} == marks, "another lifetime")
    b.note(buyerWithUnknownKey=refused, contractKept=True)

    # The token was signed with the old key. The contract still stands, so a person asks
    # for the file once more under it.
    out = b.settle("receive")
    need(out["outcome"] == "rejected", f"a token signed with the old key: {out}")
    b.later(LEASE)
    need(y.tick() is None, "asked again on its own")
    b.ask("transfer", "new keys")
    b.together("transfer")
    token = b.address(y.ops("transfer")[-1]["remote"])

    def signed(keyring):
        return jwt.encode(
            jwt.decode(token, options={"verify_signature": False}),
            (keyring / "supplier/transfer-key.pem").read_bytes(),
            algorithm="RS256",
            headers=jwt.get_unverified_header(token),
        )

    got = {
        "old signing key": b.fetch(token, old),
        "old transfer key": b.fetch(signed(old)),
        "new keys": b.fetch(signed(root)),
    }
    wanted = {"old signing key": 403, "old transfer key": 403, "new keys": 200}
    need(got == wanted, f"download: {got}")
    b.note(download=got)
    b.together("inspect")
    b.paired()
    used = {c.ops("negotiate")[-1]["result"]["agreementId"] for c in b.companies}
    need(used == {contract}, "another contract")
    for c in b.companies:
        c.withdraw()
    b.together("withdraw")
    need(b.shut() and b.tidy(), "still reachable after withdrawal")
    once(b)
    got = b.summary()
    need(got["receipts"] == {"supplier": 1, "buyer": 1}, "receipts")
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
    s, y = b.supplier, b.buyer
    b.begin("one-json")
    one, first = b.product, b.revision
    two = changed(one, b.order, "52070")
    approved = s.ops()[0]["intent"]["approval"]
    b.deal("transfer")

    # The second revision is approved while the first contract is being fulfilled.
    second = b.use(two)
    need(second != first, "same revision")
    b.submit(b.approve(first))
    s.killed("kill reply DELETE .*:8081/(shells|submodels)/")
    s.killed("kill reply POST .*/upload$")
    s.killed("kill reply PUT .*/shell-descriptors/")
    b.drain()
    b.obtain(first)
    b.drain()
    need(b.shared() == (True, True), "the second revision is not in place")
    need(b.shut() is False, "the second offer should be live")
    b.outsiders()
    need(b.receipts() == {"supplier": 1, "buyer": 1}, "second receipt")
    b.use(one)
    need(b.shared() == (False, False), "the first revision is still in place")
    need(b.receipts() == {"supplier": 1, "buyer": 1}, "first receipt")
    need(b.remote()["buyer transfer"] == 1, "the first contract was cut off")
    # The agreement was not ended by the replacement. It still gives its bytes.
    need(b.fresh_transfer()["http"] == 200, "the first agreement was cut off")
    history = operations.history(s.store, s.role, first)
    b.refused(approved, "out of date")
    b.use(changed(one, b.order, "10115"))
    b.refused(b.approve(first), "out of date")
    need(operations.history(s.store, s.role, first) == history, "history changed")

    # Back to the first one. Its offer still stands, so it is not made again.
    b.use(one)
    back = b.approve(second)
    b.submit(back)
    done = b.drain()
    need(done[:2] == ["supplier store", "supplier discover"], f"more: {done}")
    need("supplier offer" not in done, f"offered again: {done}")
    need(b.shared() == (True, True), "the first revision is not back")
    b.use(two)
    need(b.shared() == (False, False), "the second revision is still in place")

    # Withdrawing the second one must not touch what now belongs to the first.
    s.withdraw()
    need(b.drain() == ["supplier withdraw"], "withdrawal")
    need(b.shut(), "the second revision is still reachable")
    late = b.fresh_transfer()
    need(late["http"] != 200, f"late: {late}")
    y.withdraw()
    need(b.drain() == ["buyer withdraw"], "the buyer's side")
    need(b.tidy(), "the buyer's connector keeps something open")
    b.use(one)
    need(b.shared() == (True, True), "the withdrawal removed the first revision")
    need(b.shut() is False, "the withdrawal closed the first offer")

    for role in ("mongo", "basyx", "postgres", "dtr"):
        b.services.restart(role)
    need(b.shared() == (True, True), "the services lost the product")
    b.note(servicesRestarted=4)

    # Both connectors lose everything. The last decision goes on without a new one.
    b.restart(*SIDES)
    need(set(b.remote().values()) == {0}, "state survived the restart")
    for c in b.companies:
        need(c.adopt() == {"adopted": []}, "completed work given up")
    b.refused(approved, "out of date")
    b.submit(back)
    b.drain()
    b.obtain(second)
    b.drain()
    need(b.shared() == (True, True) and b.shut() is False, "not live again")
    need(b.receipts() == {"supplier": 2, "buyer": 2}, "receipts")
    b.use(two)
    need(b.shut(), "the withdrawn revision came back")
    b.refused(b.approve(first), "withdrawn")
    got = {"second": {c.role: c.states() for c in b.companies}}
    got["second receipts"] = b.receipts()
    b.use(one)
    got["first"] = {c.role: c.states() for c in b.companies}
    got |= {"first receipts": b.receipts(), "sent": b.sent(), "log": b.log}
    sent, asked = b.sent(), {k: b.asked_again(k) for k in ("negotiate", "transfer")}
    need((sent["upload"], sent["register"]) == (3, 1), f"stored: {sent}")
    need(sent["publish"] == 3, f"offers: {sent}")
    for kind, more in asked.items():
        need(sent[kind] == 3 + more, f"contracts: {sent} {asked}")
    return got


def database(b):
    """Both companies keep their records in PostgreSQL, each in its own database."""
    folder, s, y = DATABASE, b.supplier, b.buyer
    admin = folder / "admin.json"
    container = (folder / "container").read_text()
    places, tag = {}, secrets.token_hex(4)

    def owner(*statements, at=admin):
        raw = postgres._open(at)
        raw.autocommit = True
        for text in statements:
            raw.cursor().execute(text)
        raw.close()

    def written(path, given):
        fd = os.open(path.parent / ".new", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(given, f)
        os.replace(path.parent / ".new", path)

    def crash(c):
        """The server loses all its processes and recovers from its log."""
        runtime.docker(["exec", container, "pkill", "-9", "-f", "checkpointer"])

    def rotate(c):
        """For two seconds the workers hold a password that is no longer valid."""
        new, name = secrets.token_hex(24), f"{c.role}_{tag}"
        owner(
            f"ALTER ROLE {name} PASSWORD '{new}'",
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            f" WHERE usename = '{name}'",
        )
        time.sleep(2)
        written(c.database, postgres.settings(c.database) | {"password": new})

    def through(c, until, harm):
        """Workers go on while the database fails, until this step is confirmed."""
        struck, seen = 0, []
        for n in range(30):
            if c.state(until) == "confirmed":
                break
            p = c.spawn()
            time.sleep(1 + n % 6 * 0.4)
            if p.poll() is None and struck < 6:
                harm(c)
                struck += 1
            out = c.result(p)[0]
            seen.append((out or {}).get("reason") or (out or {}).get("outcome"))
            if out and out.get("reason") == "ended" and b.collided(out["kind"]):
                b.again(out["kind"], COLLISION)
            b.later(LEASE)
        need(c.state(until) == "confirmed", f"{until} through {harm}: {seen}")
        need(struck > 0, "nothing happened to the database")
        b.note(side=c.role, until=until, came=seen, **{harm.__name__: struck})

    def tables(c):
        """An empty database of its own, and a role that can use nothing else."""
        name, where = f"{c.role}_{tag}", postgres.settings(admin)
        (c.root / "database").mkdir(mode=0o700, exist_ok=True)
        owner(f"CREATE DATABASE {name}", f"REVOKE ALL ON DATABASE {name} FROM PUBLIC")
        places[c.role] = own = folder / f"{name}.json"
        written(own, where | {"database": name})
        need(postgres.prepare(own, "exchange", name) == "created", "tables")
        owner(f"GRANT CONNECT ON DATABASE {name} TO {name}")

    try:
        for c in b.companies:
            word, name = secrets.token_hex(24), f"{c.role}_{tag}"
            owner(f"CREATE ROLE {name} LOGIN PASSWORD '{word}'")
            tables(c)
            given = postgres.settings(admin)
            given |= {"database": name, "user": name, "password": word}
            written(c.root / "database/service.json", given)
            c.open(c.root / "store-in-postgres", c.root / "database/service.json")
            need(c.adopt() == {"adopted": []}, "first start")
        # With its own name, neither company gets into the other's database.
        for c in b.companies:
            given = postgres.settings(c.database) | {
                "database": f"{c.other.role}_{tag}"
            }
            written(folder / f"cross-{tag}.json", given)
            try:
                postgres._open(folder / f"cross-{tag}.json")
            except Exception as exc:
                b.note(side=c.role, otherDatabase=str(exc)[:120])
            else:
                need(False, f"{c.role} opens the other database")
            (folder / f"cross-{tag}.json").unlink()

        b.begin("one-json")
        approval = s.ops()[0]["intent"]["approval"]
        through(s, "offer", crash)
        b.obtain()
        through(y, "negotiate", rotate)
        through(s, "negotiate", rotate)
        saved = {}
        for c in b.companies:  # a backup does not wait for the workers
            running = c.spawn()
            saved[c.role] = backup.save(
                c.folder, b.tmp / f"backup-{c.role}", c.database
            )
            c.result(running)
        b.later(LEASE)
        b.together("inspect")
        need(b.receipts() == {"supplier": 1, "buyer": 1}, "receipts")
        once(b)

        # Databases and files are gone. The backups know no transfer yet.
        for c in b.companies:
            name = f"{c.role}_{tag}"
            owner(f"DROP DATABASE {name} WITH (FORCE)")
            tables(c)
            restored = c.root / "restored"
            restored.mkdir(mode=0o700)
            place = places[c.role]
            got = backup.restore(b.tmp / f"backup-{c.role}", restored, place)
            need(got == saved[c.role], "restored")
            c.open(restored, c.database)
            need("inspect" not in c.states(), "the backup is not older")
        b.restart(*SIDES)
        for c in b.companies:
            need("adopted" in c.adopt(), "new lifetime refused")
        b.submit(approval)
        b.deal("inspect")
        need(b.receipts() == {"supplier": 2, "buyer": 2}, "receipts")
        for c in b.companies:
            c.withdraw()
        b.together("withdraw")
        need(b.shut() and b.tidy(), "still reachable after withdrawal")
        return b.summary() | {"backups": saved}
    finally:
        for c in b.companies:
            name = f"{c.role}_{tag}"
            owner(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
            owner(f"DROP ROLE IF EXISTS {name}")
            (folder / f"{name}.json").unlink(missing_ok=True)


DATABASE = None
PLANS = {
    p.__name__: p
    for p in (crashes, lifetimes, silences, restarts, rotation, revisions, database)
}
# Connectors with a database, and workers in real time.
MORE = {
    "restarts": {"databases": True, "behind": 0},
    "rotation": {"databases": True},
}


def main(kit, output, only=None, at_once=1):
    started = time.monotonic()
    plans = [only] if only else [n for n in PLANS if DATABASE or n != "database"]
    with ThreadPoolExecutor(at_once) as pool:
        runs = {n: pool.submit(bench, PLANS[n], kit, **MORE.get(n, {})) for n in plans}
    failed = [f"{n}: {r.exception()!r}" for n, r in runs.items() if r.exception()]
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
    p.add_argument("--kit", type=Path, required=True)
    p.add_argument("--output")
    p.add_argument("--only", choices=list(PLANS))
    p.add_argument("--database", type=Path)
    p.add_argument("--at-once", type=int, default=1, help="plans at the same time")
    a = p.parse_args()
    need(a.only != "database" or a.database is not None, "--database is required")
    DATABASE = a.database and a.database.resolve()
    main(a.kit.resolve(), a.output, a.only, a.at_once)
