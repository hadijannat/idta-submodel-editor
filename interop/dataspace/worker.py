# SPDX-License-Identifier: MPL-2.0
"""Run durable exchange operations against the lab's real services.

A worker claims one due step, does it, and records what it observed. Every step can
be repeated by another worker after a crash: it first looks at what exists remotely.
Withdrawal is applied in full on every attempt.

One worker acts for both lab participants, so it reaches both connectors. The buyer's
signing key stays in the buyer's container and its bytes and receipts are kept apart
from the supplier's.
"""

import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

import agreements  # noqa: E402
import delivery  # noqa: E402
import offers  # noqa: E402
import pull_checks  # noqa: E402
import registry  # noqa: E402
import repository  # noqa: E402
import transfers  # noqa: E402
from app.services.exchange import claims, operations  # noqa: E402
from app.services.exchange.material import Blobs  # noqa: E402
from app.services.exchange.store import (  # noqa: E402
    Conflict,
    Store,
    Unavailable,
    canonical,
    database_fault,
    sha,
)
from inspection import claims as evidence  # noqa: E402
from inspection import signature  # noqa: E402
from inspection.box import Buyer  # noqa: E402
from inspection.ledger import Ledger, deliver  # noqa: E402
from journal import Durable  # noqa: E402
from offers import OfferError, _need  # noqa: E402
from runtime import LabError  # noqa: E402
from transport import Transport, TransportError  # noqa: E402

# Lease that must remain when a request leaves: the transport gives up after 30 s, and
# clocks may differ by SKEW. A lease cannot stop a request that was already sent.
MARGIN = 30 + operations.SKEW
# A request the transport gave up on may still be running inside the bridge.
GRACE = 300
# Copies of a request may reach the supplier late. The lab's connectors refuse one that is
# older than 65 s. Two workers' clocks may differ by SKEW.
SETTLE = 65 + operations.SKEW + 25
# Longer than the default for steps that read a whole repository or run containers.
TTL = {"store": 600, "inspect": 600}

# What `offers` publishes. An approval for anything else is not carried out.
TERMS = {"provider": "supplier", "recipient": "buyer", "policy": evidence.POLICY}
UNTIL = evidence.UNTIL

NEGOTIATIONS, TRANSFERS = agreements._NEG, transfers._TP
PATHS = {"negotiate": NEGOTIATIONS, "transfer": TRANSFERS}
OVER = agreements.OVER

# Error class -> fixed reason in the store. Anything else is a defect: it propagates
# and the lease runs out.
FAILURES = {
    TransportError: "transport",
    OfferError: "connector",
    delivery.DeliveryError: "delivery",
    registry.RegistryError: "registry",
    repository.readback.ReadbackError: "repository",
    repository.interop.ResponseLimit: "repository",
    TimeoutError: "timeout",
    LabError: "container",
    evidence.Refused: "receipt-refused",
    Conflict: "store-refused",
    Unavailable: "store-busy",
    OSError: "local",  # after TimeoutError, which is one too
}


@contextmanager
def _reading(site):
    """Look into the store. One that cannot be read now is `Unavailable`."""
    try:
        with site.store.tx(False) as c:
            yield c
    except sqlite3.OperationalError as exc:
        database_fault(exc)


class Waiting(Exception):
    """The step is correct so far but cannot be completed yet."""


class Fenced(Transport):
    """A transport that sends a change only while the claim is safely held."""

    def __init__(self, inner, claim, now):
        self._container, self._keys = inner._container, inner._keys
        self._inner, self._claim, self._now = inner, claim, now
        self.unanswered = False  # a change was sent, and nobody knows if it was done

    def check(self):
        now = self._now()
        try:
            left = self._claim.read(now)["until_at"] - now
        except ValueError:
            raise TransportError("lease lost") from None
        if left <= MARGIN:
            raise TransportError("lease too short to send a request")

    def request(self, method, url, body=b"", headers=None):
        if method != "GET":  # queries sent by POST are held back too: harmless
            self.check()
        try:
            return self._inner.request(method, url, body, headers)
        except TransportError:
            self.unanswered |= method != "GET" and "/lookup/" not in url
            raise


class Confirmed(Durable):
    """The journal of a transfer that is already confirmed. It is only read."""

    def __init__(self, step, ended=()):
        self._step = step
        self.existing = None
        self.ended = frozenset(ended)

    def load(self, intent, canon):
        _need(canonical(self._step["intent"]) == canon, "intent mismatch")
        _need(self._step["state"] == "confirmed", "transfer not confirmed")
        self.intent = intent
        self.existing = {"state": "bound", "identity": self._step["remote"]}

    def prepare(self):
        raise OfferError("confirmed transfer")

    def bind(self, ident):
        raise OfferError("confirmed transfer")


