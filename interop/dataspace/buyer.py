# SPDX-License-Identifier: MPL-2.0
"""The buyer's steps: find a revision, agree, receive it, inspect it and send a receipt.

A buyer starts with a person's decision to obtain one revision for one order. It has only
the product's digest until the file is there, and its own inspection gives the rest.
"""

import time

import agreements
import offers
import pull_checks
import registry
import transfers
import worker as W
from app.services.exchange import operations
from app.services.exchange.store import canonical, sha
from inspection import signature
from inspection.claims import Unfit, digest, parse, require
from inspection.claims import canonical as sealed
from journal import Durable
from offers import OfferError, _need
from receipts import answer
from worker import (
    GRACE,
    MARGIN,
    OVER,
    PATHS,
    SETTLE,
    TRANSFERS,
    Attempts,
    Waiting,
)

NAME = "buyer"
ADDRESSES = "/v3/edrs"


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


# --- a person's decision --------------------------------------------------------------


def on_offer(site, shell):
    """What the registry and the catalogue show this buyer about one shell, or None."""
    entry, revision = registry.seen(site.services, shell)
    if entry is None:
        return None
    ask = dict(offers.CAT_REQ, querySpec={"@type": "QuerySpec", "limit": offers._PAGE})
    path = "/v3/catalog/request"
    catalogue = site.connector.management(NAME, "POST", path, ask, expected=(200,))
    found = offers.described(catalogue, revision)
    if found is None:
        return None
    product, until = found
    _need(offers.catalog_offer(catalogue, revision, product, until), "no offer")
    return {"shell": shell, "revision": revision, "product": product, "until": until}


def obtain(site, order, seen, by, replaces=None):
    """Carry out a person's decision about what `on_offer` returned."""
    until, now = seen["until"], site.now()
    more = {} if until is None else {"policy": W.UNTIL, "until": until}
    decision = {
        "by": by,
        "at": now,
        "revision": seen["revision"],
        "replaces": replaces,
        "shell": seen["shell"],
        "terms": {**W.TERMS, **more},
    }
    current = W.life(site)
    _need(current is not None, "this connector lost its records and waits for adoption")
    args = order, seen["revision"], seen["product"], decision, current, now
    return operations.obtain(site.store, site.blobs, site.org, *args)


# --- steps ------------------------------------------------------------------------------


def _store(w):
    W.approved(w)
    order = w.blob("orderSha256")
    return {"orderSha256": sha(order), "size": len(order)}


def _discover(w):
    W.still_open(w)
    *_, decided = (s for s in w.steps() if s["kind"] == "store")
    shell = decided["intent"]["approval"]["shell"]
    entry, revision = registry.seen(w.services, shell)
    if revision != w.revision:
        raise registry.RegistryError("the registry does not show this revision")
    return {"shell": shell, "descriptorSha256": sha(canonical(entry).encode())}


def _offer(w):
    until = W.approved(w)
    found = offers._catalog(w.connector, NAME, w.revision, w.product, until)
    _need(found is not None, "the catalogue does not show this offer")
    return found


def _negotiate(w):
    if w.row["state"] == "requested":  # one that was sent is reconciled as ever
        W.still_open(w)
    journal = Durable(w.claim, now=w.now, ended=w.known("negotiate"))
    offer = w.row["intent"]["offer"]
    return agreements.negotiate(w.connector, offer, journal=journal, alone=True)


def _transfer(w):
    former = w.known("transfer")
    if w.row["state"] == "requested":
        W.still_open(w)
        _leave(w, former)
        if not _settled(w, ("transfer",)):
            # The supplier would take a late copy of the former request for the newer.
            raise Waiting("settling")
    journal = Durable(w.claim, now=w.now, ended=former)
    # The access token is dropped here. The receiving step reads it again.
    return transfers.authorize(
        w.connector, w.row["intent"]["agreement"], journal=journal, alone=True
    )[0]


def _leave(w, former):
    """End the transfers that this one takes the place of, with their addresses."""

    def ended():
        found = [
            x
            for x in w.items(TRANSFERS)
            if x["@id"] in former and x.get("state") not in OVER
        ]
        agreements.end(w.connector, NAME, TRANSFERS, found)
        return None if found else True

    agreements._poll(agreements.time.monotonic() + 40, ended)
    _forget(w.connector, lambda e: e["@id"] in former)


def _receive(w):
    W.still_open(w)  # the supplier refuses the download from then on
    step = w.transfer()
    states = {x["@id"]: x.get("state") for x in w.items(TRANSFERS)}
    if states.get(step["remote"]) in OVER:
        raise pull_checks.Denied("the transfer has ended")
    summary, secret = transfers.authorize(
        w.connector,
        step["intent"]["agreement"],
        journal=Confirmed(step, w.known("transfer") - {step["remote"]}),
        reconcile_only=True,
        alone=True,
    )
    _need(summary == step["result"], "transfer changed")
    keys = w.site.root / "keys"
    body, facts = pull_checks.receive(w.connector, keys, secret, w.revision, w.product)
    _need(sha(w.blob("orderSha256") + body) == w.revision, "not for this order")
    w.connector.check()  # a worker that was replaced leaves local records alone too
    w.site.blobs.put(w.site.org, body)
    return dict(facts, transferId=summary["transferId"])


