# SPDX-License-Identifier: MPL-2.0
"""What may be said about a revision, from its recorded steps alone.

Every stage stands for itself: being stored says nothing about being offered. A stage
is `confirmed` only if its own step was, in the connector lifetime that still runs.
"""

from __future__ import annotations

from . import operations
from .store import Conflict, Store, check_digest, scope

# The stage a person sees, and the step whose evidence proves it. A transfer counts
# once the received bytes were compared, not when a connector reports completion.
STAGES = (
    ("stored", "store"),
    ("discoverable", "discover"),
    ("offered", "offer"),
    ("negotiated", "negotiate"),
    ("transferred", "receive"),
    ("verified", "inspect"),
    ("withdrawn", "withdraw"),
)
_WORDS = {
    "requested": "waiting",
    # A request was or may have been sent, and its result is not known yet.
    "prepared": "reconciling",
    "bound": "reconciling",
    "confirmed": "confirmed",
    "conflict": "failed",
    "rejected": "failed",
    "remote_lost": "lost",
    "superseded": "replaced",
}
# Steps that live in the connectors, which forget everything when they restart.
_VOLATILE = ("offer", "negotiate", "transfer")
# How a registration ends whose result nobody recorded.
_GIVEN_UP = ("blocked", "confirmed", "retired", "superseded")


def _registered(c, org: str, revs: list[str]) -> tuple[str | None, set[str], set[str]]:
    """Who has the one registry entry of a product, as far as the records say.

    Returns the revision last confirmed there, those that may have written since then,
    and those that gave up such a write, so that nobody can tell what stands there.
    """
    rows = c.execute(
        "SELECT o.id, o.revision, o.kind, e.event FROM operations o"
        " JOIN events e ON e.org=o.org AND e.id=o.id"
        " WHERE o.org=? AND o.kind IN ('discover','withdraw')"
        f" AND o.revision IN ({operations._marks(revs)}) ORDER BY e.seq",
        (org, *revs),
    ).fetchall()
    for oid in {r[0] for r in rows}:
        operations.current(c, org, oid)  # replays the events it is about to trust
    holder: str | None = None
    open_: set[str] = set()
    unsure: set[str] = set()
    for _, rev, kind, event in rows:
        if kind == "discover" and event == "claimed":
            open_.add(rev)
        elif kind == "discover" and event == "confirmed":
            holder, open_, unsure = rev, set(), set()
        elif rev in open_ and event in _GIVEN_UP:
            # Also `confirmed`, which is a withdrawal here.
            open_.discard(rev)
            unsure.add(rev)
    return holder, open_, unsure


def _facts(c, org: str, revs: list[str]) -> dict:
    """What all revisions of one product have in common."""
    stored, begun = operations._writes(c, org, revs)
    top = operations.latest(c, org, revs)
    writing = c.execute(
        "SELECT 1 FROM operations JOIN outbox USING (org, id) WHERE org=?"
        f" AND kind='store' AND revision IN ({operations._marks(revs)}) LIMIT 1",
        (org, *revs),
    ).fetchone()
    return {
        "stored": stored,
        "begun": begun,
        "writing": writing is not None,
        "registered": _registered(c, org, revs),
        "top": None if top is None else top["revision"],
    }


def progress(store: Store, org: str, revision: str) -> dict:
    """The stages of one revision, and what a person can do about it now."""
    return several(store, org, [revision])[0]


def several(store: Store, org: str, revisions: list[str]) -> list[dict]:
    """The same for many. Their products are read once each."""
    org = scope(org)
    known: dict[str, dict] = {}
    with store.tx(False) as c:
        epoch = operations.current_epoch(c, org)
        for revision in revisions:
            if check_digest(revision) not in known:
                revs = operations.family(c, org, revision)
                known |= dict.fromkeys(revs, _facts(c, org, revs))
        return [_one(c, org, r, epoch, known[r]) for r in revisions]


