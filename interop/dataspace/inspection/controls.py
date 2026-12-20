# SPDX-License-Identifier: MPL-2.0
"""Isolated live controls for signed receipts. Returns boolean flags only."""

from pathlib import Path
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .claims import Refused, sha, evidence
from .ledger import Ledger, deliver
from .signature import sign, verify, public, MAX_AGE, MAX_SKEW


def _ok(fn) -> bool:
    try:
        fn()
        return True
    except Exception:
        return False


def _refused(fn) -> bool:
    try:
        fn()
    except Refused:
        return True
    except Exception:
        return False
    return False


def _no_side_effect(out: Ledger, inb: Ledger, rid: str, n_out: int) -> bool:
    return inb.count() == 0 and out.count() == n_out and not out.marked(rid)


def controls(
    binding: dict,
    raw: bytes,
    pem: bytes,
    trusted: str,
    forbidden: set,
    now: int,
    directory: Path,
) -> dict:
    f = {}
    base = set(forbidden)
    k2 = Ed25519PrivateKey.generate()
    pem2 = public(k2)
    fp2 = sha(pem2)
    allow = base - {fp2}
    raw2 = sign(k2, binding, binding["pins"], now=now)

    def v(r, p, t, fb, n, exp=binding):
        return verify(r, exp, p, trusted=t, forbidden=fb, now=n)

    f["own_pin_accepts_own_receipt"] = _ok(lambda: v(raw, pem, trusted, base, now))
    f["foreign_signer_differs"] = fp2 != trusted
    f["foreign_valid_under_foreign_pin"] = _ok(lambda: v(raw2, pem2, fp2, allow, now))
    f["foreign_rejected_under_own_pin"] = _refused(
        lambda: v(raw2, pem2, trusted, base, now)
    ) and _refused(lambda: v(raw2, pem, trusted, base, now))
    f["disallowed_signer_rejected"] = _refused(
        lambda: v(raw2, pem2, fp2, allow | {fp2}, now)
    )

    d = Path(directory)
    out, inb = Ledger(d / "ctl-out"), Ledger(d / "ctl-in")
    rid2 = out.put(raw2, binding, pem2, trusted=fp2, forbidden=allow, now=now)
    n = out.count()
    f["disallowed_delivery_rejected"] = _refused(
        lambda: deliver(
            out, inb, rid2, binding, pem2, trusted=fp2, forbidden=allow | {fp2}, now=now
        )
    )
    f["own_pin_delivery_of_foreign_rejected"] = _refused(
        lambda: deliver(
            out, inb, rid2, binding, pem2, trusted=trusted, forbidden=base, now=now
        )
    )
    f["disallowed_no_writes_no_ack"] = _no_side_effect(out, inb, rid2, n)

    t = bytearray(raw)
    i = raw.find(b'"issuedAt":') + 11
    t[i] = ord("1") if t[i] != ord("1") else ord("2")
    f["tampered_record_rejected"] = _refused(
        lambda: v(bytes(t), pem, trusted, base, now)
    )

    edge = now + MAX_AGE - 1
    f["stale_boundary_accepted"] = _ok(lambda: v(raw2, pem2, fp2, allow, edge))
    f["stale_exact_rejected"] = _refused(
        lambda: v(raw2, pem2, fp2, allow, now + MAX_AGE)
    )
    fut_ok = sign(k2, binding, binding["pins"], now=now + MAX_SKEW)
    fut_bad = sign(k2, binding, binding["pins"], now=now + MAX_SKEW + 1)
    f["future_skew_boundary_accepted"] = _ok(lambda: v(fut_ok, pem2, fp2, allow, now))
    f["future_exact_rejected"] = _refused(lambda: v(fut_bad, pem2, fp2, allow, now))

    tr2 = dict(binding["transfer"])
    tr2["transferId"] = str(uuid4())
    try:
        b2 = evidence(binding["pins"], binding["agreement"], tr2, binding["policy"])
        f["other_binding_validated"] = b2 != binding and _ok(
            lambda: v(sign(k2, b2, b2["pins"], now=now), pem2, fp2, allow, now, b2)
        )
    except Exception:
        b2 = None
        f["other_binding_validated"] = False
    f["correct_key_other_binding_rejected"] = b2 is not None and _refused(
        lambda: v(raw, pem, trusted, base, now, b2)
    )

    out3, inb3 = Ledger(d / "ctl-out3"), Ledger(d / "ctl-in3")
    rid = out3.put(raw, binding, pem, trusted=trusted, forbidden=base, now=now)
    n3 = out3.count()
    f["committed_outbox_other_binding_rejected"] = b2 is not None and _refused(
        lambda: deliver(
            out3, inb3, rid, b2, pem, trusted=trusted, forbidden=base, now=now
        )
    )
    f["other_binding_no_writes_no_ack"] = _no_side_effect(out3, inb3, rid, n3)
    f["committed_receipt_intact"] = out3.get(rid) == raw and n3 == 1

    f["all_passed"] = all(f.values())
    return {k: bool(x) for k, x in f.items()}
