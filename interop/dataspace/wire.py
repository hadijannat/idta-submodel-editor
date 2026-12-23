# SPDX-License-Identifier: MPL-2.0
"""A small HTTP client and listener with fixed limits, over TCP, TLS or a local socket.

The client reaches only the addresses in its table. It follows no redirect, reads no
proxy from the environment, and gives up on a request after a fixed time as a whole.
"""

import http.client
import os
import re
import socket
import socketserver
import ssl
import stat
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit

from transport import Transport, TransportError

MAX = 48 * 1024 * 1024
CONNECT, WHOLE = 10, 30  # seconds. `worker.MARGIN` counts on the second one.
METHODS = {"GET", "POST", "PUT", "DELETE"}
SINGLE = {
    "content-length",
    "transfer-encoding",
    "content-type",
    "content-encoding",
    "content-range",
    "cache-control",
    "x-content-type-options",
    "location",
}
_KEY = re.compile(r"[\x21-\x7e]{8,512}")


def private(path: Path, *, folder=False, group=None) -> Path:
    """A file or folder that nobody but its owner can open.

    A `group` may pass through a folder to a name it knows, and do nothing else there.
    """
    path = Path(path)
    st = os.lstat(path)
    kind = stat.S_ISDIR if folder else stat.S_ISREG
    ours = kind(st.st_mode) and st.st_uid == os.geteuid()
    if group is not None:
        if not ours or st.st_gid != group or st.st_mode & 0o077 != 0o010:
            raise ValueError(f"{path} must have mode 0710 and belong to that group")
    elif not ours or st.st_mode & 0o077:
        raise ValueError(f"{path} must belong to this user alone")
    return path


