# SPDX-License-Identifier: MPL-2.0
import json
import pathlib
import sys
import pytest
import base64
import io

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import bridge  # noqa: E402

URL = "http://supplier:8185/public/x?y=1"


def bridge_run(monkeypatch, capsys, rh=(), data=b"ok", req=None):
    calls = []

    class Resp:
        status = 200

        def getheaders(self):
            return list(rh)

        def getheader(self, n):
            return next((v for k, v in rh if k.lower() == n), None)

        def read(self, n):
            calls.append(("read", n))
            return data[:n]

    class Conn:
        def __init__(self, host, port, timeout=None):
            calls.append((host, port))

        def request(self, m, p, body=None, headers=None):
            calls.append((m, p, body, headers))

        def getresponse(self):
            return Resp()

        def close(self):
            calls.append("close")

    monkeypatch.setattr(bridge.http.client, "HTTPConnection", Conn)
    raw = json.dumps(req or {"url": URL}).encode()
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))
    code = None
    try:
        bridge.main()
    except SystemExit as e:
        code = e.code
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    return code, json.loads(lines[0]), calls


def bridge_bad(monkeypatch, capsys, **kw):
    code, out, calls = bridge_run(monkeypatch, capsys, **kw)
    assert code == 1 and out == {"status": 0, "headers": {}, "body": ""}
    return calls


def test_bridge_ok_unambiguous(monkeypatch, capsys):
    data = b'\x00\xff\r\n"}'
    code, out, calls = bridge_run(
        monkeypatch, capsys, rh=[("Content-Length", str(len(data)))], data=data
    )
    assert code is None and out["status"] == 200
    assert base64.b64decode(out["body"], validate=True) == data
    assert out["headers"] == {"Content-Length": str(len(data))}
    assert calls[0] == ("supplier", 8185)
    assert calls[1] == ("GET", "/public/x?y=1", None, {})
    assert ("read", bridge.MAX + 1) in calls and calls[-1] == "close"


@pytest.mark.parametrize(
    "rh",
    [
        [("Content-Type", "a"), ("content-type", "b")],
        [("Content-Length", "2"), ("content-length", "2")],
        [("Access-Control-Allow-Origin", "*"), ("access-control-allow-origin", "x")],
        [("Content-Length", "2"), ("Transfer-Encoding", "chunked")],
        [("Content-Length", "3")],
        [("Content-Length", "+2")],
        [("Content-Length", " 2")],
        [("Content-Length", "١")],
    ],
)
def test_bridge_response_framing(monkeypatch, capsys, rh):
    assert "close" in bridge_bad(monkeypatch, capsys, rh=rh)


def test_bridge_ok_repeatable_vary(monkeypatch, capsys):
    rh = [("Content-Length", "2"), ("Vary", "Origin"), ("vary", "Accept")]
    code, out, calls = bridge_run(monkeypatch, capsys, rh=rh)
    assert code is None and out["status"] == 200
    assert out["headers"] == {"Content-Length": "2", "Vary": "Origin, Accept"}
    assert calls[-1] == "close"


def test_bridge_oversize(monkeypatch, capsys):
    monkeypatch.setattr(bridge, "MAX", 64)
    bridge_bad(monkeypatch, capsys, data=b"x" * 65)


@pytest.mark.parametrize(
    "req",
    [
        {"url": URL, "headers": {"X-A": "1\r\nX-B: 2"}},
        {"url": URL, "headers": {"X-A": "1", "x-a": "2"}},
        {"url": URL, "headers": {"Host": "evil"}},
        {"url": URL, "headers": {"Transfer-Encoding": "chunked"}},
        {"url": URL, "body": "!!notb64"},
        {"url": URL, "method": "TRACE"},
        {"url": "http://u@supplier:8185/x"},
        {"url": "http://disallowed.invalid:8185/x"},
        {"url": "http://supplier/x"},
        {"url": "https://supplier:8185/x"},
        {"url": URL + "#f"},
    ],
)
def test_bridge_request_rejected_before_connect(monkeypatch, capsys, req):
    assert bridge_bad(monkeypatch, capsys, req=req) == []
