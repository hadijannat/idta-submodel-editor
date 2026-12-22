# SPDX-License-Identifier: MPL-2.0
"""Live receipt qualification. Usage: python qualify_receipt.py --fixture F --kit K --output O"""

import argparse
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from cryptography.hazmat.primitives import serialization as ser
from jwt.algorithms import RSAAlgorithm

import offers
import repository as R
import qualify_pull as Q
from qualify_pull import need, FIX
from inspection.box import Buyer
from inspection.controls import controls
from inspection import claims, signature as SG
from inspection.ledger import Ledger, deliver


def sha(b):
    return hashlib.sha256(b).hexdigest()


def refused(f):
    """The reason, or None if it was accepted."""
    try:
        f()
    except claims.Refused as e:
        return str(e)
    return None


def denied(f):
    return refused(f) is not None


def supplier_forbidden(root):
    jwk = json.loads((Path(root) / "keys/supplier/supplier.public.json").read_bytes())
    k = RSAAlgorithm.from_jwk(jwk)
    need(
        hasattr(k, "public_numbers") and not hasattr(k, "private_numbers"),
        "supplier key public",
    )
    spki = ser.PublicFormat.SubjectPublicKeyInfo
    return {
        sha(k.public_bytes(ser.Encoding.DER, spki)),
        sha(k.public_bytes(ser.Encoding.PEM, spki)),
    }


def main(fixture, kit: Path, out: Path):
    out = Path(out)
    need(not os.path.lexists(out), "output must not exist")
    pr = (FIX / f"{fixture}.aasx").read_bytes()
    order = (FIX / f"{fixture.split('-')[1]}.request.json").read_bytes()
    with tempfile.TemporaryDirectory(prefix="receipt-") as tmp:
        return _run(pr, order, fixture, kit, out, Path(tmp))


def _run(pr, order, fixture, kit, out, keep):
    os.chmod(keep, 0o700)
    ob_dir, ib_dir, st = keep / "outbox", keep / "inbox", {}
    with Buyer(kit, order) as buyer:  # before live delivery, exact FIX order bytes
        pins = buyer.candidate(pr)
        rb = R.readback.inspect_receipt(pr, "aasx", order)
        need(
            isinstance(pins, dict) and pins == claims.snapshot(order, pr, rb),
            "pins vs readback",
        )
        pem, trusted = buyer.public_pem, buyer.trusted
        need(trusted == sha(pem), "pinned buyer key")

        def callback(*, agreement, transfer, received, revision, product, root):
            need(
                received == pr and product == sha(pr) and revision == sha(order + pr),
                "received mismatch",
            )
            forb = supplier_forbidden(root)
            need(trusted not in forb, "buyer key equals supplier key")
            pol = offers.specifications(revision, product)["policydefinitions"]
            exp = claims.evidence(
                pins,
                *claims.shared(agreement, transfer),
                {k: v for k, v in pol.items() if k != "@context"},
            )
            res = buyer.inspect(received, exp)
            insp, env = res["inspection"], res["envelope"]
            need(claims.snapshot(order, received, insp) == pins, "inspection snapshot")
            chg = bytearray(received)
            chg[len(chg) // 2] ^= 0x01
            chg = bytes(chg)
            need(
                len(chg) == len(pr) and chg != pr and sha(chg) != sha(pr),
                "changed product",
            )
            need(exp["pins"]["productSha256"] == sha(pr), "pinned product")
            changed_product = buyer.expect_refusal(chg, exp) == "received-digest"
            size = exp["pins"]["size"] + 1
            bad_pins = dict(exp, pins={**exp["pins"], "size": size})
            changed_pins = buyer.expect_refusal(received, bad_pins) == "pins-mismatch"
            # An order the buyer never placed: the vault does not have it.
            other = dict(exp, pins={**exp["pins"], "orderSha256": sha(order + b"x")})
            changed_order = (
                refused(lambda: buyer.inspect(received, other))
                == "inspection: order-not-held"
            )
            raw = claims.canonical(env)
            now = int(time.time())
            kw = dict(trusted=trusted, forbidden=forb, now=now)
            body = SG.verify(raw, exp, pem, **kw)
            ob, ib = Ledger(ob_dir), Ledger(ib_dir)
            rid = ob.put(raw, exp, pem, **kw)
            try:
                deliver(ob, ib, rid, exp, pem, drop_ack=True, **kw)
                lost = False
            except TimeoutError:
                lost = True
            need(
                lost and ib.get(rid) == raw and not ob.marked(rid),
                "lost ack after commit",
            )
            ob, ib = Ledger(ob_dir), Ledger(ib_dir)  # reopen
            need(
                deliver(ob, ib, rid, exp, pem, **kw) == rid and ob.marked(rid), "adopt"
            )
            need(deliver(ob, ib, rid, exp, pem, **kw) == rid, "replay")
            wrong = (
                dict(exp, transfer={**exp["transfer"], "transferId": "wrong"})
                if isinstance(exp.get("transfer"), dict)
                else {**exp, "x": 1}
            )
            bad = bytearray(raw)
            i = raw.index(env["signature"].encode())
            bad[i] = ord("0" if bad[i] != ord("0") else "1")
            flags = {
                "lostAck": True,
                "adopted": True,
                "replayed": True,
                "wrongExpectedDenied": denied(
                    lambda: deliver(ob, ib, rid, wrong, pem, **kw)
                ),
                "alteredDenied": denied(lambda: ib.put(bytes(bad), exp, pem, **kw)),
                "forbiddenSignerDenied": denied(
                    lambda: deliver(
                        ob,
                        ib,
                        rid,
                        exp,
                        pem,
                        trusted=trusted,
                        forbidden=forb | {trusted},
                        now=now,
                    )
                ),
                "supplierForbidden": trusted not in forb,
                "changedProductRefused": changed_product,
                "changedOrderRefused": changed_order,
                "changedPinsRefused": changed_pins,
            }
            flags.update(controls(exp, raw, pem, trusted, forb, now, keep))
            need(all(flags.values()), "receipt flags")
            need(ob.count() == ib.count() == 1, "one row each")
            st.update(rid=rid, raw=raw)
            return {
                "receiptId": rid,
                "receiptSha256": sha(raw),
                "body": body,
                "envelope": env,
                "publicPem": pem.decode("ascii"),
                "trusted": trusted,
                "flags": flags,
            }

        ev = Q.main(fixture, None, on_transfer=callback)
    need(
        isinstance(ev, dict) and isinstance(ev.get("receipt"), dict) and "rid" in st,
        "receipt evidence",
    )
    ob, ib = Ledger(ob_dir), Ledger(ib_dir)
    pres = (
        ob.get(st["rid"]) == ib.get(st["rid"]) == st["raw"]
        and ob.count() == ib.count() == 1
        and ob.marked(st["rid"])
    )
    need(pres, "ledger after withdrawal")
    ev["receipt"]["flags"]["preservedAfterWithdrawal"] = True
    data = json.dumps(ev, sort_keys=True, indent=2).encode()
    fd = os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return ev


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "--fixture",
        required=True,
        choices=["one-json", "one-xml", "five-json", "five-xml"],
    )
    p.add_argument("--kit", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args()
    main(a.fixture, a.kit, a.output)
    print(json.dumps({"ok": True, "output": str(a.output)}))