@dataclass(frozen=True)
class Site:
    store: Store
    blobs: Blobs
    org: str
    recipient: str  # blob scope of the bytes the buyer received
    services: Transport  # repository and registry
    connectors: Transport
    root: Path  # delivery markers and lab keys
    buyer: Buyer
    outbox: Ledger  # buyer side
    inbox: Ledger  # supplier side
    forbidden: frozenset  # supplier key fingerprints: never a valid buyer signer
    epoch: Callable[[], str]
    now: Callable[[], int] = lambda: int(time.time())


class Work:
    """One claimed step and what it needs."""

    def __init__(self, site, claim):
        self.site, self.claim, self.now = site, claim, site.now
        self.row = claim.read(site.now())
        self.kind, self.revision = self.row["kind"], self.row["revision"]
        self.pins = operations.revision(site.store, site.org, self.revision)
        self.product = self.pins["productSha256"]
        self.services = Fenced(site.services, claim, site.now)
        self.connectors = Fenced(site.connectors, claim, site.now)

    def blob(self, name):
        return self.site.blobs.get(self.site.org, self.pins[name])

    def steps(self):
        site = self.site
        return operations.history(site.store, site.org, self.revision)["operations"]

    def transfer(self):
        """The confirmed transfer this step follows."""
        for step in self.steps():
            if (step["kind"], step["epoch"], step["state"]) == (
                "transfer",
                self.row["epoch"],
                "confirmed",
            ):
                return step
        raise OfferError("no transfer")

    def ended(self, kind):
        """Remote ids of attempts that this connector ended."""
        return {
            s["remote"]
            for s in self.steps()
            if (s["kind"], s["epoch"], s["state"])
            == (kind, self.row["epoch"], "rejected")
        }

    def descriptor(self, pins=None):
        pins = pins or self.pins
        body = self.site.blobs.get(self.site.org, pins["productSha256"])
        package = repository.readback.read_product(body, "aasx", pins["target"])
        return registry.descriptor(package.environment, pins["revision"])

    def relatives(self):
        site = self.site
        return operations.relatives(site.store, site.org, self.revision)

    def withdrawing(self):
        with _reading(self.site) as c:
            return operations.withdrawing(c, self.site.org, self.revision) is not None


@lru_cache(maxsize=256)
def _identifiers(blobs, org, digest, target):
    """What a package stores under its own identifiers. Blobs never change."""
    # ponytail: reads every other package of the organisation once per process. Keep
    # the identifiers in the store when there are hundreds.
    _, routes = repository._package(blobs.get(org, digest), target)
    return frozenset(k for k in routes if k[0] != repository.CONCEPTS)


def _until(w):
    with _reading(w.site) as c:
        return operations.access_end(c, w.site.org, w.revision)


def _open(w):
    """Refuse a step for good once the approved access is over."""
    until = _until(w)
    if until is not None and offers.ends(until) <= w.now():
        raise repository.Unfaithful("The approved access has ended.")
    return until


def _approved(w, begun=()):
    """Refuse an approval that a person gave for other participants or another policy.

    A write that has begun is finished even after the end. The former package may be gone
    already, and storing gives nobody access.
    """
    *_, newest = (s for s in w.steps() if s["kind"] == "store")
    approval = newest["intent"]["approval"]
    until = operations.end_of(approval)
    known = TERMS if until is None else {**TERMS, "policy": UNTIL, "until": until}
    # Approvals from before the Studio workflow name no terms.
    if approval.get("terms", TERMS) != known:
        raise repository.Unfaithful("The approval is for other terms.")
    return until if w.revision in begun else _open(w)


def _store(w):
    get, org = w.site.blobs.get, w.site.org
    last, begun = operations.standing(w.site.store, org, w.revision)
    _approved(w, begun)
    former = {
        p["revision"]: (get(org, p["productSha256"]), p["target"])
        for p in w.relatives()
    }

    def starting():
        w.services.check()
        w.claim.start(w.now())

    def taken():
        found = set()
        for p in operations.neighbours(w.site.store, org, w.revision):
            found |= _identifiers(w.site.blobs, org, p["productSha256"], p["target"])
        return found

    summary, _ = repository.store(
        w.services,
        w.blob("productSha256"),
        w.blob("orderSha256"),
        former=former.values(),
        shell=w.row["intent"]["approval"].get("shell"),
        standing=former[last][0] if last in former else None,
        begun=[former[r][0] if r in former else w.blob("productSha256") for r in begun],
        taken=taken,
        starting=starting,
    )
    return summary


