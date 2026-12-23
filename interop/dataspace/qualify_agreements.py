# SPDX-License-Identifier: MPL-2.0
"""Qualify agreements.py on a fresh runtime.Lab. Usage: python qualify_agreements.py"""

import hashlib
import json
import tempfile
from pathlib import Path
import runtime
import preflight
import offers
import agreements
from offers import OfferError
from transport import TransportError

NEG = "http://buyer:8188/management/v3/contractnegotiations"


def need(c, m):
    if not c:
        raise SystemExit(json.dumps({"ok": False, "fail": m}, separators=(",", ":")))


def digest(v):
    s = json.dumps(v, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode()).hexdigest()


def count(t, role, kind):
    r = t.management(
        role, "POST", f"/v3/{kind}/request", preflight.QUERY, expected=(200,)
    )
    need(isinstance(r, list), f"{role} {kind} list")
    return len(r)


def counts(t, role):
    return {
        k: count(t, role, k) for k in ("contractnegotiations", "contractagreements")
    }


def check_retired(t, off, agreed=1):
    """After withdrawal, a correct buyer request must TERMINATE with no agreement.
    `agreed` is how many agreements the lab holds, before and after.
    Returns a parent-safe status string only; never exposes errorDetail."""
    import time

    roles = ("buyer", "supplier", "denied")

    def ags():
        return {
            r: {x["@id"] for x in agreements._list(t, r, agreements._AGR)}
            for r in roles
        }

    try:
        pre = ags()
        if [len(pre[r]) for r in roles] != [agreed, agreed, 0]:
            return "retired:fail:precount"
        ack = agreements._m(
            t, "buyer", "POST", agreements._NEG, agreements.request(off)
        )
        if not (isinstance(ack, dict) and ack.get("@type") == "IdResponse"):
            return "retired:fail:ack"
        nid = ack.get("@id")
        n = agreements._settle(t, "buyer", nid, time.monotonic() + 40)
        if not isinstance(n, dict) or n.get("state") != "TERMINATED":
            return "retired:fail:state"
        if n.get("contractAgreementId") is not None:
            return "retired:fail:agreement"
        post = ags()
        if post != pre or [len(post[r]) for r in roles] != [agreed, agreed, 0]:
            return "retired:fail:agreements"
        return "retired:ok"
    except Exception:
        return "retired:fail:error"


def main(direct: bool = False):
    fix = Path(__file__).resolve().parents[2] / "backend/tests/fixtures/p402"
    pr = (fix / "one-json.aasx").read_bytes()
    o = (fix / "json.request.json").read_bytes()
    rev, prod = hashlib.sha256(o + pr).hexdigest(), hashlib.sha256(pr).hexdigest()
    ev = {"revision": rev, "productSha256": prod}
    with tempfile.TemporaryDirectory() as tmp, runtime.Lab(Path(tmp) / "run") as lab:
        t, root = lab.t, Path(tmp)
        need(preflight.verify(t).get("ok") is True, "preflight")
        off = offers.offer(t, rev, prod)
        ev["offerId"] = off["offerId"]

        rj = agreements.reject_known(t, off)
        dc = counts(t, "denied")
        st = rj.get("state") if isinstance(rj, dict) else None
        need(st == "TERMINATED", f"denied state {st}")
        need(dc["contractagreements"] == 0, "denied agreement")
        ev["denied"] = {"state": st, "agreements": dc["contractagreements"]}

        real, posts, drop = t.request, {"n": 0}, {"armed": not direct}

        def req(m, u, b=b"", h=None):
            r = real(m, u, b, h)
            if m == "POST" and u == NEG:
                posts["n"] += 1
                if drop["armed"] and r[0] == 200:
                    drop["armed"] = False
                    raise TransportError("simulated lost ACK")
            return r

        t.request = req
        j = root / "buyer.intent"
        f = None
        if direct:
            try:
                f = agreements.negotiate(t, off, journal=j)
            except (OfferError, TransportError):
                need(False, "direct negotiate failed")
            need(isinstance(f, dict), "direct result")
            ev["direct"] = "FINALIZED"
        else:
            try:
                agreements.negotiate(t, off, journal=j)
                need(False, "lost ACK not surfaced")
            except OfferError as e:
                need("unknown" in str(e).lower(), "error not unknown-outcome")
                ev["lost_ack"] = "OfferError"
            except TransportError:
                need(False, "raw TransportError leaked")
            need(drop["armed"] is False, "ACK never dropped")

        a = agreements.negotiate(t, off, journal=j, reconcile_only=True)
        b = agreements.negotiate(t, off, journal=j, reconcile_only=True)
        need(isinstance(a, dict) and a == b, "reconcile not idempotent")
        if direct:
            need(a == f, "replay differs from direct result")
        need(a["offerId"] == off["offerId"] and a["assetId"] == off["assetId"], "ids")
        need("@id" not in a["policy"], "volatile policy @id")

        bad = offers.catalog_offer(
            t.management("buyer", "POST", "/v3/catalog/request", preflight.CAT_REQ),
            rev,
            prod,
        )
        need(bad["offerId"] != off["offerId"], "expected a distinct second offer id")
        try:
            agreements.negotiate(t, bad, journal=j, reconcile_only=True)
            need(False, "changed offer accepted")
        except OfferError:
            ev["changed_offer"] = "refused"

        side = {r: counts(t, r) for r in ("buyer", "supplier")}
        need(posts["n"] == 1, f"posts {posts['n']}")
        need(
            all(
                v == {"contractnegotiations": 1, "contractagreements": 1}
                for v in side.values()
            ),
            f"counts {side}",
        )
        t.request = real
        ev["posts"] = posts["n"]
        ev["counts"] = side
        ev["ids"] = {
            k: a[k]
            for k in (
                "agreementId",
                "buyerAgreementId",
                "supplierAgreementId",
                "buyerNegotiationId",
                "supplierNegotiationId",
                "assetId",
            )
        }
        ev["contractSigningDate"] = a["contractSigningDate"]
        ev["policySha256"] = digest(a["policy"])
        ev["resultSha256"] = digest(a)

        need(offers.withdraw(t, rev, prod) is True, "withdraw 1")
        need(offers.withdraw(t, rev, prod) is False, "withdraw 2")
        ev["withdraw"] = [True, False]
        ev["retiredOffer"] = check_retired(t, off)
        need(ev["retiredOffer"] == "retired:ok", ev["retiredOffer"])
    ev["ok"] = True
    print(json.dumps(ev, separators=(",", ":"), sort_keys=True))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--direct", action="store_true", help="Keep the first acknowledgement"
    )
    main(parser.parse_args().direct)
