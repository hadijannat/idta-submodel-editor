# SPDX-License-Identifier: MPL-2.0
"""Supplier Studio in a browser, against real connectors, repository and registry.

Every decision is made in the browser by three made-up people. This script only runs
the worker, restarts the connectors when the scenario asks for it, and checks the
stores and services afterwards. Build Studio first: `npm run build` in `frontend`.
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

import qualify_durable as Q
from app.services.exchange import operations
from inspection.box import Buyer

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
        len(Q.W._assets(b.lab.t, role, path, None))
        for role in ("supplier", "buyer")
        for path in (Q.W.NEGOTIATIONS, Q.W.TRANSFERS)
    )


def serve(b, browser):
    """Run the worker until the browser is done. Nothing is decided here."""
    restart, done, restarts = b.tmp / "restart-connectors", [], 0
    while browser.poll() is None:
        if restart.exists():
            restart.unlink()
            Q.need(kept(b) > 0, "nothing was there to lose")
            for c in b.containers:
                Q.runtime.docker(["restart", c])
            b.lab.ready()
            Q.need(Q.preflight.verify(b.lab.t).get("ok") is True, "restart")
            Q.need(kept(b) == 0, "state survived the restart")
            done += b.tick(adopt=True)
            restarts += 1
        out = b.tick()[0]
        if out is None:
            time.sleep(1)
        else:
            done.append({k: out.get(k) for k in ("kind", "outcome", "reason")})
    return done, restarts


def studio(b, shots):
    order = (Q.FIX / "json.request.json").read_bytes()
    b.behind, b.order = 0, order  # real time throughout
    b.ledgers, b.changes = b.tmp / "ledgers", b.tmp / "changes"
    b.ledgers.mkdir(mode=0o700)
    b.changes.touch()
    env = {k: v for k, v in os.environ.items() if k != "DOCKER_HOST"}
    here = str(Q.HERE / "studio_stand.py"), "--root", str(b.tmp / "exchange")
    with Buyer(b.kit, order) as b.buyer:
        b.revision = "0" * 64  # the browser has not made one yet
        Q.need(b.tick(adopt=True) == [{"adopted": []}], "registration")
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
    with b.store.tx(False) as c:
        rows = c.execute(
            "SELECT revision FROM revisions WHERE org=? ORDER BY created", (Q.ORG,)
        ).fetchall()
    Q.need(len(rows) == 2, "two revisions")
    out = {}
    for name, (revision,) in zip(("first", "second"), rows):
        pins = operations.revision(b.store, Q.ORG, revision)
        b.use(b.blobs.get(Q.ORG, pins["productSha256"]))
        Q.need(b.revision == revision, "revision")
        steps = operations.history(b.store, Q.ORG, revision)["operations"]
        given = [s["intent"]["approval"] for s in steps if s["kind"] == "store"]
        Q.need({a["by"] for a in given} == {"ben.approver"}, "approver")
        # The person set an end for the second one only.
        until = {a["terms"].get("until") for a in given}
        want = Q.W.TERMS | ({} if name == "first" else {"policy": Q.W.UNTIL})
        kept = [{k: v for k, v in a["terms"].items() if k != "until"} for a in given]
        Q.need(all(k == want for k in kept) and len(until) == 1, f"terms: {given}")
        Q.need((until == {None}) is (name == "first"), "end of access")
        until = until.pop()
        agreed = [
            s["intent"]["agreement"]["policy"]["odrl:permission"]
            for s in steps
            if s["kind"] == "transfer"
        ]
        rule = Q.evidence.permission(until)
        Q.need(agreed and all(x == rule for x in agreed), f"agreed: {agreed}")
        Q.need(b.listed() is False, "still in the registry")
        out[name] = {
            "revision": revision,
            "until": until,
            "states": b.states(),
            "shared": b.shared(),
            "closed": b.closed(),
        }
    Q.need(out["second"]["closed"] is True, "the withdrawn revision is reachable")
    Q.need(out["second"]["states"]["withdraw"] == ["confirmed"], "withdrawal")
    Q.need(
        out["second"]["states"]["inspect"].count("confirmed") == 2, "second receipts"
    )
    Q.need(out["first"]["states"]["inspect"] == ["confirmed"], "first receipt")
    out["receipts"], out["sent"] = b.receipts(), b.sent()
    Q.need(out["receipts"] == {"supplier": 3, "buyer": 3}, f"receipts: {out}")
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--kit", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    started = time.monotonic()
    shots = a.output.resolve().with_suffix("")
    with tempfile.TemporaryDirectory() as tmp:
        ev = Q.bench(lambda b: studio(b, Path(tmp) / "results"), a.kit.resolve())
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
