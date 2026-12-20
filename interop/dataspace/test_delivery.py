# SPDX-License-Identifier: MPL-2.0
import hashlib
import os
import pathlib
import sys
import threading

import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import delivery as D  # noqa: E402
from delivery import DeliveryError  # noqa: E402

DATA = b"aasx-package-bytes"
PROD = hashlib.sha256(DATA).hexdigest()
OTHER = b"other-package"
OPROD = hashlib.sha256(OTHER).hexdigest()
REV = "ab" * 32


def rdir(root):
    return root / "files" / REV


def names(root):
    return sorted(os.listdir(rdir(root)))


def test_stage_writes_bytes_and_marker(tmp_path):
    D.stage(tmp_path, REV, PROD, DATA)
    assert (rdir(tmp_path) / f"{PROD}.aasx").read_bytes() == DATA
    assert (rdir(tmp_path) / D.MARK).read_bytes() == PROD.encode()
    D.stage(tmp_path, REV, PROD, DATA)  # idempotent
    assert names(tmp_path) == sorted([f"{PROD}.aasx", D.MARK])


def test_crash_between_writes_repaired(tmp_path):
    D.stage(tmp_path, REV, PROD, DATA)
    os.unlink(rdir(tmp_path) / D.MARK)  # crash after blob, before marker
    (rdir(tmp_path) / (D.TMP + "dead")).write_bytes(b"x")  # stale temp
    D.stage(tmp_path, REV, PROD, DATA)
    assert names(tmp_path) == sorted([f"{PROD}.aasx", D.MARK])


def test_retire_permanent_and_idempotent(tmp_path):
    D.stage(tmp_path, REV, PROD, DATA)
    D.retire(tmp_path, REV, PROD)
    D.retire(tmp_path, REV, PROD)
    assert D.MARK not in names(tmp_path)
    assert (rdir(tmp_path) / D.TOMB).read_bytes() == PROD.encode()
    with pytest.raises(DeliveryError, match="withdrawn"):
        D.stage(tmp_path, REV, PROD, DATA)


def test_retire_crash_after_tombstone(tmp_path):
    D.stage(tmp_path, REV, PROD, DATA)
    (rdir(tmp_path) / D.TOMB).write_bytes(PROD.encode())  # marker still there
    D.retire(tmp_path, REV, PROD)
    assert D.MARK not in names(tmp_path)


def test_pre_retire_blocks_stage(tmp_path):
    D.retire(tmp_path, REV, PROD)
    with pytest.raises(DeliveryError, match="withdrawn"):
        D.stage(tmp_path, REV, PROD, DATA)
    assert f"{PROD}.aasx" not in names(tmp_path)


def test_conflicting_product_same_revision(tmp_path):
    D.stage(tmp_path, REV, PROD, DATA)
    with pytest.raises(DeliveryError, match="other product"):
        D.stage(tmp_path, REV, OPROD, OTHER)
    with pytest.raises(DeliveryError, match="other product"):
        D.retire(tmp_path, REV, OPROD)
    assert D.TOMB not in names(tmp_path)


@pytest.mark.parametrize(
    "rev,prod,data",
    [
        (REV, PROD, b""),
        (REV, PROD, "str"),
        (REV, OPROD, DATA),
        (REV.upper(), PROD, DATA),
        (REV, PROD[:-1], DATA),
        ("../x", PROD, DATA),
        (REV + "\n", PROD, DATA),
    ],
)
def test_invalid_inputs(tmp_path, rev, prod, data):
    with pytest.raises(DeliveryError):
        D.stage(tmp_path, rev, prod, data)
    assert not (tmp_path / "files").exists()


def test_oversized(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "MAX", len(DATA) - 1)
    with pytest.raises(DeliveryError, match="size"):
        D.stage(tmp_path, REV, PROD, DATA)


def test_symlink_marker_rejected(tmp_path):
    d = rdir(tmp_path)
    d.mkdir(parents=True)
    (tmp_path / "t").write_bytes(PROD.encode())
    os.symlink(tmp_path / "t", d / D.MARK)
    with pytest.raises(DeliveryError, match="unexpected"):
        D.stage(tmp_path, REV, PROD, DATA)


def test_symlink_revdir_rejected(tmp_path):
    (tmp_path / "files").mkdir()
    (tmp_path / "real").mkdir()
    os.symlink(tmp_path / "real", rdir(tmp_path))
    with pytest.raises(OSError):
        D.stage(tmp_path, REV, PROD, DATA)


def test_fifo_fails_fast(tmp_path):
    d = rdir(tmp_path)
    d.mkdir(parents=True)
    os.mkfifo(d / f"{PROD}.aasx")
    with pytest.raises(DeliveryError, match="unexpected"):
        D.stage(tmp_path, REV, PROD, DATA)


def test_corrupted_staged_bytes(tmp_path):
    D.stage(tmp_path, REV, PROD, DATA)
    blob = rdir(tmp_path) / f"{PROD}.aasx"
    os.chmod(blob, 0o600)
    blob.write_bytes(b"X" * len(DATA))
    with pytest.raises(DeliveryError, match="conflicting"):
        D.stage(tmp_path, REV, PROD, DATA)


def test_stage_retire_race(tmp_path):
    for _ in range(10):
        root = tmp_path / os.urandom(4).hex()
        root.mkdir()
        errs = []

        def st():
            try:
                D.stage(root, REV, PROD, DATA)
            except DeliveryError as e:
                errs.append(str(e))

        ts = [
            threading.Thread(target=st),
            threading.Thread(target=D.retire, args=(root, REV, PROD)),
        ]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert all("withdrawn" in e for e in errs)
        n = names(root)
        assert D.TOMB in n and D.MARK not in n
        assert not any(x.startswith(D.TMP) for x in n)


class FakeT:
    def __init__(self):
        self.hdrs = None

    def request(self, m, url, body, hdrs):
        self.hdrs = dict(hdrs)
        return 200, {}, b"ok"


@pytest.mark.parametrize(
    "tok",
    [
        "a" * 16 + "\n",
        "a" * 15,
        "a" * 8193,
        "a" * 16 + " ",
        "é" * 16,
        None,
        "a" * 8 + "\x00" + "a" * 8,
    ],
)
def test_token_strict(tok):
    t = FakeT()
    with pytest.raises(DeliveryError, match="unsafe token"):
        D.fetch(t, tok)
    assert t.hdrs is None


def test_fetch_ok_and_bad_proof():
    t = FakeT()
    assert D.fetch(t, "a" * 16, "a.b.c")[0] == 200
    assert t.hdrs == {"Authorization": "a" * 16, "X-Buyer-Proof": "a.b.c"}
    for bad in ("a.b.c\n", "a.b", 5, "a.b." + "c" * 16384):
        with pytest.raises(DeliveryError, match="unsafe proof"):
            D.fetch(FakeT(), "a" * 16, bad)


def test_proof_rejects_token_newline(tmp_path):
    with pytest.raises(DeliveryError, match="unsafe token"):
        D.proof(tmp_path, "a" * 16 + "\n", REV, PROD)
    with pytest.raises(DeliveryError, match="role"):
        D.proof(tmp_path, "a" * 16, REV, PROD, role="admin")