def _discover(w):
    wanted, former = w.descriptor(), []
    for pins in w.relatives():
        try:
            former.append(w.descriptor(pins))
        except registry.RegistryError:
            pass  # without a valid entry it was never registered
    registry.register(w.services, wanted, former)
    registry.discover(w.services, wanted)
    registry.verify_denied(w.services, wanted)
    return {
        "shell": wanted["id"],
        "descriptorSha256": sha(canonical(wanted).encode()),
        "denied": True,
    }


def _offer(w):
    until = _approved(w)
    w.connectors.check()
    delivery.stage(w.site.root, w.revision, w.product, w.blob("productSha256"))
    return offers.offer(w.connectors, w.revision, w.product, until)


def _negotiate(w):
    if w.row["state"] == "requested":  # one that was sent is reconciled as ever
        _open(w)
    journal = Durable(w.claim, now=w.now, ended=w.ended("negotiate"))
    return agreements.negotiate(w.connectors, w.row["intent"]["offer"], journal=journal)


def _transfer(w):
    if w.row["state"] == "requested":
        _open(w)
    journal = Durable(w.claim, now=w.now, ended=w.ended("transfer"))
    # The access token is dropped here. The receiving step reads it again.
    return transfers.authorize(
        w.connectors, w.row["intent"]["agreement"], journal=journal
    )[0]


def _receive(w):
    _open(w)  # the supplier refuses the download from then on
    step = w.transfer()
    summary, secret = transfers.authorize(
        w.connectors,
        step["intent"]["agreement"],
        journal=Confirmed(step, w.ended("transfer")),
        reconcile_only=True,
    )
    _need(summary == step["result"], "transfer changed")
    body, facts = pull_checks.receive(
        w.connectors,
        w.site.root / "keys",
        secret,
        w.revision,
        w.product,
        w.pins["size"],
    )
    w.connectors.check()  # a worker that was replaced leaves local records alone too
    w.site.blobs.put(w.site.recipient, body)
    return dict(facts, transferId=summary["transferId"])


def _inspect(w):
    site, step = w.site, w.transfer()
    body = site.blobs.get(site.recipient, w.product)
    pins = site.buyer.candidate(body)
    evidence.require(pins == w.pins, "pins-mismatch")
    wanted = offers.specifications(w.revision, w.product, _until(w))
    policy = wanted["policydefinitions"]
    expected = evidence.evidence(
        pins,
        step["intent"]["agreement"],
        step["result"],
        {k: v for k, v in policy.items() if k != "@context"},
    )
    pem = site.buyer.public_pem
    trust = dict(trusted=site.buyer.trusted, forbidden=set(site.forbidden))
    op = evidence.digest(expected)
    raw = site.inbox.find(op)
    if raw is None:
        # The supplier has nothing, so an expired receipt of ours may be replaced.
        raw = site.outbox.find(op)
        if raw is None or _body(raw)["expiresAt"] <= time.time():
            envelope = site.buyer.inspect(body, expected)["envelope"]
            raw = evidence.canonical(envelope)
        w.connectors.check()
        # The buyer signs by the real clock, whatever clock the leases use.
        now = int(time.time())
        rid = site.outbox.put(raw, expected, pem, **trust, now=now, renew=True)
        deliver(site.outbox, site.inbox, rid, expected, pem, **trust, now=now)
        raw = site.inbox.find(op)
    # Accepted while fresh: check it as of then, however long ago that was.
    issued = _body(raw)["issuedAt"]
    receipt = signature.verify(raw, expected, pem, **trust, now=issued)
    if not site.outbox.marked(receipt["receiptId"]):
        w.connectors.check()
        deliver(
            site.outbox,
            site.inbox,
            receipt["receiptId"],
            expected,
            pem,
            **trust,
            now=issued,
        )
    return {
        "receiptId": receipt["receiptId"],
        "receiptSha256": sha(raw),
        "operationId": op,
        "signerSha256": receipt["signerSha256"],
        "issuedAt": issued,
    }


def _body(raw):
    return evidence.parse(raw)["body"]


def _unregister(w):
    wanted = w.descriptor()
    now = registry._get(w.services, wanted["id"], registry.OWNER)
    if now is not None and registry._rev(now) not in (None, w.revision):
        # A later revision of the same shell took its place: ours is already gone.
        _need(not registry._lookup(w.services, w.revision, registry.BUYER), "listed")
        return
    registry.withdraw(w.services, wanted)


