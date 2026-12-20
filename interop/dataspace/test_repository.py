# SPDX-License-Identifier: MPL-2.0
"""Fail-closed tests for repository.store; synthetic transport only, no live claim."""

import pathlib
import sys
import types
import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import repository as R  # noqa: E402
from transport import Transport, TransportError  # noqa: E402

FIX = pathlib.Path(__file__).resolve().parents[2] / "backend/tests/fixtures/p402"
PRODUCT = (FIX / "one-json.aasx").read_bytes()
ORDER = (FIX / "json.request.json").read_bytes()
rb, interop = R.readback, R.interop


class FakeT(Transport):
    def __init__(self, handler):  # no docker, no keys
        self.handler, self.log = handler, []

    def request(self, method, url, body=b"", headers=None):
        self.log.append((method, url))
        return self.handler(method, url, len(self.log))


def gets(t):
    return [u for m, u in t.log if m == "GET"]


def posts(t):
    return [u for m, u in t.log if m == "POST"]


def routes():
    rec = rb.inspect_receipt(PRODUCT, "aasx", ORDER)
    env = rb.read_product(PRODUCT, "aasx", rec["target"]).environment
    return list(interop._routes(env))


def status_t(get_code, post=(201, {}, b"")):
    def h(m, u, n):
        if m == "POST":
            if isinstance(post, Exception):
                raise post
            return post
        code = get_code(n)
        if isinstance(code, Exception):
            raise code
        return code, {}, b""

    return FakeT(h)


@pytest.fixture
def readback_ok(monkeypatch):
    calls = []

    def fake(repo, product, order, *, mongodb_files):
        assert mongodb_files is True
        calls.append(1)
        return {"passed": True, "records": 1}, product

    monkeypatch.setattr(rb, "read_back", fake)
    return calls


@pytest.mark.parametrize(
    "product,order,hook",
    [
        (b"", ORDER, None),
        (PRODUCT, b"", None),
        ("x", ORDER, None),
        (PRODUCT, ORDER, 5),
        (b"PK\x03\x04junk", ORDER, None),
        (PRODUCT, b'{"not": "an order"}', None),
    ],
)
def test_invalid_input_before_http(product, order, hook):
    t = status_t(lambda n: 404)
    with pytest.raises(Exception):
        R.store(t, product, order, after_upload=hook)
    assert t.log == []


def test_non_transport_rejected():
    with pytest.raises(rb.ReadbackError):
        R.store(object(), PRODUCT, ORDER)


@pytest.mark.parametrize("code", [500, 401, TransportError("x")])
def test_uncertain_state_no_upload(code, readback_ok):
    t = status_t(lambda n: code)
    with pytest.raises(rb.ReadbackError):
        R.store(t, PRODUCT, ORDER)
    assert posts(t) == [] and readback_ok == []


def test_partial_state_no_upload(readback_ok):
    if len(routes()) < 2:
        pytest.skip("fixture has a single record")
    t = status_t(lambda n: 200 if n == 1 else 404)
    with pytest.raises(rb.ReadbackError, match="partial"):
        R.store(t, PRODUCT, ORDER)
    assert posts(t) == [] and readback_ok == []


def test_all_absent_single_post(readback_ok):
    seen = []
    t = status_t(lambda n: 404)
    summary, data = R.store(t, PRODUCT, ORDER, after_upload=lambda: seen.append(1))
    assert posts(t) == [R.BASE + "/upload"] and seen == [1]
    assert summary["newlyStored"] is True and data == PRODUCT
    assert len(gets(t)) == len(routes()) and readback_ok == [1]


def test_worker_loss_after_upload_once(readback_ok):
    seen = []

    def lost():
        seen.append(1)
        raise RuntimeError("worker lost")

    t = status_t(lambda n: 404)
    with pytest.raises(RuntimeError):
        R.store(t, PRODUCT, ORDER, after_upload=lost)
    assert seen == [1] and len(posts(t)) == 1 and readback_ok == []


@pytest.mark.parametrize("post", [(500, {}, b""), TransportError("lost")])
def test_upload_failure_refused(post, readback_ok):
    t = status_t(lambda n: 404, post)
    with pytest.raises(rb.ReadbackError):
        R.store(t, PRODUCT, ORDER)
    assert len(posts(t)) == 1 and readback_ok == []


def test_adopt_only_when_complete(readback_ok):
    t = status_t(lambda n: 200)
    summary, _ = R.store(t, PRODUCT, ORDER)
    assert summary["newlyStored"] is False and posts(t) == []


@pytest.mark.parametrize(
    "result",
    [
        ({"passed": False}, PRODUCT),
        ({"passed": True}, None),
        ({"passed": True}, PRODUCT + b"x"),
    ],
)
def test_readback_mismatch_refused(monkeypatch, result):
    monkeypatch.setattr(rb, "read_back", lambda *a, **kw: result)
    t = status_t(lambda n: 200)
    with pytest.raises(rb.ReadbackError, match="verification"):
        R.store(t, PRODUCT, ORDER)
    assert posts(t) == []


def test_deadline_stops_before_upload(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(R, "time", types.SimpleNamespace(monotonic=lambda: clock[0]))

    def code(n):
        clock[0] = 1e12
        return 404

    t = status_t(code)
    with pytest.raises(TimeoutError):
        R.store(t, PRODUCT, ORDER)
    assert posts(t) == [] and len(gets(t)) == 1


def test_get_only_and_path_guard():
    t = status_t(lambda n: 200)
    repo = R._Repository(t)
    for method, path in [
        ("POST", "/x"),
        ("DELETE", "/x"),
        ("GET", "x"),
        ("GET", "/a//b"),
    ]:
        with pytest.raises(rb.ReadbackError):
            repo.request(method, path)
    with pytest.raises(rb.ReadbackError):
        repo.request("GET", "/x", b"body")
    assert t.log == []


@pytest.mark.parametrize(
    "headers,ok",
    [
        ({"Content-Type": "image/png"}, True),
        ({}, False),
        ({"Content-Type": "image/png", "content-type": "text/plain"}, False),
        ({"Content-Type": "not a type"}, False),
    ],
)
def test_attachment_content_type(headers, ok):
    t = FakeT(lambda m, u, n: (200, headers, b"\x89PNG"))
    repo = R._Repository(t)
    if ok:
        assert repo.attachment("urn:x", "File") == (b"\x89PNG", "image/png")
    else:
        with pytest.raises(rb.ReadbackError):
            repo.attachment("urn:x", "File")
    assert [m for m, _ in t.log] == ["GET"]
