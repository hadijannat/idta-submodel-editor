# SPDX-License-Identifier: MPL-2.0
"""Run the durable exchange operations of one company.

A worker belongs to one side, the supplier or the buyer: to its connector, its store and
its keys. It never calls the partner's connector. What the partner does reaches it
through its own connector, the registry, the catalogue or a receipt. `supplier` and
`buyer` hold the steps of each side, and this module what they have in common.

A worker claims one due step, does it, and records what it observed. Every step can be
repeated by another worker after a crash: it first looks at what exists. Withdrawal is
applied in full on every attempt.
"""

import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

import agreements  # noqa: E402
import delivery  # noqa: E402
import lifetime  # noqa: E402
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
    database_fault,
)
from inspection import claims as evidence  # noqa: E402
from inspection.box import Buyer  # noqa: E402
from inspection.ledger import Ledger  # noqa: E402
from offers import OfferError, _need  # noqa: E402
from runtime import LabError  # noqa: E402
from receipts import Desk  # noqa: E402
from transport import ROLES, Transport, TransportError  # noqa: E402

# Lease that must remain when a request leaves: the transport gives up after 30 s, and
# clocks may differ by SKEW. A lease cannot stop a request that was already sent.
MARGIN = 30 + operations.SKEW
# A request the transport gave up on may still be running inside the bridge.
GRACE = 300
# Copies of a request may reach the supplier late. The lab's connectors refuse one that is
# older than 65 s. The clocks of two companies may differ by SKEW.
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
    pull_checks.Denied: "refused",  # before OfferError, which is one too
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


class Outdated(OfferError):
    """This connector holds less, or more, than was recorded in its lifetime."""


class Waiting(Exception):
    """The step is correct so far but cannot be completed yet."""


class Fenced(Transport):
    """A transport that sends a change only while the claim is safely held.

    It refuses the management address of any connector but its own.
    """

    def __init__(self, inner, claim, now, role=None):
        self._role = role
        self._inner, self._claim, self._now = inner, claim, now
        self.unanswered = False  # a change was sent, and nobody knows if it was done

    def _key(self, role):
        return self._inner._key(role)

    def check(self):
        now = self._now()
        try:
            left = self._claim.read(now)["until_at"] - now
        except ValueError:
            raise TransportError("lease lost") from None
        if left <= MARGIN:
            raise TransportError("lease too short to send a request")

    def request(self, method, url, body=b"", headers=None):
        host = urlsplit(url).hostname
        if self._role is not None and host in ROLES - {self._role}:
            if url != delivery.AUD:  # where a buyer downloads
                raise TransportError("not our own connector")
        if method != "GET":  # queries sent by POST are held back too: harmless
            self.check()
        try:
            return self._inner.request(method, url, body, headers)
        except TransportError:
            self.unanswered |= method != "GET" and "/lookup/" not in url
            raise


@dataclass(frozen=True)
class Side:
    """What one side does.

    `look` finds work that the partner has begun. It returns what to tell a person when
    no step is due, or None.
    """

    name: str
    steps: dict
    verdict: Callable
    look: Callable
    waits: tuple = ()  # steps after which the partner decides what comes next


@dataclass(frozen=True)
class Site:
    side: Side
    store: Store
    blobs: Blobs
    org: str
    services: Transport  # registry, and the supplier's repository
    connector: Transport  # one's own
    root: Path  # the supplier's delivery markers, or the buyer's keys
    desk: Desk | None = None  # supplier: where receipts arrive
    box: Buyer | None = None  # buyer: inspects and signs
    outbox: Ledger | None = None  # buyer: receipts sent
    partner: Any = None  # buyer: the supplier's end for receipts, as `Desk`
    now: Callable[[], int] = lambda: int(time.time())