def _close(w):
    """End every transfer of this product on both sides, whoever recorded it.

    The asset belongs to this revision alone, so nothing else can be hit. The supplier
    comes first. A buyer's connector that never heard of the end is told afterwards.
    """
    t, asset = w.connectors, f"studio-{w.revision}"

    def ended():
        left = 0
        for role, path in (
            ("supplier", TRANSFERS),
            ("supplier", NEGOTIATIONS),
            ("buyer", TRANSFERS),
        ):
            if role == "buyer" and left:
                break  # the supplier's own message may still arrive
            found = _assets(t, role, path, asset)
            found = [x for x in found if x.get("state") not in OVER]
            agreements.end(t, role, path, found)
            left += len(found)
        if left:
            return None
        return sorted(x["@id"] for x in _assets(t, "buyer", TRANSFERS, asset))

    return agreements._poll(agreements.time.monotonic() + 40, ended)


def _forget(t, match):
    """Remove addresses the buyer's connector still keeps, and see them gone."""
    path = "/v3/edrs"
    for e in filter(match, agreements._list(t, "buyer", path)):
        agreements._m(t, "buyer", "DELETE", f"{path}/{e['@id']}", expected=(204,))
    _need(not any(map(match, agreements._list(t, "buyer", path))), "address left")


def _settled(w):
    """Whether copies of every request for this revision must have expired.

    The buyer's connector sends a request again until it is answered, so the time
    counts from the last answer and not from the first sending.
    """
    site = w.site
    h = operations.history(site.store, site.org, w.revision)
    asked = {o["id"] for o in h["operations"] if o["kind"] in PATHS}
    sent = [
        e["at"]
        for e in h["events"]
        if e["id"] in asked and e["event"] in ("prepared", "bound", "confirmed")
    ]
    return not sent or w.now() - max(sent) >= SETTLE


def _withdraw(w):
    """Close every way to the product. One that fails does not keep another open."""
    w.connectors.check()
    failed = []

    def attempt(act, *args):
        try:
            return act(*args)
        except tuple(FAILURES) as exc:
            failed.append(_reason(exc))

    attempt(delivery.retire, w.site.root, w.revision, w.product)
    attempt(lambda: offers.withdraw(w.connectors, w.revision, w.product, _until(w)))
    with _reading(w.site) as c:
        # Read before the transfers: no step can open again once none is open.
        pending = operations.open_access(c, w.site.org, w.revision)
    settled = _settled(w)  # before looking, so a later copy cannot be missed
    ended = attempt(_close, w)
    asset = f"studio-{w.revision}"
    attempt(_forget, w.connectors, lambda e: e.get("assetId") == asset)
    attempt(_unregister, w)
    if failed:
        raise Waiting(failed[0])
    if pending:
        raise Waiting("unreconciled")
    if not settled:
        raise Waiting("settling")
    return {
        "delivery": "retired",
        "offer": "withdrawn",
        "registration": "withdrawn",
        "transfersEnded": ended,
    }


STEPS = {
    "store": _store,
    "discover": _discover,
    "offer": _offer,
    "negotiate": _negotiate,
    "transfer": _transfer,
    "receive": _receive,
    "inspect": _inspect,
    "withdraw": _withdraw,
}


def _reason(exc):
    return next(why for kind, why in FAILURES.items() if isinstance(exc, kind))


def _assets(t, role, path, asset):
    """Items on one connector about this asset, or about any of ours."""
    return [
        x
        for x in agreements._list(t, role, path)
        if (
            str(x.get("assetId")).startswith("studio-")
            if asset is None
            else x.get("assetId") == asset
        )
    ]


def _since(w, event, reason=None):
    """Seconds since this step first recorded an event, or None."""
    site = w.site
    events = operations.history(site.store, site.org, w.revision)["events"]
    for e in events:
        if (e["id"], e["event"]) == (w.claim.oid, event):
            if e["details"].get("reason") == reason:
                return w.now() - e["at"]
    return None


