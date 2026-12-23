# SPDX-License-Identifier: MPL-2.0
import os
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.services.exchange import material
from app.services.exchange.material import Blobs, Conflict


@pytest.fixture
def root(tmp_path):
    os.chmod(tmp_path, 0o700)
    return tmp_path.resolve()


@pytest.fixture
def b(root):
    return Blobs(str(root))


def path_of(root, digest):
    (p,) = list((root / "material").glob(f"*/{digest}"))
    return p


def test_roundtrip_and_reopen(root, b):
    d = b.put("org1", b"hello")
    assert b.put("org1", b"hello") == d
    assert b.get("org1", d) == b"hello"
    assert Blobs(str(root)).get("org1", d) == b"hello"


def test_permissions(root, b):
    d = b.put("org1", b"x")
    p = path_of(root, d)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE((root / "material").stat().st_mode) == 0o700


def test_org_isolation(b):
    d = b.put("org1", b"secret")
    with pytest.raises(Conflict):
        b.get("org2", d)


@pytest.mark.parametrize("bad", ["", ".", "..", "a/b"])
def test_bad_org(b, bad):
    with pytest.raises(Conflict):
        b.put(bad, b"x")


@pytest.mark.parametrize("data", [b"", "str", bytearray(b"x"), None])
def test_bad_data(b, data):
    with pytest.raises(Conflict):
        b.put("org1", data)


@pytest.mark.parametrize("dg", ["", "zz", "../x", "a" * 64 + "/", None])
def test_bad_digest(b, dg):
    with pytest.raises(Conflict):
        b.get("org1", dg)


def test_bad_roots(root, tmp_path):
    with pytest.raises(Conflict):
        Blobs("relative/dir")
    with pytest.raises(Conflict):
        Blobs(str(root / "missing"))
    link = root / "ln"
    (root / "real").mkdir(mode=0o700)
    link.symlink_to(root / "real")
    with pytest.raises(Conflict):
        Blobs(str(link))
    os.chmod(root / "real", 0o755)
    with pytest.raises(Conflict):
        Blobs(str(root / "real"))


def test_limit(monkeypatch, b):
    monkeypatch.setattr(material, "LIMIT", 8)
    b.put("org1", b"12345678")
    with pytest.raises(Conflict):
        b.put("org1", b"123456789")


def test_corrupt_not_clobbered(root, b):
    d = b.put("org1", b"good")
    p = path_of(root, d)
    p.write_bytes(b"evil")
    with pytest.raises(Conflict):
        b.get("org1", d)
    with pytest.raises(Conflict):
        b.put("org1", b"good")
    assert p.read_bytes() == b"evil"


def test_bad_file_mode_and_links(root, b):
    d = b.put("org1", b"data")
    p = path_of(root, d)
    os.chmod(p, 0o644)
    with pytest.raises(Conflict):
        b.get("org1", d)
    os.chmod(p, 0o600)
    os.link(p, root / "extra1")
    os.link(p, root / "extra2")
    with pytest.raises(Conflict):
        b.get("org1", d)


def test_symlinked_blob_and_org(root, b):
    d = b.put("org1", b"data")
    p = path_of(root, d)
    target = root / "t"
    os.rename(p, target)
    p.symlink_to(target)
    with pytest.raises(Conflict):
        b.get("org1", d)
    org = p.parent
    os.rename(org, root / "moved")
    org.symlink_to(root / "moved")
    with pytest.raises(Conflict):
        b.get("org1", d)


def test_fifo_refused(root, b):
    d = b.put("org1", b"data")
    p = path_of(root, d)
    p.unlink()
    os.mkfifo(p, 0o600)
    with pytest.raises(Conflict):  # O_NONBLOCK: must not hang
        b.get("org1", d)
    with pytest.raises(Conflict):
        b.put("org1", b"data")


def test_directory_at_digest(root, b):
    d = b.put("org1", b"data")
    p = path_of(root, d)
    p.unlink()
    p.mkdir(mode=0o700)
    with pytest.raises(Conflict):
        b.get("org1", d)


def test_concurrent_same(root, b):
    with ThreadPoolExecutor(8) as ex:
        ds = list(ex.map(lambda _: b.put("org1", b"same"), range(32)))
    assert len(set(ds)) == 1
    assert b.get("org1", ds[0]) == b"same"
    org = path_of(root, ds[0]).parent
    assert not [n for n in os.listdir(org) if n.startswith(".tmp-")]


def test_concurrent_different(b):
    datas = [f"blob{i}".encode() for i in range(32)]
    with ThreadPoolExecutor(8) as ex:
        ds = list(ex.map(lambda x: b.put("org1", x), datas))
    assert len(set(ds)) == 32
    assert all(b.get("org1", d) == x for d, x in zip(ds, datas))


def test_missing(b):
    d = b.put("org1", b"a")
    b.put("org2", b"b")
    with pytest.raises(Conflict):
        b.get("org2", d)


def test_io_failure_cleans_tmp(root, b, monkeypatch):
    b.put("org1", b"seed")

    def boom(*a, **k):
        raise OSError("disk")

    monkeypatch.setattr(material.os, "fsync", boom)
    with pytest.raises(Conflict):
        b.put("org1", b"new data")
    monkeypatch.undo()
    for org in (root / "material").iterdir():
        assert not [n for n in os.listdir(org) if n.startswith(".tmp-")]


def test_write_failure(b, monkeypatch):
    def boom(*a, **k):
        raise OSError("eio")

    monkeypatch.setattr(material.os, "write", boom)
    with pytest.raises(Conflict):
        b.put("org1", b"payload")


def test_zero_os_write_fails_stably(root, b, monkeypatch):
    real_write = os.write
    monkeypatch.setattr(material.os, "write", lambda fd, data: 0)
    for _ in range(2):
        with pytest.raises((OSError, Conflict)):
            b.put("org1", b"payload")
    assert (
        not list((root / "material").glob("*/*"))
        if (root / "material").exists()
        else True
    )
    monkeypatch.setattr(material.os, "write", real_write)
    d = b.put("org1", b"payload")
    assert b.get("org1", d) == b"payload"
