# SPDX-License-Identifier: MPL-2.0
"""The supplier's steps: store, register and offer a revision, then follow the buyer.

A supplier asks for nothing. The buyer negotiates and begins transfers, and the
supplier's own connector shows them. So `negotiate` and `transfer` record what was
observed there, and `receive` and `inspect` what an accepted receipt proves. None of them
is queued before there is something to record: the buyer may never take them.
"""

from functools import lru_cache

import agreements
import delivery
import offers
import pull_checks
import registry
import repository
import worker as W
from app.services.exchange import operations
from app.services.exchange.store import Conflict, canonical, sha
from inspection import signature
from inspection.claims import Refused, parse, require
from offers import OfferError
from worker import GRACE, NEGOTIATIONS, OVER, SETTLE, TRANSFERS, Attempts, Waiting

NAME = "supplier"


@lru_cache(maxsize=256)
def _identifiers(blobs, org, digest, target):
    """What a package stores under its own identifiers. Blobs never change."""
    # ponytail: reads every other package of the organisation once per process. Keep
    # the identifiers in the store when there are hundreds.
    _, routes = repository._package(blobs.get(org, digest), target)
    return frozenset(k for k in routes if k[0] != repository.CONCEPTS)


def _store(w):
    get, org = w.site.blobs.get, w.site.org
    last, begun = operations.standing(w.site.store, org, w.revision)
    W.approved(w, begun)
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
    registry.register(w.services, wanted, former, by=registry.OWNER)
    return {
        "shell": wanted["id"],
        "descriptorSha256": sha(canonical(wanted).encode()),
    }


def _offer(w):
    until = W.approved(w)
    w.connector.check()
    delivery.stage(w.site.root, w.revision, w.product, w.blob("productSha256"))
    spec = offers.publish(w.connector, w.revision, w.product, until)
    found = {kind: thing["@id"] for kind, thing in spec.items()}
    return {
        "assetId": found["assets"],
        "policyId": found["policydefinitions"],
        "definitionId": found["contractdefinitions"],
        "until": until,
    }


# --- what the buyer did, as this connector shows it -------------------------------


def _open(step):
    return step is not None and step["state"] in ("requested", "prepared", "bound")


def _done(step):
    return step is not None and step["state"] == "confirmed"


def _mine(steps, life):
    """The steps of this connector lifetime."""
    return [s for s in steps if s["epoch"] == life]


def _begun(transfers, named, mine):
    """The newest transfer the buyer began that can still take the exchange further.

    One that is older than a recorded one, or under a former agreement, was given up by
    the buyer or has served already. One that has ended may never have started, so it
    counts only when a receipt names it.
    """
    moved = [s for s in mine if s["kind"] == "transfer"]
    known = {s["remote"] for s in moved}
    since = max((s["result"]["startedAt"] for s in moved if _done(s)), default=0)
    *before, _ = [s for s in mine if s["kind"] == "negotiate"] or [None]
    former = {s["result"]["supplierAgreementId"] for s in before if _done(s)}
    new = [
        x
        for x in transfers
        if x.get("correlationId") not in known
        and x.get("contractId") not in former
        and x.get("stateTimestamp", 0) >= since
        and (x.get("state") == "STARTED" or x["@id"] in named)
    ]
    return max(new, key=lambda x: x.get("stateTimestamp", 0), default=None)


def _agreement(negotiations, transfer):
    """The agreement in use: the one a transfer names, or the only one there is."""
    final = [x for x in negotiations if x.get("state") == "FINALIZED"]
    if transfer is not None:
        contract = transfer.get("contractId")
        final = [x for x in final if x.get("contractAgreementId") == contract]
    return final[0] if len(final) == 1 else None


def _named(desk, revision):
    """The transfer items that receipts for this revision name."""
    found = map(_moved, desk.ledger.about(revision))
    return {x["supplierTransferId"] for x in found}