def _verdict(w, row):
    """What the connectors prove about an open request, or None.

    `rejected` and `conflict` are final. `ended` is on its way to `rejected`.
    """
    t, path, remote = w.connectors, PATHS[row["kind"]], row["remote"]
    if row["state"] == "bound":
        now = agreements._m(t, "buyer", "GET", f"{path}/{remote}")
        _need(isinstance(now, dict) and now.get("@id") == remote, "read back")
        theirs = [
            x
            for x in agreements._list(t, "supplier", path)
            if x.get("correlationId") == remote
        ]
        pair = next((x for x in theirs if x["@id"] == now.get("correlationId")), {})
        lost = pair.get("state") in ("TERMINATED", "COMPLETED")
        over = lost or now.get("state") in ("TERMINATED", "COMPLETED")
        if not over and not (pair and now.get("state") in ("STARTED", "FINALIZED")):
            return None  # still under way
        # Whatever the supplier still runs for this request besides the buyer's own.
        spare = [
            x for x in theirs if x.get("state") not in OVER and (over or x is not pair)
        ]
        agreements.end(t, "supplier", path, spare)
        if not over:
            return None
        if now.get("state") not in OVER:  # it never heard that the supplier ended it
            agreements.end(t, "buyer", path, [now])
            spare.append(now)
        if row["kind"] == "transfer":
            _forget(t, lambda e: e["@id"] == remote)
        since = _since(w, "released", "ended")
        settled = not spare and since is not None and since >= SETTLE
        found = "rejected" if settled else "ended"
    else:
        # A request that left no trace is only given up when a withdrawal needs it:
        # the connector offers no way to resend one safely.
        if not w.withdrawing() or _since(w, "prepared") < GRACE:
            return None
        asset, ended = f"studio-{w.revision}", w.ended(row["kind"])
        for role in ("buyer", "supplier"):
            if any(agreements._live(x, ended) for x in _assets(t, role, path, asset)):
                return None
        found = "conflict"
    # A connector that restarted meanwhile proves nothing about the old lifetime.
    return found if w.site.epoch() == w.claim.epoch else None


def _put_back(w, reason, error):
    claim, out = w.claim, {"outcome": "waiting", "reason": reason, "error": error}
    try:
        row = claim.read(w.now())
        if row["state"] in ("prepared", "bound"):
            try:
                verdict = _verdict(w, row)
            except tuple(FAILURES):
                verdict = None
            if verdict == "ended":
                out["reason"] = verdict
            elif verdict:
                claim.block(w.now(), verdict)
                return dict(out, outcome=verdict)
            if row["state"] == "prepared":
                out["reason"] = "outcome-unknown"
        if w.services.unanswered:
            # The change may still happen. Nobody else gets these places before the
            # lease ends.
            return dict(out, reason="outcome-unknown")
        delay = 15 if w.kind == "withdraw" else min(15 * claim.fence, 300)
        claim.release(w.now(), delay, out["reason"])
    except Conflict:
        out["outcome"] = "lease-lost"
    return out


def run(site, claim):
    """Do one claimed step and record its outcome."""
    w = Work(site, claim)
    try:
        result = STEPS[w.kind](w)
        return {"outcome": "confirmed", "next": claim.finish(result, w.now())}
    except repository.Unfaithful as exc:
        # Trying again would only take the former revision away for a moment each time.
        try:
            claim.block(w.now(), "conflict")
        except Conflict:
            return {"outcome": "lease-lost", "reason": "repository", "error": str(exc)}
        return {"outcome": "conflict", "reason": "repository", "error": str(exc)}
    except Waiting as exc:
        return _put_back(w, str(exc), str(exc))
    except tuple(FAILURES) as exc:
        return _put_back(w, _reason(exc), str(exc))


def tick(site, owner):
    """Claim and run one due step. None when nothing can be done now.

    Raises `Unavailable` while another process keeps the store busy: call it again.
    """
    try:
        life = site.epoch()
    except LabError:
        life = None  # withdrawal must go on closing what it can still reach
    # Steps of a connector that is gone are left out: see adopt.
    for item in operations.due(site.store, site.org, life, site.now()):
        kind, epoch = item["kind"], item["epoch"]
        try:
            claim = claims.claim(
                site.store,
                site.org,
                item["id"],
                owner,
                epoch,
                site.now(),
                TTL.get(kind, 180),
            )
        except Conflict:
            continue  # another worker was faster, or it has to wait
        return dict(run(site, claim), id=item["id"], kind=kind)
    return None


def adopt(site):
    """Register the connectors, or their new lifetime after a restart lost their state.

    Refused while either connector still holds something of ours: work closed here is
    never reconciled again, and a half-restarted pair cannot start a clean exchange.
    """
    life = site.epoch()
    with _reading(site) as c:
        known = operations.current_epoch(c, site.org)
    if known == life:
        return []
    t = site.connectors
    for role in ("supplier", "buyer"):
        for path in (NEGOTIATIONS, TRANSFERS):
            _need(not _assets(t, role, path, None), f"{role} still holds our work")
    offered = agreements._list(t, "supplier", "/v3/contractdefinitions")
    _need(not any(x["@id"].startswith("offer-") for x in offered), "offer still live")
    _need(site.epoch() == life, "connectors restarted again")
    return operations.open_epoch(
        site.store,
        site.org,
        life,
        {"observed": "connector-restart" if known else "connector-start"},
        site.now(),
    )
