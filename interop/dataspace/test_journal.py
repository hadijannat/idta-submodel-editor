# SPDX-License-Identifier: MPL-2.0
import json
import os
import pathlib
import subprocess
import sys
import threading
import uuid
import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import journal  # noqa: E402
from offers import OfferError  # noqa: E402

INTENT = {"offer": "o1", "amt": 5}
ID = str(uuid.uuid4())


def put(p, data, mode=0o600):
    p.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
    os.chmod(p, mode)


def rec(**kw):
    return dict({"v": 1, "intent": INTENT, "state": "pending", "identity": None}, **kw)


def bad(p, match, intent=INTENT):
    with pytest.raises(OfferError, match=match):
        with journal.action(p, intent):
            pass


def test_missing_pending(tmp_path):
    with journal.action(tmp_path / "j", INTENT) as t:
        assert t.existing is None and t.identity is None
        with pytest.raises(OfferError, match="no pending"):
            t.bind(ID)


def test_pending_persists_after_exception(tmp_path):
    p = tmp_path / "j"
    with pytest.raises(RuntimeError):
        with journal.action(p, INTENT) as t:
            t.prepare()
            raise RuntimeError("boom")
    with journal.action(p, INTENT) as t:
        assert t.existing["state"] == "pending"
        with pytest.raises(OfferError, match="already exists"):
            t.prepare()
        t.bind(ID)
    with journal.action(p, INTENT) as t:
        assert t.identity == ID


def test_replay_prevented(tmp_path):
    p = tmp_path / "j"
    with journal.action(p, INTENT) as t:
        t.prepare()
        t.bind(ID)
    with journal.action(p, INTENT) as t:
        with pytest.raises(OfferError, match="already exists"):
            t.prepare()
        with pytest.raises(OfferError, match="no pending"):
            t.bind(str(uuid.uuid4()))


def test_drift(tmp_path):
    p = tmp_path / "j"
    with journal.action(p, INTENT) as t:
        t.prepare()
    bad(p, "intent mismatch", dict(INTENT, amt=6))


@pytest.mark.parametrize(
    "data",
    [
        b"{",
        b"[]",
        b"null",
        b'{"v":1,"v":1,"intent":{"offer":"o1","amt":5},"state":"pending","identity":null}',
        json.dumps(rec(v=True)).encode(),
        json.dumps(rec(v=2)).encode(),
        json.dumps(dict(rec(), x=1)).encode(),
        json.dumps(rec(state="done")).encode(),
        json.dumps(rec(identity=ID)).encode(),
    ],
)
def test_damaged(tmp_path, data):
    p = tmp_path / "j"
    put(p, data)
    bad(p, "corrupt|invalid")


@pytest.mark.parametrize("ident", [None, "x", str(uuid.uuid1()), ID.upper(), 7])
def test_wrong_identity(tmp_path, ident):
    p = tmp_path / "j"
    put(p, rec(state="bound", identity=ident))
    bad(p, "invalid identity")
    with journal.action(tmp_path / "k", INTENT) as t:
        t.prepare()
        with pytest.raises(OfferError, match="invalid identity"):
            t.bind(ident)


def test_mode_size_nonfile_symlink(tmp_path):
    p = tmp_path / "j"
    put(p, rec(), 0o644)
    bad(p, "unsafe")
    put(p, b" " * 65537)
    bad(p, "too large")
    p.unlink()
    p.mkdir()
    bad(p, "unsafe")
    f = tmp_path / "f"
    os.mkfifo(f)
    bad(f, "unsafe")
    real, s = tmp_path / "real", tmp_path / "s"
    put(real, rec())
    s.symlink_to(real)
    bad(s, "journal failure")


def test_concurrent(tmp_path):
    p, bar, won, errs = tmp_path / "j", threading.Barrier(4), [], []

    def run():
        try:
            bar.wait()
            with journal.action(p, INTENT) as t:
                if t.existing is None:
                    t.prepare()
                    t.bind(str(uuid.uuid4()))
                    won.append(t.identity)
                else:
                    assert t.existing["state"] == "bound"
        except BaseException as e:  # report type only
            errs.append(type(e).__name__)

    ts = [threading.Thread(target=run) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errs and len(won) == 1
    with journal.action(p, INTENT) as t:
        assert t.identity == won[0]


def test_abandoned_child(tmp_path):
    p = tmp_path / "j"
    code = (
        f"import sys,os;sys.path.insert(0,{str(HERE)!r});import journal\n"
        f"with journal.action({str(p)!r},{INTENT!r}) as t:\n t.prepare();os._exit(9)"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=30)
    assert r.returncode == 9
    with journal.action(p, INTENT) as t:
        assert t.existing["state"] == "pending" and t.identity is None
        with pytest.raises(OfferError, match="already exists"):
            t.prepare()
        t.bind(ID)
    with journal.action(p, INTENT) as t:
        assert t.identity == ID