def _moved(raw):
    return parse(raw)["body"]["binding"]["transfer"]


def _record(w, ident):
    """Take over the partner's request as this step's own. Nothing is sent."""
    if w.row["state"] == "prepared":  # by a worker that recorded this in two parts
        w.claim.bind(ident, w.now())
    elif w.row["state"] == "requested":
        w.claim.observe(ident, w.now())


def _negotiate(w):
    items, moved = w.items(NEGOTIATIONS), w.items(TRANSFERS)
    if w.row["state"] == "bound":
        mine = [x for x in items if x.get("correlationId") == w.row["remote"]]
        found = _agreement(mine, None)
    else:
        named, mine = _named(w.site.desk, w.revision), _mine(w.steps(), w.row["epoch"])
        begun = _begun(moved, named, mine)
        old = w.known("negotiate")
        new = [x for x in items if x.get("correlationId") not in old]
        found = _agreement(new, begun)
    if found is None:
        raise Waiting("not-observed")
    own = agreements._get(w.connector, NAME, found["@id"])
    read = agreements.reads(w.connector, NAME, own)
    result = agreements.own(NAME, w.asset, W.until(w), own, *read)
    _record(w, result["buyerNegotiationId"])
    agreements.end(w.connector, NAME, NEGOTIATIONS, _spare(items, own))
    return result


def _spare(items, own):
    """Copies of this request, and requests before it that never came to an end."""
    return [
        x
        for x in items
        if x.get("state") not in OVER
        and (
            x.get("correlationId") == own["correlationId"]
            or x.get("createdAt", own["createdAt"]) < own["createdAt"]
        )
    ]


def _copies(items, agreement, request):
    """This connector's items for one request of the buyer."""
    contract = agreement["supplierAgreementId"]
    return [
        x
        for x in items
        if x.get("contractId") == contract and x.get("correlationId") == request
    ]


def _transfer(w):
    agreement, items = w.row["intent"]["agreement"], w.items(TRANSFERS)
    request = w.row["remote"]
    if request is None:
        named = _named(w.site.desk, w.revision)
        contract = agreement["supplierAgreementId"]
        under = [x for x in items if x.get("contractId") == contract]
        begun = _begun(under, named, _mine(w.steps(), w.row["epoch"]))
        if begun is None:
            raise Waiting("not-observed")
        request = begun["correlationId"]
    result = pull_checks.theirs(agreement, _copies(items, agreement, request))
    _record(w, request)
    return result


# --- receipts ----------------------------------------------------------------------


def _compare(w, step, raw):
    """The body of a receipt that agrees with one's own records about this transfer."""
    moved = _moved(raw)
    named = moved["supplierTransferId"]
    if named not in step["result"]["copies"]:
        # A copy that arrived after the transfer was recorded.
        agreement = step["intent"]["agreement"]
        late = _copies(w.items(TRANSFERS), agreement, step["remote"])
        require(named in {x["@id"] for x in late}, "unknown-transfer")
    desk, issued = w.site.desk, parse(raw)["body"]["issuedAt"]
    # It was fresh when it arrived. Check it as of then, however long ago that was.
    trust = dict(trusted=desk.trusted, forbidden=desk.forbidden, now=issued)
    return signature.verify(raw, W.expected(w, w.pins, step, named), desk.pem, **trust)


def _receipt(w):
    step = w.transfer()
    for raw in w.site.desk.ledger.about(w.revision):
        if _moved(raw)["transferId"] == step["remote"]:
            return step, raw, _compare(w, step, raw)
    raise Waiting("no-receipt")


def _receive(w):
    step, _, body = _receipt(w)
    return {
        "sha256": w.product,
        "size": w.pins["size"],
        "transferId": step["remote"],
        "supplierTransferId": body["binding"]["transfer"]["supplierTransferId"],
        "receiptId": body["receiptId"],
    }


