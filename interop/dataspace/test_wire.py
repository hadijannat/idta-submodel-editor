# SPDX-License-Identifier: MPL-2.0
"""The worker's own client and listener: limits, addresses, and who may talk to whom."""

import os
import socket
import ssl
import tempfile
import threading
import time
from pathlib import Path

import pytest

import keys
import wire
from transport import TransportError


@pytest.fixture
def folder():
    # A path of a local socket may have about a hundred letters.
    with tempfile.TemporaryDirectory(prefix="w", dir="/tmp") as d:
        yield Path(d)


@pytest.fixture
def serve():
    running = []

    def begin(answer, where=("127.0.0.1", 0), **more):
        running.append(wire.Listener(where, answer, **more).start())
        at = running[-1].server_address
        return f"unix://{at}" if isinstance(at, str) else f"http://127.0.0.1:{at[1]}"

    yield begin
    for one in running:
        one.stop()


def echo(method, path, headers, body):
    said = f"{method} {path} {headers.get('X-Api-Key')} ".encode() + body
    return 200, "text/plain", said


def raw_server(said, close=True, delay=0.0):
    """A server that answers exactly these bytes."""
    listening = socket.create_server(("127.0.0.1", 0))

    def once():
        conn, _ = listening.accept()
        conn.recv(65536)
        for part in said:
            try:
                conn.sendall(part)
            except OSError:
                break
            time.sleep(delay)
        if close:
            conn.close()

    threading.Thread(target=once, daemon=True).start()
    return f"http://127.0.0.1:{listening.getsockname()[1]}"


def test_a_request_and_its_answer(serve, folder):
    for where in (serve(echo), serve(echo, where=folder / "s")):
        got = wire.ask(where, "PUT", "/a?b=1", b"xyz", {"X-Api-Key": "k"})
        assert (got[0], got[2]) == (200, b"PUT /a?b=1 k xyz")
        assert wire.ask(where, "GET", "")[2] == b"GET / None "


@pytest.mark.parametrize(
    "url",
    [
        "http://supplier:8188",
        "http://10.0.0.1/",
        "ftp://127.0.0.1",
        "https://",
        "https://user:word@host/",
        "https://host/?a=1",
        "https://host/#a",
        "https://host:port/",
        "unix://host/a",
        "unix:a",
        "file:///etc/hosts",
        "",
    ],
)
def test_addresses_that_are_not_accepted(url):
    with pytest.raises(ValueError):
        wire.base(url)


@pytest.mark.parametrize(
    "url", ["https://a.example/x", "http://127.0.0.1:1", "http://[::1]:1", "unix:///a"]
)
def test_addresses_that_are_accepted(url):
    assert wire.base(url) == url


@pytest.mark.parametrize(
    "said",
    [
        b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\nContent-Length: 2\r\n\r\nab",
        b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nab",
        b"HTTP/1.1 200 OK\r\nCache-Control: a\r\nCache-Control: b\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 5000\r\n\r\n" + b"a" * 5000,
        b"nonsense\r\n\r\n",
        b"",
    ],
)
def test_an_unusual_answer_is_not_used(said):
    with pytest.raises(TransportError):
        wire.ask(raw_server([said]), "GET", "/", limit=4000)


def test_a_redirect_is_only_an_answer(serve):
    def answer(*_):
        return 302, "text/plain", b"", (("Location", "http://127.0.0.1:1/"),)

    assert wire.ask(serve(answer), "GET", "/")[0] == 302


def test_an_answer_that_trickles_in_ends_with_the_whole_time():
    slow = [b"HTTP/1.1 200 OK\r\n"] + [b"X-A: b\r\n"] * 100
    began = time.monotonic()
    with pytest.raises(TransportError):
        wire.ask(raw_server(slow, delay=0.2), "GET", "/", whole=1)
    assert time.monotonic() - began < 3


@pytest.mark.parametrize("path", ["/a b", "/a\r\nX: y", "a", "/ä"])
def test_a_path_that_could_carry_more_is_refused(path):
    with pytest.raises(TransportError, match="not allowed"):
        wire.ask("http://127.0.0.1:1", "GET", path)


def test_the_environment_cannot_put_a_proxy_in_between(serve, monkeypatch):
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    assert wire.ask(serve(echo), "GET", "/")[0] == 200


# --- TLS ------------------------------------------------------------------------------


