#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Real Storage integration driver. Run only as: python qualify_storage.py"""

import hashlib
import json
import pathlib
import sys
import tempfile

if __name__ != "__main__":
    raise ImportError("integration driver; run as a script only")

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import registry as G  # noqa: E402
import repository as R  # noqa: E402
import storage as S  # noqa: E402
import runtime as RT  # noqa: E402

FIX = HERE.parents[1] / "backend/tests/fixtures/p402"
PRODUCT = (FIX / "one-json.aasx").read_bytes()
ORDER = (FIX / "json.request.json").read_bytes()


def check(cond, what):
    if cond is not True:  # explicit: survives python -O
        raise SystemExit(f"FAILED: {what}")


class LostAck(Exception):
    pass


def lose():
    raise LostAck


def sha(b):
    return hashlib.sha256(b).hexdigest()


def stable(s):
    return {k: v for k, v in s.items() if k != "newlyStored"}


def refused(fn, *a):
    try:
        fn(*a)
    except G.RegistryError:
        return True
    return False


def gone(t, want):
    return (
        G._get(t, want["id"], G.OWNER) is None
        and G._lookup(t, G._rev(want), G.BUYER) == []
    )


ev = {"images": {"postgres": S.PG, "dtr": S.DTR, "basyx": S.BASYX, "mongo": S.MONGO}}
with (
    tempfile.TemporaryDirectory() as td,
    S.Storage(pathlib.Path(td) / "storage") as lab,
):
    t = lab.t
    vols = []
    for role in ("mongo", "postgres"):
        out = RT.docker(
            [
                "inspect",
                "--format",
                '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}',
                lab._owned[role],
            ]
        )
        vols += out.split()

    lost = False
    try:
        R.store(t, PRODUCT, ORDER, after_upload=lose)
    except LostAck:
        lost = True
    check(lost, "lost ack raised after upload")
    s1, v1 = R.store(t, PRODUCT, ORDER)
    s2, v2 = R.store(t, PRODUCT, ORDER)
    check(s1["newlyStored"] is False and s2["newlyStored"] is False, "no reupload")
    check(v1 == PRODUCT and v2 == PRODUCT, "readback bytes exact")
    check(stable(s1) == stable(s2), "reconcile counts stable")
    check(s1["sha256"] == sha(PRODUCT) and s1["orderSha256"] == sha(ORDER), "hashes")

    rev = sha(PRODUCT)
    env = R.readback.read_product(
        PRODUCT, "aasx", R.readback.inspect_receipt(PRODUCT, "aasx", ORDER)["target"]
    ).environment
    want = G.descriptor(env, rev)
    G.register(t, want)
    check(isinstance(G.discover(t, want), dict), "discover")
    check(G.verify_denied(t, want) is True, "denied")
    G.register(t, want)  # duplicate is idempotent
    check(G._lookup(t, rev, G.BUYER) == [want["id"]], "duplicate: one shell")

    for role in ("postgres", "mongo", "dtr", "basyx"):  # DBs first, then servers
        lab.restart(role)

    s3, v3 = R.store(t, PRODUCT, ORDER)
    check(s3["newlyStored"] is False and v3 == PRODUCT, "post-restart no reupload")
    check(stable(s3) == stable(s1), "post-restart counts/hashes")
    check(isinstance(G.discover(t, want), dict), "post-restart discover")
    check(G.verify_denied(t, want) is True, "post-restart denied")

    other = G.descriptor(env, sha(PRODUCT + b"\0"))
    check(refused(G.register, t, other), "revision conflict refused")
    check(refused(G.withdraw, t, other), "conflicting withdraw refused")
    check(G._lookup(t, rev, G.BUYER) == [want["id"]], "conflict left original")

    w1 = G.withdraw(t, want)
    w2 = G.withdraw(t, want)
    check(w1 is True and w2 is False, "repeated withdrawal")
    check(gone(t, want), "gone")

    ev.update(
        lostAckRaised=lost,
        reconcileRuns=2,
        newlyStored=[s1["newlyStored"], s2["newlyStored"], s3["newlyStored"]],
        ids=s1["ids"],
        records=s1["records"],
        files=s1["files"],
        movedFiles=s1.get("movedFiles", 0),
        bareUuidFiles=s1.get("bareUuidFiles", 0),
        anonymousVolumes=len(vols),
        rawExactRecords=s1["rawExactRecords"],
        restoredExactRecords=s1["restoredExactRecords"],
        productSha256=s1["sha256"],
        orderSha256=s1["orderSha256"],
        revision=rev,
        restartedThenVerified=True,
        discovered=True,
        denied=True,
        conflictRefused=True,
        withdrawn=[w1, w2],
        gone=True,
        passed=True,
    )

left = set(RT.docker(["volume", "ls", "--format", "{{.Name}}"]).split())
check(len(set(vols)) >= 2 and not (set(vols) & left), "anonymous volumes deleted")
ev["volumesDeleted"] = True

print(json.dumps(ev, sort_keys=True, separators=(",", ":")))
