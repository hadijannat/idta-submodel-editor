# SPDX-License-Identifier: MPL-2.0
"""Supplier Studio in a browser, against real connectors, repository and registry.

Every decision of the supplier is made in the browser by three made-up people. This
script runs the workers of both companies, takes each offer as the buyer's person would,
restarts the connectors when the scenario asks for it, and checks the stores and services
afterwards. Build Studio first: `npm run build` in `frontend`.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import bench as Q
from app.services.exchange import operations

FRONTEND = Q.HERE.parents[1] / "frontend"
PORT = 18090
STUDIO = f"http://127.0.0.1:{PORT}"


def ready(stand):
    end = time.monotonic() + 60
    while time.monotonic() < end:
        Q.need(stand.poll() is None, "the stand ended")
        try:
            with urllib.request.urlopen(STUDIO + "/health", timeout=5) as reply:
                if reply.status == 200:
                    return
        except OSError:
            time.sleep(0.5)
    Q.need(False, "the stand is not ready")


def kept(b):
    """How many contracts and transfers of any product the connectors still know."""
    return sum(
        len(Q.W.items(b.lab.t, role, path, None))
        for role in ("supplier", "buyer")
        for path in (Q.W.NEGOTIATIONS, Q.W.TRANSFERS)
    )


def revisions(b):
    with b.supplier.store.tx(False) as c:
        rows = c.execute(
            "SELECT revision FROM revisions WHERE org=? ORDER BY created", ("supplier",)
        ).fetchall()
    return [r for (r,) in rows]


def look(b, revision):
    """Turn to one revision that somebody made in the browser."""
    s = b.supplier
    pins = operations.revision(s.store, s.role, revision)
    b.use(s.blobs.get(s.role, pins["productSha256"]))
    Q.need(b.revision == revision, "revision")


def take(b, taken):
    """The buyer's person takes each new offer, and once more when all was lost."""
    life = b.supplier.life()
    for n, revision in enumerate(found := revisions(b)):
        look(b, revision)
        offered = [o for o in b.supplier.ops("offer") if o["epoch"] == life]
        if not offered or offered[-1]["state"] != "confirmed":
            continue
        if (revision, life) not in taken:
            # Studio cannot say what others see, so this looks itself.
            b.outsiders(offered[-1]["result"]["until"])
            b.obtain(found[n - 1] if n else None)
            taken.add((revision, life))


def serve(b, browser):
    """Run the workers until the browser is done. The supplier decides nothing here."""
    restart, done = b.supplier.root / "restart-connectors", []
    taken, restarts = set(), 0
    while browser.poll() is None:
        if restart.exists():
            restart.unlink()
            Q.need(kept(b) > 0, "nothing was there to lose")
            b.restart(*Q.SIDES)
            Q.need(kept(b) == 0, "state survived the restart")
            done += [c.adopt() for c in b.companies]
            restarts += 1
        take(b, taken)
        outs = [(c.role, c.tick()) for c in b.companies]
        for role, out in outs:
            if out is not None:
                kept_ = {k: out.get(k) for k in ("kind", "outcome", "reason")}
                done.append({"side": role} | kept_)
        if not any(out for _, out in outs):
            time.sleep(1)
    return done, restarts


def studio(b, shots):
    b.order = (Q.FIX / "json.request.json").read_bytes()
    env = {k: v for k, v in os.environ.items() if k != "DOCKER_HOST"}
    folder = str(b.supplier.folder)
    here = str(Q.HERE / "studio_stand.py"), "--root", folder
    stand = subprocess.Popen(
        [sys.executable, *here, "--worker", "lab", "--port", str(PORT)], env=env
    )
    try:
        ready(stand)
        test = "npx", "playwright", "test", "-c", "playwright.exchange.config.ts"
        env |= {"STUDIO_STAND": STUDIO, "STUDIO_RESULTS": str(shots)}
        browser = subprocess.Popen(test, cwd=FRONTEND, env=env)
        try:
            steps, restarts = serve(b, browser)
        finally:
            browser.kill()
        Q.need(browser.returncode == 0, "the browser scenario failed")
        Q.need(restarts == 1, "one restart")
    finally:
        stand.terminate()
        stand.wait(30)
    return dict(check(b), steps=steps, connectorRestarts=restarts)


def check(b):
    """What the stores and services say, without the browser."""
    found, s = revisions(b), b.supplier
    Q.need(len(found) == 2, "two revisions")
    out = {}
    for name, revision in zip(("first", "second"), found):
        look(b, revision)
        given = [o["intent"]["approval"] for o in s.ops("store")]
        Q.need({a["by"] for a in given} == {"ben.approver"}, "approver")
        # The person set an end for the second one only.
        until = {a["terms"].get("until") for a in given}
        want = Q.W.TERMS | ({} if name == "first" else {"policy": Q.W.UNTIL})
        kept = [{k: v for k, v in a["terms"].items() if k != "until"} for a in given]
        Q.need(all(k == want for k in kept) and len(until) == 1, f"terms: {given}")
        Q.need((until == {None}) is (name == "first"), "end of access")
        until = until.pop()
        rule = Q.evidence.permission(until)
        for company in b.companies:
            agreed = [
                o["intent"]["agreement"]["policy"]["odrl:permission"]
                for o in company.ops("transfer")
            ]
            Q.need(agreed and all(x == rule for x in agreed), f"agreed: {agreed}")
        Q.need(b.listed() is False, "still in the registry")
        out[name] = {
            "revision": revision,
            "until": until,
            "states": {c.role: c.states() for c in b.companies},
            "receipts": b.receipts(),
            "shared": b.shared(),
            "shut": b.shut(),
        }
    Q.need(out["second"]["shut"] is True, "the withdrawn revision is reachable")
    Q.need(out["second"]["states"]["supplier"]["withdraw"] == ["confirmed"], "gone")
    for role in Q.SIDES:
        times = [out[n]["states"][role]["inspect"].count("confirmed") for n in out]
        Q.need(times == [1, 2], f"{role} inspected: {times}")
        Q.need([out[n]["receipts"][role] for n in out] == [1, 2], f"receipts: {out}")
    out["sent"] = b.sent()
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--kit", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    started = time.monotonic()
    shots = a.output.resolve().with_suffix("")
    with tempfile.TemporaryDirectory() as tmp:
        plan = lambda b: studio(b, Path(tmp) / "results")  # noqa: E731
        ev = Q.bench(plan, a.kit.resolve(), behind=0)  # real time throughout
        shots.mkdir()
        for image in Path(tmp).rglob("*.png"):
            (shots / image.name).write_bytes(image.read_bytes())
    ev["sources"] = Q.sources(
        *(p for p in (FRONTEND / "src/studio/exchange").iterdir() if p.is_file()),
        *(p for p in (FRONTEND / "dist/assets").glob("Studio-*.js")),
        *(FRONTEND / "e2e/suites/suite-12-exchange").iterdir(),
        Q.HERE.parents[1] / "backend/app/routers/exchange.py",
    )
    ev.update(ok=True, seconds=round(time.monotonic() - started))
    with open(a.output, "x") as f:
        f.write(json.dumps(ev, sort_keys=True, indent=1) + "\n")
    print(json.dumps({"ok": True, "seconds": ev["seconds"]}))


if __name__ == "__main__":
    main()
