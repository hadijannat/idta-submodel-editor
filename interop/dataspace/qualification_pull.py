# SPDX-License-Identifier: MPL-2.0
"""Online-in-lab pull qualification: auth, proof binding, replay, retirement."""

import hashlib
import hmac
import os
import secrets
import time
import types
from unittest import mock

import delivery
import pull_checks
from offers import OfferError, _need

ZIP = b"PK\x03\x04"


def _other(h):
    return hashlib.sha256(h.encode()).hexdigest()


def _shifted(off):
    real = time.time
    return mock.patch.object(
        delivery, "time", types.SimpleNamespace(time=lambda: real() + off)
    )


def _unmark(root, rev, prod):
    """Under lock: drop marker (fsync), keep staged blob."""
    d = delivery._locked(root, rev)
    try:
        en, wd = delivery._state(d, prod)
        _need(en and not wd, "pre-unmark state")
        _need(delivery._reg(d, prod + ".aasx") is not None, "staged blob")
        os.unlink(delivery.MARK, dir_fd=d)
        os.fsync(d)
        en, wd = delivery._state(d, prod)
        _need(not en and not wd, "unmarked state")
        _need(delivery._reg(d, prod + ".aasx") is not None, "blob kept")
    finally:
        os.close(d)


def _restore(root, rev, prod, verified):
    delivery.stage(root, rev, prod, verified)
    d = delivery._locked(root, rev)
    try:
        en, wd = delivery._state(d, prod)
        _need(en and not wd, "restored state")
    finally:
        os.close(d)


def _deny(r, code, leaks, what):
    st, h, body = r
    _need(st == code, what)
    _need(isinstance(body, bytes) and len(body) <= 4096, what)
    for s in leaks:
        _need(not s or s not in body, what + " leak")
    hd = pull_checks._headers(h)
    _need(
        hd.get("cache-control") == "no-store"
        and hd.get("x-content-type-options") == "nosniff",
        what,
    )
    _need(
        body == b"denied\n"
        and hd.get("content-type", "").split(";")[0] == "text/plain",
        what,
    )
    return st


def _tombstone(root, rev, prod):
    """Atomic tombstone publish while the marker is still present."""
    d = delivery._locked(root, rev)
    try:
        en, wd = delivery._state(d, prod)
        _need(en and not wd, "pre-retire state")
        delivery._publish(d, delivery.TOMB, prod.encode())
        en, wd = delivery._state(d, prod)
        _need(en and wd, "tombstone with marker")
    finally:
        os.close(d)


def exercise(t, root, secret, rev, prod, verified: bytes, on_receive=None):
    _need(isinstance(secret, pull_checks.Secret), "token")
    _need(isinstance(verified, bytes) and verified, "verified")
    keys, tok = root / "keys", secret.reveal()
    alt = secrets.token_urlsafe(32)
    base = [tok.encode(), alt.encode(), ZIP, verified[:256]]
    ev = {}

    def pr(r=rev, p=prod, role="buyer", k=None):
        return delivery.proof(keys, k or tok, r, p, role=role)

    try:
        ev["missingAuth"] = _deny(
            t.request("GET", delivery.AUD, b"", {}), 401, base, "missing auth"
        )
        ev["tokenOnly"] = _deny(delivery.fetch(t, tok), 403, base, "token only")
        with _shifted(120):
            fut = pr()
        with _shifted(-120):
            old = pr()
        for name, p in (
            ("deniedKey", pr(role="denied")),
            ("wrongDigest", pr(p=_other(prod))),
            ("otherRevision", pr(r=_other(rev))),
            ("otherToken", pr(k=alt)),
            ("futureIssue", fut),
            ("expired", old),
        ):
            ev[name] = _deny(delivery.fetch(t, tok, p), 403, base + [p.encode()], name)
        _unmark(root, rev, prod)
        try:
            p = pr()
            ev["unmarkedStaged"] = _deny(
                delivery.fetch(t, tok, p), 403, base + [p.encode()], "unmarked"
            )
        finally:
            _restore(root, rev, prod, verified)
        body, _ = pull_checks.receive(t, keys, secret, rev, prod, len(verified))
        _need(hmac.compare_digest(body, verified), "bytes")
        ev["strictReceive"] = 200
        p = pr()
        st, _, b = delivery.fetch(t, tok, p)
        _need(
            st == 200 and isinstance(b, bytes) and hmac.compare_digest(b, verified),
            "fresh proof",
        )
        ev["freshProof"] = st
        ev["replay"] = _deny(
            delivery.fetch(t, tok, p), 403, base + [p.encode()], "replay"
        )
        if on_receive is not None:
            on_receive(body)
        _tombstone(root, rev, prod)
        p = pr()
        ev["tombstoneWithMarker"] = _deny(
            delivery.fetch(t, tok, p), 403, base + [p.encode()], "midway retire"
        )
        delivery.retire(root, rev, prod)
    except OfferError:
        raise
    except Exception:
        raise OfferError("qualification failed") from None
    finally:
        tok = alt = None
    return body, {
        "sha256": prod,
        "size": len(verified),
        "statuses": ev,
        "retiredMidway": True,
    }


def after_retire(t, root, secret, rev, prod) -> dict:
    _need(isinstance(secret, pull_checks.Secret), "token")
    keys, tok = root / "keys", secret.reveal()
    ev = {}
    try:
        d = delivery._locked(root, rev)
        try:
            en, wd = delivery._state(d, prod)
        finally:
            os.close(d)
        _need(wd and not en, "retired state")
        p = delivery.proof(keys, tok, rev, prod)
        leaks = [tok.encode(), p.encode(), ZIP]
        ev["freshProof"] = _deny(delivery.fetch(t, tok, p), 403, leaks, "after retire")
        ev["tokenOnly"] = _deny(
            delivery.fetch(t, tok), 403, leaks, "after retire token"
        )
    except OfferError:
        raise
    except Exception:
        raise OfferError("post-retire check failed") from None
    finally:
        tok = None
    return {
        "revision": rev,
        "sha256": prod,
        "withdrawn": True,
        "enabled": False,
        "statuses": ev,
    }