def _inspect(w):
    step, raw, body = _receipt(w)
    w.connector.check()  # a worker that was replaced accepts nothing
    w.site.desk.ledger.accept(body["receiptId"], raw)
    # The buyer has the file, and only now is it known by which transfer.
    spare = _spent(w, w.items(TRANSFERS), step, body)
    if spare:
        agreements.end(w.connector, NAME, TRANSFERS, spare)
        raise Waiting("spare-copies")  # seen to be over next time
    return {
        "receiptId": body["receiptId"],
        "receiptSha256": sha(raw),
        "operationId": body["operationId"],
        "signerSha256": body["signerSha256"],
        "issuedAt": body["issuedAt"],
    }


def _spent(w, moved, step, body):
    """Open transfers that nobody needs once this receipt is accepted.

    Those are copies of its request and requests before it. A buyer that lost its
    connector may have begun another one since, and still needs that. So where nobody
    knows any more when one began (0), it is not taken for the older one.
    """
    used = body["binding"]["transfer"]["supplierTransferId"]
    began = step["result"]["startedAt"]
    former = {
        s["remote"]
        for s in _mine(w.steps(), w.row["epoch"])
        if s["kind"] == "transfer" and _done(s) and 0 < s["result"]["startedAt"] < began
    }
    return [
        x
        for x in moved
        if x["@id"] != used
        and x.get("state") not in OVER
        and (
            x.get("correlationId") == step["remote"]
            or x.get("correlationId") in former
            or x.get("stateTimestamp", 0) < began
        )
    ]


# --- withdrawal ----------------------------------------------------------------------


def _unregister(w):
    wanted = w.descriptor()
    now = registry._get(w.services, wanted["id"], registry.OWNER)
    if now is not None and registry._rev(now) not in (None, w.revision):
        # A later revision of the same shell took its place: ours is already gone.
        listed = registry._lookup(w.services, w.revision, registry.OWNER)
        W._need(not listed, "listed")
        return
    registry.withdraw(w.services, wanted, by=registry.OWNER)


def _settled(w):
    """Whether copies of every request must have expired since all ways were closed.

    Only the buyer knows when it sent the last one. Where it never asked, none can come.
    """
    since = W.since(w, "released", "settling")
    if since is not None and since >= SETTLE:
        return True
    return not (w.items(NEGOTIATIONS) or w.items(TRANSFERS))


def _withdraw(w):
    """Close every way to the product, whatever the buyer's side does or knows."""
    w.connector.check()
    attempt = Attempts()
    attempt(delivery.retire, w.site.root, w.revision, w.product)
    attempt(lambda: offers.retire(w.connector, w.revision, w.product, W.until(w)))
    # Read before the transfers: no step can open again once none is open.
    pending = W.pending(w)
    settled = attempt(_settled, w)  # before looking, so a later copy cannot be missed
    ended = attempt(W.close, w)
    attempt(_unregister, w)
    attempt.check(pending, settled)
    return {
        "delivery": "retired",
        "offer": "withdrawn",
        "registration": "withdrawn",
        "transfersEnded": ended,
    }


def _verdict(w, row):
    """An observation with nothing left to record is given up for a withdrawal.

    One that is not listed belongs to an older state of the connector's database.
    """
    if not w.withdrawing():
        return None
    listed = {x.get("correlationId") for x in w.items(W.PATHS[row["kind"]])}
    return None if row["remote"] in listed else "conflict"


# --- looking -----------------------------------------------------------------------


# Why a revision may have to wait for another step. Anything else stops the worker.
_LATER = {
    "a later step is unreconciled",
    "exchange step still leased",
    "revision withdrawn",
}