@pytest.fixture
def secure(serve, folder):
    cert, key = keys.tls(folder)
    url = serve(echo, tls=wire.certificate(cert, key))
    return url.replace("http:", "https:"), str(cert), folder


def test_only_a_known_certificate_is_trusted(secure):
    url, cert, folder = secure
    assert wire.ask(url, "GET", "/", ca=cert)[0] == 200
    (folder / "other").mkdir()
    other, _ = keys.tls(folder / "other")
    for ca in (None, str(other)):
        with pytest.raises(TransportError, match="SSLCertVerificationError"):
            wire.ask(url, "GET", "/", ca=ca)
    named = url.replace("127.0.0.1", "localhost")  # not the name it was made for
    with pytest.raises(TransportError):
        wire.ask(named, "GET", "/", ca=cert)


def test_the_partners_authority_vouches_for_the_partner_only(secure, serve, folder):
    """Otherwise the partner could pose as our own connector and get its key."""
    theirs, cert, _ = secure
    (folder / "own").mkdir()
    mine, key = keys.tls(folder / "own")
    own = serve(echo, tls=wire.certificate(mine, key)).replace("http:", "https:")
    a, b = "http://buyer:8188/management", "http://supplier:8185/public"

    def reach(connector, download):
        made = {a: connector, b: download}
        return wire.Direct("buyer", folder, made, str(mine), {b: cert})

    good = reach(own, theirs)
    assert good.request("GET", a)[0] == good.request("GET", b)[0] == 200
    for url, made in ((a, reach(theirs, theirs)), (b, reach(own, own))):
        with pytest.raises(TransportError, match="SSLCertVerificationError"):
            made.request("GET", url)


def test_a_socket_can_be_opened_to_one_group(serve, folder):
    group = os.getegid()
    os.chown(folder, -1, group)
    for mode in (0o700, 0o750, 0o711, 0o730):
        os.chmod(folder, mode)
        with pytest.raises(ValueError, match="0710"):
            serve(echo, where=folder / "s", group=group)
    os.chmod(folder, 0o710)
    other = next(g for g in range(1, 9) if g != group)
    with pytest.raises(ValueError, match="belong to that group"):
        serve(echo, where=folder / "s", group=other)
    with pytest.raises(ValueError, match="this user alone"):
        serve(echo, where=folder / "s")
    where = serve(echo, where=folder / "s", group=group)
    st = os.stat(folder / "s")
    assert (st.st_mode & 0o777, st.st_gid) == (0o660, group)
    assert wire.ask(where, "GET", "/")[0] == 200


def test_what_is_turned_away_is_counted(folder):
    one = wire.Listener(("127.0.0.1", 0), lambda *a: (422,), limit=10).start()
    url = f"http://127.0.0.1:{one.server_address[1]}"
    assert say(url, b"POST / HTTP/1.1\r\nContent-Length: 11\r\n\r\n")[9:12] == b"413"
    assert wire.ask(url, "GET", "/")[0] == 422
    one.stop()
    assert one.refused == 2


def test_an_open_key_file_is_not_used(folder):
    cert, key = keys.tls(folder)
    os.chmod(key, 0o640)
    with pytest.raises(ValueError, match="this user alone"):
        wire.certificate(cert, key)


def test_a_client_that_says_nothing_holds_up_nobody(serve, folder):
    cert, key = keys.tls(folder)
    url = serve(echo, tls=wire.certificate(cert, key), wait=1)
    port = int(url.rsplit(":", 1)[1])
    silent = [socket.create_connection(("127.0.0.1", port)) for _ in range(5)]
    began = time.monotonic()
    https = url.replace("http:", "https:")
    assert wire.ask(https, "GET", "/", ca=str(cert))[0] == 200
    assert time.monotonic() - began < 0.9
    for s in silent:  # and each is dropped when its time is over
        s.settimeout(5)
        assert s.recv(1) == b""


@pytest.mark.parametrize("secure", [False, True])
def test_a_client_that_sends_a_byte_now_and_then_is_cut_off(serve, folder, secure):
    cert, key = keys.tls(folder)
    more = {"tls": wire.certificate(cert, key)} if secure else {}
    url, began = serve(echo, wait=1, **more), time.monotonic()
    s = socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1])))
    if secure:
        trust = ssl.create_default_context(cafile=str(cert))
        trust.minimum_version = ssl.TLSVersion.TLSv1_2
        s = trust.wrap_socket(s, server_hostname="127.0.0.1")
    s.sendall(b"GET / HTTP/1.1\r\n")
    with pytest.raises(OSError):
        while time.monotonic() - began < 6:
            s.sendall(b"X-A: b\r\n")
            time.sleep(0.2)
    assert time.monotonic() - began < 4