def _state(step: dict, revision: str, epoch, facts, withdrawal) -> str:
    state, kind = _WORDS[step["state"]], step["kind"]
    over = withdrawal is not None and withdrawal["state"] == "confirmed"
    if state == "replaced" and withdrawal and step["updated"] >= withdrawal["created"]:
        return "ended" if over else "reconciling"
    if state == "replaced" and kind in ("transfer", "receive"):
        # The request before it is being repeated.
        return "waiting" if step["epoch"] == epoch else "lost"
    if state == "replaced":  # its own write may still be what stands there
        if kind == "store" and revision in facts["begun"]:
            return "reconciling" if facts["writing"] else "lost"
        if kind == "discover" and revision in facts["registered"][2]:
            return "lost"
    if state != "confirmed":
        return state
    if kind == "transfer":  # the bytes have not been compared
        if withdrawal is None:
            return "waiting"
        return "ended" if over else "reconciling"  # and they will not be
    if kind == "store":
        if facts["stored"] != revision:
            return "replaced"
        if not facts["begun"]:
            return state
        # Another write was not concluded. If no step will do that, a person must.
        return "reconciling" if facts["writing"] else "lost"
    if kind in ("discover", "offer") and withdrawal is not None:
        if kind == "offer" or facts["registered"][0] == revision:
            return "ended" if over else "reconciling"
    if kind == "discover":
        holder, others, unsure = facts["registered"]
        if holder != revision:
            return "replaced"
        if others - {revision}:
            return "reconciling"
        return "lost" if unsure else state
    if kind in _VOLATILE and step["epoch"] != epoch:
        return "lost"
    return state


def _one(c, org: str, revision: str, epoch, facts: dict) -> dict:
    steps = operations._steps(c, org, revision)
    withdrawal = next((s for s in steps if s["kind"] == "withdraw"), None)
    again = {} if withdrawal else _repeatable(steps, epoch)
    stages = []
    for name, kind in STAGES:
        kinds = ("receive", "transfer") if kind == "receive" else (kind,)
        mine = [s for s in steps if s["kind"] in kinds]
        step = _last(mine, epoch) if mine else None
        if step is not None and step["state"] == "superseded":
            # A repetition that never ran does not undo what an earlier one left.
            holds = {"store": facts["stored"], "discover": facts["registered"][0]}
            if holds.get(kind) == revision:
                # The last one that ran, whatever its result: a refusal counts.
                ran = [s for s in mine if s["state"] != "superseded"]
                step = _last(ran, epoch)
        stage: dict = {"stage": name, "state": "none"}
        if step is not None:
            stage |= {
                "state": _state(step, revision, epoch, facts, withdrawal),
                "at": step["updated"],
                "operation": step["id"],
                "attempt": step["attempt"],
                "evidence": step["result"] if step["state"] == "confirmed" else None,
            }
            if name in again:
                stage["retry"] = again[name]
        stages.append(stage)
    registered = any(s["kind"] == "discover" for s in steps)
    return {
        "revision": revision,
        "stages": stages,
        "current": facts["top"] == revision,
        "canWithdraw": registered and withdrawal is None,
        "until": operations.access_end(c, org, revision),
    }


def _repeatable(steps: list[dict], epoch: str | None) -> dict[str, str]:
    """The requests a person may repeat, because the exchange ended at the last one.

    If a transfer or a download was refused, the agreement may be what is not honoured
    any more, so it can be asked for again as well.
    """
    asked = [
        s
        for s in steps
        if s["epoch"] == epoch and s["kind"] in ("negotiate", "transfer", "receive")
    ]
    if not asked or asked[-1]["state"] != "rejected":
        return {}
    last = {s["kind"]: s["id"] for s in asked}
    if asked[-1]["kind"] == "negotiate":
        return {"negotiated": last["negotiate"]}
    return {"negotiated": last["negotiate"], "transferred": last["transfer"]}


def _last(steps: list[dict], epoch: str | None) -> dict:
    """The newest one, but one of this connector lifetime before any other."""
    return sorted(steps, key=lambda s: s["epoch"] == epoch)[-1]


def revisions(store: Store, org: str) -> list[str]:
    """Every revision that was ever handed to the exchange, newest first."""
    with store.tx(False) as c:
        rows = c.execute(
            "SELECT revision FROM revisions WHERE org=? ORDER BY created DESC, revision",
            (scope(org),),
        ).fetchall()
    return [r[0] for r in rows]


def ask_again(store: Store, org: str, operation: str, why: dict, at: int) -> str:
    """A person asks again after a connector ended a negotiation or a transfer."""
    if not why.get("reason"):
        raise Conflict("invalid reason")
    return operations.retry(store, org, operation, why, at)