def _look(site, life):
    """Queue what this connector or a receipt shows and no step has recorded yet.

    Returns what a person should know when nothing else is to be done.
    """
    store, org, desk = site.store, site.org, site.desk
    _compare_offers(site, life)
    kept = operations.relied_on(store, org, life)
    watched, held = operations.expecting(store, org, life), {}
    if watched:
        every = {
            path: W.items(site.connector, NAME, path, None)
            for path in (NEGOTIATIONS, TRANSFERS)
        }
        for kind, path in W.PATHS.items():
            if not kept[kind] <= {x.get("correlationId") for x in every[path]}:
                raise W.Outdated(f"this connector does not know a recorded {kind}")
    for one in watched:
        asset, rev = f"studio-{one['revision']}", one["revision"]
        items, moved = (
            [x for x in every[path] if x.get("assetId") == asset]
            for path in (NEGOTIATIONS, TRANSFERS)
        )
        try:
            _follow(site, life, one, items, moved, _named(desk, rev))
        except Conflict as exc:
            if str(exc) not in _LATER:
                raise
            held[rev] = str(exc)  # and the others go on
        # An offer that the buyer stopped answering stays open here for ever.
        old = [
            x
            for x in items
            if x.get("state") not in OVER
            and x.get("createdAt", 0) < (site.now() - GRACE) * 1000
        ]
        agreements.end(site.connector, NAME, NEGOTIATIONS, old)
    strange = _late(site, life)
    if held:
        return _told("store-refused", held, "; ".join(sorted(set(held.values()))))
    if strange:
        return _told(
            "receipt-unmatched", strange, "No record here proves the transfer."
        )
    return None


def _told(reason, revisions, error):
    out = {"kind": None, "outcome": "waiting", "reason": reason, "error": error}
    return dict(out, revisions=sorted(revisions))


def _compare_offers(site, life):
    """Refuse to go on when the connector's database is older than the records.

    Its marker is right then. It may offer what was withdrawn, or miss an offer.
    """
    for _ in range(3):
        read = must, may = operations.on_offer(site.store, site.org, life)
        listed = agreements._list(site.connector, NAME, "/v3/contractdefinitions")
        have = {x["@id"] for x in listed if x["@id"].startswith("offer-")}
        if {f"offer-{r}" for r in must} <= have <= {f"offer-{r}" for r in may}:
            return
        if read == operations.on_offer(site.store, site.org, life):
            break  # else another worker changed both in between
    raise W.Outdated("the offers on this connector are not the recorded ones")


def _current(made, last):
    """Whether this transfer was made under the newest agreement."""
    if not (_done(made) and _done(last)):
        return False
    return last["intent"] == operations.intent_after(made)


def _follow(site, life, one, items, moved, named):
    rev, made, last = one["revision"], one["negotiate"], one["transfer"]
    where = site.store, site.org
    steps = operations.history(*where, rev)["operations"]
    begun = _begun(moved, named, _mine(steps, life))
    if _open(made):
        return
    current = _current(made, last)
    if current:
        receipts = map(_moved, site.desk.ledger.about(rev))
        if any(x["transferId"] == last["remote"] for x in receipts):
            # The buyer has the file by this transfer, whatever else it began.
            operations.follow(*where, rev, "receive", life, site.now())
            return
    found = _agreement(items, begun)
    if not _done(made):
        if found is not None:
            operations.follow(*where, rev, "negotiate", life, site.now())
        return
    if begun is not None and found is not None:
        if found["correlationId"] != made["remote"]:
            # The buyer agreed again and uses that agreement now.
            _repeat(site, made)
            return
    if _open(last):
        return
    if begun is not None:
        if current:
            _repeat(site, last)  # the buyer began another transfer
        elif begun.get("contractId") == made["result"]["supplierAgreementId"]:
            operations.follow(*where, rev, "transfer", life, site.now())


def _repeat(site, step):
    why = operations.OBSERVED
    operations.retry(site.store, site.org, step["id"], why, site.now())