# --- the listener ---------------------------------------------------------------------


def say(url, raw):
    with socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1]))) as s:
        s.settimeout(5)
        s.sendall(raw)
        got = b""
        while part := s.recv(65536):
            got += part
    return got.split(b"\r\n")[0]


@pytest.mark.parametrize(
    "head, status",
    [
        (b"Content-Length: 5\r\nContent-Length: 5", 411),
        (b"Transfer-Encoding: chunked", 411),
        (b"Content-Length: -1", 400),
        (b"Content-Length: 101", 413),
        (b"Content-Length: 1e1", 400),
    ],
)
def test_a_request_without_one_clear_length_is_refused(serve, head, status):
    url = serve(echo, limit=100)
    got = say(url, b"POST / HTTP/1.1\r\nHost: a\r\n" + head + b"\r\n\r\nabcde")
    assert int(got.split()[1]) == status


def test_a_defect_is_told_to_nobody(serve):
    def answer(*_):
        raise RuntimeError("secret detail")

    status, _, body = wire.ask(serve(answer), "GET", "/")
    assert (status, body) == (500, b"{}")


def test_only_so_many_connections_are_served_at_once(serve):
    go = threading.Event()

    def answer(*_):
        go.wait(10)
        return 200, "text/plain", b"late"

    url, got = serve(answer, most=2), []
    busy = [
        threading.Thread(target=lambda: got.append(wire.ask(url, "GET", "/")[0]))
        for _ in range(2)
    ]
    for t in busy:
        t.start()
    time.sleep(0.3)
    with pytest.raises(TransportError):
        wire.ask(url, "GET", "/")
    go.set()
    for t in busy:
        t.join()
    assert got == [200, 200] and wire.ask(url, "GET", "/")[0] == 200


def test_a_local_socket_needs_a_private_folder(serve, folder):
    os.chmod(folder, 0o755)
    with pytest.raises(ValueError, match="this user alone"):
        serve(echo, where=folder / "s")


# --- the address table ----------------------------------------------------------------


@pytest.fixture
def direct(serve, folder):
    (folder / "buyer").mkdir()
    key = folder / "buyer" / "management.key"
    key.write_text("k" * 32)
    os.chmod(key, 0o600)
    routes = {
        "http://buyer:8188/management": serve(echo) + "/edc/",
        "http://supplier:8185/public": serve(echo) + "/data/public",
    }
    return wire.Direct("buyer", folder, routes)


def test_a_worker_reaches_what_its_settings_name_and_nothing_else(direct):
    where = "http://buyer:8188/management/v3/assets"
    assert direct.request("GET", where)[2] == b"GET /edc/v3/assets None "
    where = "http://supplier:8185/public"
    assert direct.request("GET", where)[2] == b"GET /data/public None "
    for url in (
        "http://supplier:8188/management/v3/assets",
        "http://buyer:8188/managementx/v3",
        "http://buyer:8188/",
        "http://supplier:8185/public.other",
        "http://dtr:8080/api/v3/shell-descriptors",
    ):
        with pytest.raises(TransportError, match="not in the settings"):
            direct.request("GET", url)


def test_a_worker_has_the_key_of_its_own_connector_only(direct, folder):
    with pytest.raises(TransportError, match="invalid JSON"):  # it did ask
        direct.management("buyer", "GET", "/v3/assets")
    assert (
        b"kkkk"
        in direct.request(
            "GET", "http://buyer:8188/management/", headers={"X-Api-Key": "k" * 32}
        )[2]
    )
    with pytest.raises(TransportError, match="not our own"):
        direct.management("supplier", "GET", "/v3/assets")
    os.chmod(folder / "buyer" / "management.key", 0o644)
    with pytest.raises(TransportError, match="unreadable"):
        direct.management("buyer", "GET", "/v3/assets")


def test_the_oldest_accepted_protocol_is_tls_1_2(folder):
    made = wire.certificate(*keys.tls(folder))
    assert made.minimum_version == ssl.TLSVersion.TLSv1_2