def _inspect(w):
    site, step = w.site, w.transfer()
    body = w.blob("productSha256")
    pins = site.box.candidate(body, w.pins["orderSha256"])
    if {k: pins.get(k) for k in w.pins} != w.pins:
        raise Unfit("pins-mismatch")
    expected = W.expected(w, pins, step)
    pem, trusted, op = site.box.public_pem, site.box.trusted, digest(expected)
    trust = dict(trusted=trusted, forbidden=set())
    rid = digest({"operationId": op, "signerSha256": trusted})
    held = answer(site.partner.look(rid))
    raw = site.outbox.find(op)
    if held is None:
        # The supplier has nothing, so a receipt of ours that expired may be replaced.
        # Not at once: it may be on its way, to a clock that is behind.
        gone = time.time() - MARGIN
        if raw is None or parse(raw)["body"]["expiresAt"] <= gone:
            raw = sealed(site.box.inspect(body, expected)["envelope"])
            w.connector.check()
            # The buyer signs by the real clock, whatever clock the leases use.
            now = int(time.time())
            site.outbox.put(raw, expected, pem, **trust, now=now, renew=True)
        w.connector.check()
        held = answer(site.partner.take(raw))
        require(held is not None, "answer")
    state, theirs = held
    # Accepted or not, it must be a receipt this buyer signed for this very exchange.
    issued = parse(theirs)["body"]["issuedAt"]
    receipt = signature.verify(theirs, expected, pem, **trust, now=issued)
    if raw is None:  # our own copy was lost with an older backup
        w.connector.check()
        site.outbox.put(theirs, expected, pem, **trust, now=issued)
    else:
        require(raw == theirs, "another receipt is held")
    if state != "accepted":
        raise Waiting("receipt-held")
    if not site.outbox.marked(rid):
        w.connector.check()
        site.outbox.accept(rid, theirs)
    return {
        "receiptId": rid,
        "receiptSha256": sha(theirs),
        "operationId": op,
        "signerSha256": receipt["signerSha256"],
        "issuedAt": issued,
    }


# --- withdrawal ----------------------------------------------------------------------


def _forget(t, match):
    """Remove addresses this connector still keeps, and see them gone."""
    for e in filter(match, agreements._list(t, NAME, ADDRESSES)):
        path = f"{ADDRESSES}/{e['@id']}"
        agreements._m(t, NAME, "DELETE", path, expected=(204,))
    left = any(map(match, agreements._list(t, NAME, ADDRESSES)))
    _need(not left, "address left")


def _settled(w, kinds=tuple(PATHS)):
    """Whether copies of every request of these kinds must have expired.

    This connector sends a request again until it is answered, so the time counts from
    the last answer and not from the first sending.
    """
    site = w.site
    h = operations.history(site.store, site.org, w.revision)
    asked = {o["id"] for o in h["operations"] if o["kind"] in kinds}
    sent = [
        e["at"]
        for e in h["events"]
        if e["id"] in asked and e["event"] in ("prepared", "bound", "confirmed")
    ]
    return not sent or w.now() - max(sent) >= SETTLE


def _withdraw(w):
    """Give up all access of one's own. The supplier closes its side by itself."""
    w.connector.check()
    attempt = Attempts()
    pending = W.pending(w)
    settled = _settled(w)  # before looking, so a later copy cannot be missed
    ended = attempt(W.close, w)
    attempt(_forget, w.connector, lambda e: e.get("assetId") == w.asset)
    attempt.check(pending, settled)
    return {"addresses": "removed", "transfersEnded": ended}


def _verdict(w, row):
    """What this connector proves about an open request, or None.

    `rejected` and `conflict` are final. `ended` is on its way to `rejected`.
    """
    path, remote = PATHS[row["kind"]], row["remote"]
    items = w.items(path)
    if row["state"] == "bound":
        # One that is not listed at all belongs to an older state of the connector's
        # database. It is not sent again without a person either.
        now = next((x for x in items if x["@id"] == remote), {"state": "TERMINATED"})
        if now.get("state") not in ("TERMINATED", "COMPLETED"):
            return None
        if row["kind"] == "transfer":
            _forget(w.connector, lambda e: e["@id"] == remote)
        since = W.since(w, "released", "ended")
        return "rejected" if since is not None and since >= SETTLE else "ended"
    # A request that left no trace is only given up when a withdrawal needs it: the
    # connector offers no way to resend one safely.
    if not w.withdrawing() or W.since(w, "prepared") < GRACE:
        return None
    former = w.known(row["kind"])
    return None if any(x["@id"] not in former for x in items) else "conflict"


def _look(site, life):
    """Refuse to go on when the connector's database is older than the records."""
    kept = operations.relied_on(site.store, site.org, life)
    for kind, path in PATHS.items():
        if not kept[kind]:
            continue
        listed = {x["@id"] for x in W.items(site.connector, NAME, path, None)}
        if not kept[kind] <= listed:
            raise W.Outdated(f"this connector does not know a recorded {kind}")


SIDE = W.Side(
    NAME,
    {
        "store": _store,
        "discover": _discover,
        "offer": _offer,
        "negotiate": _negotiate,
        "transfer": _transfer,
        "receive": _receive,
        "inspect": _inspect,
        "withdraw": _withdraw,
    },
    _verdict,
    _look,
)
