# SPDX-License-Identifier: MPL-2.0
"""Qualify offers.py against a fresh runtime.Lab. Usage: python qualify_offers.py"""

import hashlib
import json
import tempfile
from pathlib import Path
import runtime
import preflight
import offers
from transport import TransportError


def need(c, m):
    if not c:
        raise SystemExit(json.dumps({"ok": False, "fail": m}, separators=(",", ":")))


def datasets(t, role):
    c = t.management(
        role, "POST", "/v3/catalog/request", preflight.CAT_REQ, expected=(200,)
    )
    need(isinstance(c, dict), f"{role} catalog")
    d = c.get("dataset", c.get("dcat:dataset", []))
    return len([d] if isinstance(d, dict) else d or [])


def pull_only(t):
    dp = t.management("supplier", "GET", "/v3/dataplanes", expected=(200,))
    need(isinstance(dp, list) and len(dp) == 1, "dataplanes")
    tt = set()
    for p in dp:
        need(isinstance(p, dict) and p.get("state") == "REGISTERED", "dataplane")
        src, a = p.get("allowedSourceTypes"), p.get("allowedTransferTypes")
        src = [src] if isinstance(src, str) else src
        a = [a] if isinstance(a, str) else a
        need(src == ["HttpData"], f"sources {src}")
        need(isinstance(a, list) and all(isinstance(x, str) for x in a), "types")
        tt.update(a)
    need(tt == {"HttpData-PULL"}, f"transfer types {sorted(tt)}")
    return sorted(tt)


def main():
    fix = Path(__file__).resolve().parents[2] / "backend/tests/fixtures/p402"
    pr = (fix / "one-json.aasx").read_bytes()
    o = (fix / "json.request.json").read_bytes()
    rev, prod = hashlib.sha256(o + pr).hexdigest(), hashlib.sha256(pr).hexdigest()
    ev = {}
    with tempfile.TemporaryDirectory() as tmp, runtime.Lab(Path(tmp) / "run") as lab:
        t = lab.t
        ev["preflight"] = preflight.verify(t).get("ok") is True
        need(ev["preflight"], "preflight")
        ev["dataplanes"] = pull_only(t)
        ev["revision"] = rev
        ev["productSha256"] = prod
        real, posts, drop = t.request, {}, {"armed": True}

        def req(m, u, b=b"", h=None):
            r = real(m, u, b, h)
            if m == "POST" and "/management/v3/" in u and not u.endswith("/request"):
                k = u.rsplit("/", 1)[-1]
                posts[k] = posts.get(k, 0) + 1
                if k == "assets" and drop["armed"] and r[0] in (200, 201):
                    drop["armed"] = False
                    raise TransportError("simulated lost ACK")
            return r

        t.request = req
        try:
            offers.offer(t, rev, prod)
            need(False, "lost ACK not raised")
        except TransportError:
            ev["lost_ack"] = True
        spec = offers.specifications(rev, prod)
        need(
            [offers.read(t, k, spec[k]) for k in offers._KINDS] == [True, False, False],
            "post-ACK state",
        )
        got = offers.offer(t, rev, prod)
        need(got["assetId"] == spec["assets"]["@id"], "reconciled offer")
        need(
            posts == {"assets": 1, "policydefinitions": 1, "contractdefinitions": 1},
            f"counts {posts}",
        )
        ev["posts"] = dict(posts)
        need(len(got["policy"]["permission"]) == 1, "single permission")
        ev["pull_only"] = True
        ev["visibility"] = {r: datasets(t, r) for r in ("buyer", "denied")}
        need(ev["visibility"] == {"buyer": 1, "denied": 0}, "visibility")
        need(
            got["policy"]["permission"][0]["constraint"][0]["rightOperand"] == "buyer",
            "ODRL",
        )
        raw = t.management("buyer", "POST", "/v3/catalog/request", preflight.CAT_REQ)
        formats = [x["format"] for x in raw["dataset"][0]["distribution"]]
        need(formats == ["HttpData-PULL"], "unexpected distribution")
        ev["distribution"] = formats
        need(offers.withdraw(t, rev, prod) is True, "withdraw 1")
        need(offers.withdraw(t, rev, prod) is False, "withdraw 2")
        ev["withdraw"] = [True, False]
        # empty-policy negative control under a new revision id
        r2 = hashlib.sha256(o + pr + b"empty-policy").hexdigest()
        s2 = offers.specifications(r2, prod)
        s2["policydefinitions"]["policy"]["odrl:permission"] = []
        for k in offers._KINDS:
            t.management("supplier", "POST", f"/v3/{k}", s2[k], expected=(200, 201))
        ev["empty_policy"] = {r: datasets(t, r) for r in ("buyer", "denied")}
        need(ev["empty_policy"] == {"buyer": 0, "denied": 0}, "empty policy leaks")
        for k in reversed(offers._KINDS):
            t.management(
                "supplier", "DELETE", f"/v3/{k}/{s2[k]['@id']}", expected=(200, 204)
            )
        ev["residual"] = {r: datasets(t, r) for r in ("buyer", "denied")}
        need(ev["residual"] == {"buyer": 0, "denied": 0}, "residual catalog")
    ev["ok"] = True
    print(json.dumps(ev, separators=(",", ":"), sort_keys=True))


if __name__ == "__main__":
    main()
