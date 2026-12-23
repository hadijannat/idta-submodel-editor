# SPDX-License-Identifier: MPL-2.0
import signal
import os
import multiprocessing as mp
from pathlib import Path
import pytest
from app.services.exchange.material import Blobs
import time

from app.services.exchange.store import Store, sha

BLOB = b"pre-staged-blob"


def _stage(c):
    c.execute("INSERT OR IGNORE INTO revisions VALUES ('a','k1','p','{}',NULL,'[]',1)")
    cur = c.execute(
        "INSERT OR IGNORE INTO operations (org,id,revision,kind,intent,epoch,"
        "state,created,updated) VALUES ('a','ok1','k1','k','{}','e','new',1,1)"
    )
    if cur.rowcount:
        c.execute("INSERT INTO outbox VALUES ('a','ok1',1)")
        c.execute(
            "INSERT INTO events (org,id,at,event,details)"
            " VALUES ('a','ok1',1,'created','{}')"
        )


def _crash_child(root, conn, phase):
    s = Store(Path(root))
    conn.send(("blob", Blobs(root).put("a", BLOB)))
    with s.tx(write=True) as c:
        _stage(c)
        if phase == "a":
            conn.send(("staged", None))
            time.sleep(600)
    conn.send(("committed", None))
    time.sleep(600)


def _counts(c):
    return tuple(
        c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        for t in ("revisions", "operations", "outbox", "events")
    )


@pytest.mark.skipif(os.name != "posix", reason="POSIX SIGKILL")
@pytest.mark.parametrize("phase,expect", [("a", (0, 0, 0, 0)), ("b", (1, 1, 1, 1))])
def test_sigkill_crash_atomicity(tmp_path, phase, expect):
    os.chmod(tmp_path, 0o700)
    root = tmp_path.resolve()
    ctx = mp.get_context("spawn")
    parent_end, child_end = ctx.Pipe(duplex=False)
    p = ctx.Process(target=_crash_child, args=(str(root), child_end, phase))
    p.start()
    child_end.close()
    try:
        assert parent_end.poll(60)
        tag, digest = parent_end.recv()
        assert tag == "blob" and digest == sha(BLOB)
        assert parent_end.poll(60)
        tag, _ = parent_end.recv()
        assert tag == ("staged" if phase == "a" else "committed")
        os.kill(p.pid, signal.SIGKILL)
        p.join(timeout=30)
    finally:
        if p.is_alive():
            p.kill()
            p.join(timeout=5)
    parent_end.close()
    assert p.exitcode == -signal.SIGKILL

    s = Store(root)
    with s.tx(write=False) as c:
        assert _counts(c) == expect
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    assert Blobs(root).get("a", digest) == BLOB
    assert Blobs(root).put("a", BLOB) == digest
    assert Blobs(root).get("a", digest) == BLOB

    for _ in range(2):
        with s.tx(write=True) as c:
            _stage(c)
    with Store(root).tx(write=False) as c:
        assert _counts(c) == (1, 1, 1, 1)
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
