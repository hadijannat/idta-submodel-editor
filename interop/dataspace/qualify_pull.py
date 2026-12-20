# SPDX-License-Identifier: MPL-2.0
"""Live PULL qualification. Usage: python qualify_pull.py [--fixture F] [--output-dir D]"""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path


import runtime
import preflight
import offers
import agreements
import transfers
import delivery
import storage as S
import repository as R
import registry as G
from offers import OfferError
from transport import TransportError
from qualification_pull import exercise, after_retire
from qualify_agreements import check_retired

TP = "http://buyer:8188/management/v3/transferprocesses"
FIX = Path(__file__).resolve().parents[2] / "backend/tests/fixtures/p402"


def need(c, m):
    if c is not True:
        raise SystemExit(json.dumps({"ok": False, "fail": m}, separators=(",", ":")))


def sha(b):
    return hashlib.sha256(b).hexdigest()


def digest(v):
    return sha(json.dumps(v, sort_keys=True, separators=(",", ":")).encode())


def nagr(t, role):
    return len(agreements._list(t, role, agreements._AGR))


def main(fixture, outdir, *, on_transfer=None):
    out = Path(outdir) if outdir else None
    need(out is None or not out.exists(), "output dir must be new")
    pr = (FIX / f"{fixture}.aasx").read_bytes()
    order = (FIX / f"{fixture.split('-')[1]}.request.json").read_bytes()
    rev, prod = sha(order + pr), sha(pr)
    ev = {"fixture": fixture, "revision": rev, "productSha256": prod}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        with S.Storage(tmp / "storage") as st:
            s, back = R.store(st.t, pr, order)
            need(back == pr and s["sha256"] == prod, "storage readback")
            env = R.readback.read_product(
                back, "aasx", R.readback.inspect_receipt(back, "aasx", order)["target"]
            ).environment
            want = G.descriptor(env, rev)
            G.register(st.t, want)
            need(isinstance(G.discover(st.t, want), dict), "dtr lookup")
            need(G.verify_denied(st.t, want) is True, "dtr denied")
            ev["storage"] = {
                "orderSha256": s["orderSha256"],
                "registered": True,
                "readback": s,
            }
            with runtime.Lab(tmp / "run") as lab:
                t, root = lab.t, lab.root
                need(preflight.verify(t).get("ok") is True, "preflight")
                delivery.stage(root, rev, prod, back)
                off = offers.offer(t, rev, prod)
                rj = agreements.reject_known(t, off)
                need(isinstance(rj, dict) and rj.get("state") == "TERMINATED", "reject")
                need(nagr(t, "denied") == 0, "denied agreement")
                a = agreements.negotiate(t, off, journal=tmp / "buyer.intent")
                need(isinstance(a, dict), "agreement")
                real, posts, drop = t.request, {"n": 0}, {"armed": True}
                seen = {"id": None}

                def req(m, u, b=b"", h=None):
                    r = real(m, u, b, h)
                    if m == "POST" and u == TP:
                        posts["n"] += 1
                        if drop["armed"] and r[0] in (200, 201):
                            drop["armed"] = False
                            try:
                                seen["id"] = json.loads(r[2])["@id"]
                            except Exception:
                                seen["id"] = None
                            raise TransportError("simulated lost ACK")
                    return r

                t.request = req
                j = tmp / "transfer.intent"
                try:
                    transfers.authorize(t, a, journal=j)
                    need(False, "lost ACK not surfaced")
                except OfferError as e:
                    need("unknown" in str(e).lower(), "not unknown-outcome")
                except TransportError:
                    need(False, "raw TransportError leaked")
                need(drop["armed"] is False, "ACK never dropped")
                s1, sec = transfers.authorize(t, a, journal=j, reconcile_only=True)
                s2, _ = transfers.authorize(t, a, journal=j, reconcile_only=True)
                t.request = real
                need(s1 == s2 and posts["n"] == 1, "transfer reconcile")
                tid = s1["transferId"]
                need(seen["id"] is not None and tid == seen["id"], "accepted id")
                for role, kind in (("buyer", "CONSUMER"), ("supplier", "PROVIDER")):
                    hs = [
                        x
                        for x in agreements._list(t, role, "/v3/transferprocesses")
                        if x.get("assetId") == a["assetId"]
                    ]
                    need(len(hs) == 1 and hs[0].get("type") == kind, f"{kind} unique")
                jr = json.loads(j.read_bytes())
                need(
                    jr.get("state") == "bound"
                    and jr.get("identity") == tid
                    and jr.get("intent") == {"operation": "transfer", "agreement": a},
                    "journal pin",
                )
                rc = {}

                def cb(body):
                    rc["r"] = on_transfer(
                        agreement=a,
                        transfer=s1,
                        received=body,
                        revision=rev,
                        product=prod,
                        root=root,
                    )

                pulled, pe = exercise(
                    t,
                    root,
                    sec,
                    rev,
                    prod,
                    back,
                    on_receive=cb if on_transfer is not None else None,
                )
                need(pulled == pr, "pulled bytes")
                ag0 = {r: nagr(t, r) for r in ("buyer", "supplier", "denied")}
                need(
                    ag0 == {"buyer": 1, "supplier": 1, "denied": 0}, "agreement counts"
                )
                delivery.retire(root, rev, prod)
                need(offers.withdraw(t, rev, prod) is True, "withdraw")
                ar = after_retire(t, root, sec, rev, prod)
                need(check_retired(t, off) == "retired:ok", "fresh negotiation")
                need(
                    offers._catalog(t, "buyer", rev, prod) is None, "offer still listed"
                )
                sid = s1["supplierTransferId"]
                tp, cut = {"n": 0}, {"armed": True}

                def treq(m, u, b=b"", h=None):
                    r = real(m, u, b, h)
                    if m == "POST" and u.endswith(
                        f"/transferprocesses/{sid}/terminate"
                    ):
                        tp["n"] += 1
                        if cut["armed"] and r[0] == 204:
                            cut["armed"] = False
                            raise TransportError("simulated lost terminate reply")
                    return r

                t.request = treq
                try:
                    transfers.stop(t, a, s1)
                except OfferError:
                    pass
                stopped = transfers.stop(t, a, s1)
                repeated = transfers.stop(t, a, s1)
                t.request = real
                need(cut["armed"] is False and tp["n"] == 1, "terminate posts")
                need(
                    stopped["state"] == repeated["state"] == "TERMINATED"
                    and repeated["terminatedNow"] is False
                    and stopped["edrPresent"] is False,
                    "terminal confirmation",
                )
                need(
                    after_retire(t, root, sec, rev, prod) == ar,
                    "withdrawal still enforced after termination",
                )
                G.withdraw(st.t, want)
                need(G._get(st.t, want["id"], G.OWNER) is None, "registry withdrawal")
                del sec
                ag1 = {r: nagr(t, r) for r in ag0}
                need(ag1 == ag0, "duplicate agreement after withdrawal")
                ev.update(
                    offerId=off["offerId"],
                    denied={"state": rj["state"], "agreements": 0},
                    agreements=ag1,
                    ids={
                        k: a[k]
                        for k in (
                            "agreementId",
                            "buyerAgreementId",
                            "supplierAgreementId",
                            "buyerNegotiationId",
                            "supplierNegotiationId",
                            "assetId",
                        )
                    },
                    agreementSha256=digest(a),
                    transfer=s1,
                    transferPosts=posts["n"],
                    acceptedIdMatched=(seen["id"] == s1["transferId"]),
                    terminatePosts=tp["n"],
                    lostTerminateAck=not cut["armed"],
                    newNegotiationAfterWithdrawal="TERMINATED",
                    lostAck="OfferError",
                    pull=pe,
                    afterRetire=ar,
                    terminal=stopped,
                    withdrawn=True,
                )
    if out:
        out.mkdir(parents=True)
        (out / f"{fixture}.aasx").write_bytes(pulled)
        (out / "order.json").write_bytes(order)
    ev["ok"] = True
    if on_transfer is not None:
        ev["receipt"] = rc.get("r")
    else:
        print(json.dumps(ev, sort_keys=True, separators=(",", ":")))
    return ev


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "--fixture",
        default="one-json",
        choices=["one-json", "one-xml", "five-json", "five-xml"],
    )
    p.add_argument("--output-dir")
    x = p.parse_args()
    main(x.fixture, x.output_dir)