class _Unix(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


def _open(base, ca):
    u = urlsplit(base)
    if u.scheme == "unix":
        return _Unix(u.path, CONNECT), ""
    if u.scheme == "https":
        trust = ssl.create_default_context(cafile=ca)
        trust.minimum_version = ssl.TLSVersion.TLSv1_2
        made = http.client.HTTPSConnection(
            u.hostname, u.port, timeout=CONNECT, context=trust
        )
        return made, u.path.rstrip("/")
    return http.client.HTTPConnection(
        u.hostname, u.port, timeout=CONNECT
    ), u.path.rstrip("/")


def base(url: str) -> str:
    """An address from the settings, checked."""
    u = urlsplit(url)
    local = u.hostname in ("127.0.0.1", "::1", "localhost")
    if u.username or u.password or u.query or u.fragment:
        raise ValueError(f"{u.scheme}://{u.hostname}: only a plain address")
    if u.scheme == "unix" and u.path.startswith("/") and not u.netloc:
        return url
    if u.scheme == "https" and u.hostname or u.scheme == "http" and local:
        u.port  # raises when it is no number
        return url
    raise ValueError(f"{url}: https is needed, except on this computer")


def _cut(sock):
    """End a connection in both directions, also for copies of the socket."""
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def ask(where, method, path, body=b"", headers=None, ca=None, limit=MAX, whole=WHOLE):
    """One request and its whole answer. Everything unusual is a `TransportError`."""
    if method not in METHODS or path[:1] not in ("", "/", "?") or len(body) > limit:
        raise TransportError("request not allowed")
    if any(c <= " " or c > "~" for c in path):
        raise TransportError("request not allowed")
    began, conn, timer = time.monotonic(), None, None
    try:
        conn, prefix = _open(where, ca)
        conn.connect()
        left = whole - (time.monotonic() - began)
        if left <= 0:
            raise TransportError("no time left to send the request")
        sock = conn.sock
        sock.settimeout(left)

        timer = threading.Timer(left, _cut, (sock,))
        timer.daemon = True
        timer.start()
        head = {"Connection": "close", "Accept-Encoding": "identity", **(headers or {})}
        conn.request(method, prefix + path or "/", body=body or None, headers=head)
        got = conn.getresponse()
        names = [k.lower() for k, _ in got.getheaders()]
        if any(names.count(k) > 1 for k in SINGLE & set(names)):
            raise TransportError("ambiguous answer")
        if "content-length" in names and "transfer-encoding" in names:
            raise TransportError("ambiguous answer")
        raw = got.read(limit + 1)
        if len(raw) > limit:
            raise TransportError("answer too large")
        if got.length:
            raise TransportError("answer cut short")
        if time.monotonic() - began >= whole:
            raise TransportError("no answer in time")
        merged = {}
        for k, v in got.getheaders():
            merged[k] = f"{merged[k]}, {v}" if k in merged else v
        return got.status, merged, raw
    except TransportError:
        raise
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise TransportError(f"no usable answer ({type(exc).__name__})") from None
    finally:
        if timer:
            timer.cancel()
        if conn:
            conn.close()


class Direct(Transport):
    """The transport of one worker: a table of addresses, which is all it can reach.

    The code asks for the lab's addresses. `routes` says where each of them really is.
    `partner` names the certificate authority of those that belong to the other company:
    it must not be able to vouch for one of our own services.
    """

    def __init__(self, role, keys, routes, ca=None, partner=None):
        self._role, self._keys = role, Path(keys)
        self._routes = {k: base(v) for k, v in routes.items()}
        self._ca, self._partner, self._container = ca, partner or {}, None

    def request(self, method, url, body=b"", headers=None):
        for start, where in self._routes.items():
            rest = url[len(start) :]
            if url.startswith(start) and rest[:1] in ("", "/", "?"):
                trust = self._partner.get(start, self._ca)
                return ask(where, method, rest, body, headers, trust)
        raise TransportError("address not in the settings")

    def _key(self, role):
        if role != self._role:
            raise TransportError("not our own connector")
        try:
            file = private(self._keys / role / "management.key")
            found = file.read_text("ascii").strip()
        except (OSError, ValueError):
            raise TransportError("management key unreadable") from None
        if not _KEY.fullmatch(found):
            raise TransportError("management key unusable")
        return found


class Listener(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """Answers each request with `answer(method, path, headers, body)`.

    It returns a status, a content type and a body. Every connection carries one request,
    has a fixed time for it, and counts against a fixed number of them.
    """

    daemon_threads, allow_reuse_address, request_queue_size = True, True, 32

    def __init__(
        self, where, answer, tls=None, limit=MAX, wait=15, most=16, group=None
    ):
        self._answer, self._tls, self._limit, self._wait = answer, tls, limit, wait
        self._free = threading.BoundedSemaphore(most)
        self.path, self._group = None, group
        self.refused = 0  # requests turned away or broken off, for the log
        if isinstance(where, tuple):
            self.address_family = socket.AF_INET6 if ":" in where[0] else socket.AF_INET
        else:  # a socket in a folder that only its owner can enter, or one group too
            self.address_family, self.path = socket.AF_UNIX, str(where)
            private(Path(where).parent, folder=True, group=group)
            Path(where).unlink(missing_ok=True)
            where = self.path
        super().__init__(where, None)

    def server_bind(self):
        # TCPServer would ask the name service who we are.
        if self.path is None:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(self.server_address)
        if self._group is not None:
            os.chown(self.path, -1, self._group)
            os.chmod(self.path, 0o660)
        self.server_address = self.socket.getsockname()

    def process_request(self, request, client_address):
        if not self._free.acquire(blocking=False):
            self.refused += 1
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._free.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._free.release()

    def finish_request(self, request, client_address):
        request.settimeout(self._wait)
        # `shutdown_request` would end the sending direction only, and TLS reads from a
        # copy: a client that sends a byte now and then would never be cut off.
        timer = threading.Timer(self._wait, _cut, (request,))
        timer.daemon = True
        timer.start()
        try:
            if self._tls:  # here, so a slow client holds up nobody else
                with self._tls.wrap_socket(request.dup(), server_side=True) as secure:
                    _Handler(secure, client_address, self)
            else:
                _Handler(request, client_address, self)
        finally:
            timer.cancel()

    def handle_error(self, request, client_address):
        self.refused += 1  # a client that went away or spoke nonsense

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()


class _Handler(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version = "HTTP/1.1", "studio", ""

    def _do(self):
        self.close_connection = True
        size = self.headers.get_all("Content-Length") or ["0"]
        if self.headers.get("Transfer-Encoding") or len(size) != 1:
            return self._say(411)
        if not re.fullmatch(r"[0-9]{1,9}", size[0]):
            return self._say(400)
        if int(size[0]) > self.server._limit:
            return self._say(413)
        body = self.rfile.read(int(size[0]))
        if len(body) != int(size[0]):
            return self._say(400)
        try:
            said = self.server._answer(self.command, self.path, self.headers, body)
        except Exception:  # never tell a client why
            return self._say(500)
        self._say(*said)

    do_GET = do_POST = do_PUT = do_DELETE = _do

    def _say(self, status, kind="application/json", body=b"{}", headers=()):
        if status >= 400 and status != 404:
            self.server.refused += 1
        self.send_response_only(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def certificate(cert, key) -> ssl.SSLContext:
    made = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    made.minimum_version = ssl.TLSVersion.TLSv1_2
    made.load_cert_chain(cert, private(Path(key)))
    return made