class Work:
    """One claimed step and what it needs."""

    def __init__(self, site, claim):
        self.site, self.claim, self.now = site, claim, site.now
        self.row = claim.read(site.now())
        self.kind, self.revision = self.row["kind"], self.row["revision"]
        self.pins = operations.revision(site.store, site.org, self.revision)
        self.product = self.pins["productSha256"]
        self.services = Fenced(site.services, claim, site.now, site.side.name)
        self.role = site.side.name
        self.connector = Fenced(site.connector, claim, site.now, self.role)
        self.asset = f"studio-{self.revision}"

    def blob(self, name):
        return self.site.blobs.get(self.site.org, self.pins[name])

    def steps(self):
        site = self.site
        return operations.history(site.store, site.org, self.revision)["operations"]

    def transfer(self):
        """The last confirmed transfer of this connector lifetime."""
        for step in reversed(self.steps()):
            key = step["kind"], step["epoch"], step["state"]
            if key == ("transfer", self.row["epoch"], "confirmed"):
                return step
        raise OfferError("no transfer")

    def known(self, kind):
        """Remote ids of the other requests of this kind in this connector lifetime."""
        with _reading(self.site) as c:
            args = self.site.org, self.revision, self.row["epoch"]
            return operations.remotes(c, *args)[kind] - {self.row["remote"]}

    def items(self, path):
        return items(self.connector, self.role, path, self.asset)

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


def until(w):
    """The end of the approved access, if it has one."""
    with _reading(w.site) as c:
        return operations.access_end(c, w.site.org, w.revision)


def still_open(w):
    """Refuse a step for good once the approved access is over."""
    end = until(w)
    if end is not None and offers.ends(end) <= w.now():
        raise repository.Unfaithful("The approved access has ended.")
    return end


def approved(w, begun=()):
    """Refuse an approval that a person gave for other participants or another policy.

    A write that has begun is finished even after the end. The former package may be gone
    already, and storing gives nobody access.
    """
    *_, newest = (s for s in w.steps() if s["kind"] == "store")
    approval = newest["intent"]["approval"]
    end = operations.end_of(approval)
    known = TERMS if end is None else {**TERMS, "policy": UNTIL, "until": end}
    # Approvals from before the Studio workflow name no terms.
    if approval.get("terms", TERMS) != known:
        raise repository.Unfaithful("The approval is for other terms.")
    return end if w.revision in begun else still_open(w)


def policy(w):
    """The policy definition a receipt names."""
    wanted = offers.specifications(w.revision, w.product, until(w))["policydefinitions"]
    return {k: v for k, v in wanted.items() if k != "@context"}


def expected(w, pins, step, named=None):
    """The evidence of one transfer, from one's own records alone.

    `named` is the supplier's item in use, which only the buyer knows at first.
    """
    result = step["result"]
    if named is not None:
        result = dict(result, supplierTransferId=named)
    both = evidence.shared(step["intent"]["agreement"], result)
    return evidence.evidence(pins, *both, policy(w))


def items(t, role, path, asset):
    """Items on one's own connector about this asset, or about any of ours."""
    return [
        x
        for x in agreements._list(t, role, path)
        if (
            str(x.get("assetId")).startswith("studio-")
            if asset is None
            else x.get("assetId") == asset
        )
    ]


def close(w):
    """End every transfer and negotiation of this revision on one's own connector.

    The asset belongs to this revision alone, so nothing else can be hit.
    """

    def ended():
        left = 0
        for path in (TRANSFERS, NEGOTIATIONS):
            found = [x for x in w.items(path) if x.get("state") not in OVER]
            agreements.end(w.connector, w.role, path, found)
            left += len(found)
        return None if left else sorted(x["@id"] for x in w.items(TRANSFERS))

    return agreements._poll(agreements.time.monotonic() + 40, ended)


class Attempts:
    """Do every part of a withdrawal: one that fails does not keep another open."""

    def __init__(self):
        self.failed = []

    def __call__(self, act, *args):
        try:
            return act(*args)
        except tuple(FAILURES) as exc:
            self.failed.append(_reason(exc))

    def check(self, pending, settled):
        if self.failed:
            raise Waiting(self.failed[0])
        if pending:
            raise Waiting("unreconciled")
        if not settled:
            raise Waiting("settling")


def pending(w):
    with _reading(w.site) as c:
        return operations.open_access(c, w.site.org, w.revision)


def _reason(exc):
    return next(why for kind, why in FAILURES.items() if isinstance(exc, kind))