class _Record:
    """A former transfer, seen by the checks that a claimed step uses."""

    def __init__(self, site, revision, life, seen):
        self.site, self.revision, self.asset = site, revision, f"studio-{revision}"
        self.row, self._seen = {"epoch": life}, seen
        self.pins = operations.revision(site.store, site.org, self.revision)
        self.product = self.pins["productSha256"]
        self.connector = site.connector

    def items(self, path):
        """Read once for all receipts that wait: a partner decides how many there are."""
        if path not in self._seen:
            self._seen[path] = W.items(self.connector, NAME, path, None)
        return [x for x in self._seen[path] if x.get("assetId") == self.asset]

    steps = W.Work.steps


def _coming(w, steps, moved):
    """Whether `_follow` leads to the step that accepts a receipt for this transfer."""
    request = moved["transferId"]
    mine = {s["kind"]: s for s in steps if s["epoch"] == w.row["epoch"]}  # the newest
    last = mine.get("transfer")
    newest = last is not None and last["remote"] == request
    if _done(mine.get("receive")):
        return newest  # only its own step accepts it
    if any(s["kind"] == "withdraw" for s in steps):
        return False
    if any((s["kind"], s["remote"]) == ("transfer", request) for s in steps):
        return newest and (_open(last) or _current(mine.get("negotiate"), last))
    named = {moved["supplierTransferId"]}
    shown = [x for x in w.items(TRANSFERS) if x["@id"] in named]
    return _begun(shown, named, _mine(steps, w.row["epoch"])) is not None


def _late(site, life):
    """Accept receipts for transfers that no step can follow any more.

    The product was withdrawn, or this connector lost its state, after the buyer had
    received the file. The recorded transfer still proves what the receipt says. So it
    does when the buyer has begun another one since, or when an old copy of a request
    arrived after it. Or the buyer fetched the file once more, because its own connector
    had lost its state.

    Returns the revisions of receipts that nothing here proves.
    """
    strange, seen = set(), {}
    for raw in site.desk.ledger.waiting():
        rev, moved = parse(raw)["body"]["binding"]["pins"]["revision"], _moved(raw)
        steps = operations.history(site.store, site.org, rev)["operations"]
        if not steps:  # from before these records were restored
            strange.add(rev)
            continue
        w = _Record(site, rev, life, seen)
        if _coming(w, steps, moved):
            continue
        key = "transfer", "confirmed", moved["transferId"]
        made = [s for s in steps if (s["kind"], s["state"], s["remote"]) == key]
        try:
            body = _compare(w, made[-1], raw) if made else _fetched_again(w, raw)
        except (Refused, OfferError):
            strange.add(rev)  # it stays, and the buyer's worker keeps waiting
            continue
        if body is not None:
            site.desk.ledger.accept(body["receiptId"], raw)
    return strange


def _fetched_again(w, raw):
    """The body of a receipt for a transfer that only this connector shows.

    The records are further already, so this one stands in the ledger alone. None while
    copies and former transfers are being ended.
    """
    said, moved = _moved(raw), w.items(TRANSFERS)
    named, request = said["supplierTransferId"], said["transferId"]
    used = next((x for x in moved if x["@id"] == named), None)
    items = w.items(NEGOTIATIONS)
    # Before anything more is read: a partner decides how many receipts wait.
    ours = used is not None and used.get("correlationId") == request
    require(ours, "unknown-transfer")
    found = _agreement(items, used)
    require(found is not None, "unknown-transfer")
    own = agreements._get(w.connector, NAME, found["@id"])
    read = agreements.reads(w.connector, NAME, own)
    agreement = agreements.own(NAME, w.asset, W.until(w), own, *read)
    result = pull_checks.theirs(agreement, _copies(moved, agreement, request))
    step = {"intent": {"agreement": agreement}, "result": result, "remote": request}
    body = _compare(w, step, raw)
    agreements.end(w.connector, NAME, NEGOTIATIONS, _spare(items, own))
    spare = _spent(w, moved, step, body)
    agreements.end(w.connector, NAME, TRANSFERS, spare)
    return None if spare else body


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
    waits=("offer", "negotiate", "transfer"),
)
