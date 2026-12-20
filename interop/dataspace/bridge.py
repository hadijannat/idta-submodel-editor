#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
import base64
import http.client
import json
import sys
from urllib.parse import urlsplit

MAX = 48 * 1024 * 1024
EDC = {8188, 8181, 8185, 8184}
ALLOW = {(h, p) for h in ("supplier", "buyer", "denied") for p in EDC}
ALLOW |= {("dtr", 8080), ("basyx", 8081)}
METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
DROP = {"host", "content-length", "transfer-encoding", "connection"}
SINGLE = {
    "content-length",
    "transfer-encoding",
    "content-type",
    "content-encoding",
    "content-range",
    "cache-control",
    "x-content-type-options",
    "location",
    "access-control-allow-origin",
    "access-control-allow-credentials",
}


def fail():
    sys.stdout.write('{"status":0,"headers":{},"body":""}\n')
    sys.exit(1)


def main():
    raw = sys.stdin.buffer.read(MAX * 2)
    if len(raw) >= MAX * 2:
        fail()
    req = json.loads(raw)
    u = urlsplit(req["url"])
    if u.scheme != "http" or u.username or u.password or u.fragment:
        fail()
    host, port = u.hostname, u.port
    if (host, port) not in ALLOW or u.netloc != f"{host}:{port}":
        fail()
    method = str(req.get("method", "GET")).upper()
    if method not in METHODS:
        fail()
    hdrs = {}
    seen = set()
    for k, v in (req.get("headers") or {}).items():
        k, v = str(k), str(v)
        if any(c in k + v for c in "\r\n\0") or k.lower() in DROP:
            fail()
        if k.lower() in seen:
            fail()
        seen.add(k.lower())
        hdrs[k] = v
    body = req.get("body")
    try:
        body = base64.b64decode(body, validate=True) if body else None
    except (ValueError, TypeError):
        fail()
    if body is not None and len(body) > MAX:
        fail()
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    conn = http.client.HTTPConnection(host, port, timeout=15)
    try:
        conn.request(method, path, body=body, headers=hdrs)
        r = conn.getresponse()
        rh = [k.lower() for k, _ in r.getheaders()]
        dup = {k for k in rh if rh.count(k) > 1}
        if dup & SINGLE or ("content-length" in rh and "transfer-encoding" in rh):
            fail()
        data = r.read(MAX + 1)
        if len(data) > MAX:
            fail()
        cl = r.getheader("content-length")
        merged = {}
        for k, v in r.getheaders():
            m = next((x for x in merged if x.lower() == k.lower()), k)
            merged[m] = f"{merged[m]}, {v}" if m in merged else v
        if cl is not None and (
            not (cl.isascii() and cl.isdigit()) or int(cl) != len(data)
        ):
            fail()
        out = {
            "status": r.status,
            "headers": merged,
            "body": base64.b64encode(data).decode("ascii"),
        }
    finally:
        conn.close()
    sys.stdout.write(json.dumps(out) + "\n")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        fail()