def since(w, event, reason=None):
    """Seconds since this step first recorded an event, or None."""
    site = w.site
    events = operations.history(site.store, site.org, w.revision)["events"]
    for e in events:
        if (e["id"], e["event"]) == (w.claim.oid, event):
            if e["details"].get("reason") == reason:
                return w.now() - e["at"]
    return None


def _put_back(w, reason, error):
    claim, out = w.claim, {"outcome": "waiting", "reason": reason, "error": error}
    try:
        row = claim.read(w.now())
        if row["state"] in ("prepared", "bound"):
            try:
                verdict = w.site.side.verdict(w, row)
                if verdict and life(w.site) != w.claim.epoch:
                    verdict = None  # a new lifetime proves nothing about the old one
            except tuple(FAILURES):
                verdict = None
            if verdict == "ended":
                out["reason"] = verdict
            elif verdict:
                claim.block(w.now(), verdict)
                return dict(out, outcome=verdict)
            if row["state"] == "prepared":
                out["reason"] = "outcome-unknown"
        if w.kind == "receive" and reason == "refused":
            first = since(w, "released", reason)
            if first is not None and first >= GRACE:
                claim.block(w.now(), "rejected")  # a person may ask for another
                return dict(out, outcome="rejected")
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
        result = site.side.steps[w.kind](w)
        follow = w.kind not in site.side.waits
        return {"outcome": "confirmed", "next": claim.finish(result, w.now(), follow)}
    except (repository.Unfaithful, evidence.Unfit) as exc:
        # It would end the same way. For a repository, each new attempt would also take
        # the former revision away for a moment.
        why = {"reason": _reason(exc), "error": str(exc)}
        try:
            claim.block(w.now(), "conflict")
        except Conflict:
            return {"outcome": "lease-lost", **why}
        return {"outcome": "conflict", **why}
    except Waiting as exc:
        return _put_back(w, str(exc), str(exc))
    except tuple(FAILURES) as exc:
        return _put_back(w, _reason(exc), str(exc))


def life(site):
    """The lifetime of one's own connector. None when it has lost its state."""
    return lifetime.read(site.connector, site.side.name)


def tick(site, owner):
    """Claim and run one due step. None when nothing can be done now.

    Raises `Unavailable` while another process keeps the store busy: call it again.
    """
    now = idle = None
    try:
        now = life(site)
        with _reading(site) as c:
            known = operations.current_epoch(c, site.org)
        if now is not None and now == known:
            idle = site.side.look(site, now)
        else:
            idle = dict(
                kind=None,
                outcome="waiting",
                reason="not-adopted",
                error="These are not the connector's records. A person has to adopt it.",
            )
    except tuple(FAILURES) as exc:
        # Unless its records were seen to agree, no step may use this connector. Only
        # withdrawal goes on closing what it can still reach.
        now = None
        reason = _reason(exc)
        idle = dict(kind=None, outcome="waiting", reason=reason, error=str(exc))
    # Steps of a connector that is gone are left out: see adopt.
    for item in operations.due(site.store, site.org, now, site.now()):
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
    return idle


def adopt(site):
    """Register one's own connector, or its new lifetime after it lost its state.

    Refused while it still holds something of ours: work closed here is never
    reconciled again. The partner's connector and records are not touched.
    """
    now, role, t = life(site), site.side.name, site.connector
    with _reading(site) as c:
        known = operations.current_epoch(c, site.org)
    if known is not None and known == now:
        return []
    for path in (NEGOTIATIONS, TRANSFERS):
        _need(not items(t, role, path, None), f"{role} still holds our work")
    offered = agreements._list(t, role, "/v3/contractdefinitions")
    _need(not any(x["@id"].startswith("offer-") for x in offered), "offer still live")
    if now is None:
        now = lifetime.begin(t, role)
    # A marker that no record names was written just before a worker died.
    _need(life(site) == now, "connector restarted again")
    return operations.open_epoch(
        site.store,
        site.org,
        now,
        {"observed": "connector-restart" if known else "connector-start"},
        site.now(),
    )
