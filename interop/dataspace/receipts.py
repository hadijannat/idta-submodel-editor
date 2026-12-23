# SPDX-License-Identifier: MPL-2.0
"""How a receipt gets from the buyer's worker to the supplier's.

The supplier keeps a receipt once the pinned key signed it just now. Its worker then
compares it with its own records, and only that accepts it. The buyer waits until then.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import wire
from inspection.claims import Refused, canonical, parse
from inspection.ledger import MAX_RAW, Ledger
from transport import TransportError

_ID = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Desk:
    """The supplier's end. It never says why a receipt is refused."""

    ledger: Ledger
    pem: bytes
    trusted: str
    forbidden: frozenset  # the supplier's own keys: never a valid buyer
    now: Callable[[], int] = field(default=lambda: int(time.time()))

    def take(self, raw: bytes) -> dict:
        """Keep one receipt. Sent again, it changes nothing."""
        trust = dict(trusted=self.trusted, forbidden=self.forbidden)
        rid = self.ledger.take(raw, self.pem, **trust, now=self.now())
        return self.look(rid)

    def look(self, rid: str) -> dict | None:
        """The receipt held under this id and whether it was accepted."""
        if not isinstance(rid, str) or not _ID.fullmatch(rid):
            return None
        raw = self.ledger.get(rid)
        if raw is None:
            return None
        state = "accepted" if self.ledger.marked(rid) else "held"
        return {"state": state, "receipt": parse(raw)}


def answer(got) -> tuple[str, bytes] | None:
    """The state and the exact bytes in what the supplier's end returned."""
    if got is None:
        return None
    if (
        not isinstance(got, dict)
        or set(got) != {"state", "receipt"}
        or got["state"] not in ("held", "accepted")
        or not isinstance(got["receipt"], dict)
    ):
        raise Refused("answer")
    try:
        return got["state"], canonical(got["receipt"])
    except (RecursionError, UnicodeEncodeError):
        raise Refused("answer") from None


# --- between two companies ------------------------------------------------------------


def counter(desk: Desk):
    """What the supplier's listener answers. A refusal has no reason in it."""

    def answered(method, path, headers, body):
        if (method, path) == ("POST", "/receipts"):
            if headers.get_content_type() != "application/json":
                return (415,)
            try:
                got = desk.take(body)
            except Refused as exc:
                return (503,) if str(exc) == "full" else (422,)  # later, or never
        elif method == "GET" and path.startswith("/receipts/") and not body:
            got = desk.look(path.removeprefix("/receipts/"))
        else:
            return (404,)
        if got is None:
            return (404,)
        return 200, "application/json", canonical(got)

    return answered


def listen(desk, where, cert, key) -> wire.Listener:
    tls = wire.certificate(cert, key)
    return wire.Listener(where, counter(desk), tls, limit=MAX_RAW).start()


@dataclass(frozen=True)
class Far:
    """The supplier's end as the buyer's worker sees it. The same calls as `Desk`."""

    url: str
    ca: str | None = None

    def _ask(self, method, path, body=b""):
        head = {"Content-Type": "application/json"} if body else {}
        more = dict(headers=head, ca=self.ca, limit=2 * MAX_RAW)
        status, _, raw = wire.ask(wire.base(self.url), method, path, body, **more)
        if status == 404 and method == "GET":
            return None
        if status == 422:
            raise Refused("refused by the supplier")
        if status != 200:
            raise TransportError(f"receipt -> HTTP {status}")
        return parse(raw)

    def take(self, raw: bytes) -> dict:
        return self._ask("POST", "/receipts", raw)

    def look(self, rid: str) -> dict | None:
        if not _ID.fullmatch(rid):
            raise Refused("receipt-id")
        return self._ask("GET", f"/receipts/{rid}")
