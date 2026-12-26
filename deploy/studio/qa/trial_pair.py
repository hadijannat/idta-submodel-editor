# SPDX-License-Identifier: MPL-2.0
"""Round-robin, loopback-only TCP pass-through for the two-copy service trial.

Both endpoints are disposable copies of the same installed image. Only the
application terminates TLS. The client keeps its usual per-lab certificate
checks. There is no request parsing, response cache, retry or failover.
"""

from __future__ import annotations

import itertools
import select
import socket
import socketserver
import threading
from contextlib import contextmanager

from lab import LOOPBACK, Lab, _port


class _Flow(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            with socket.create_connection(
                (LOOPBACK, next(self.server.backends)), timeout=5
            ) as backend:
                client = self.request
                client.settimeout(20)
                backend.settimeout(20)
                pipes = {client: backend, backend: client}
                while True:
                    readable, _, _ = select.select(list(pipes), [], [], 40)
                    if not readable:
                        return
                    for source in readable:
                        data = source.recv(65536)
                        if not data:
                            return
                        pipes[source].sendall(data)
        except OSError:
            # Let the browser and the server report each failed request. Never retry.
            return


class _Pair(socketserver.ThreadingTCPServer):
    request_queue_size = 128
    daemon_threads = True


@contextmanager
def service(lab: Lab, image: str, paired: bool):
    if not paired:
        lab.start_web(image)
        yield
        return

    with _Pair((LOOPBACK, lab.web_port), _Flow) as front:
        first = _port()
        lab.start_web(image, paired_port=first)
        second = _port()
        if first == second:
            raise RuntimeError("The pair needs distinct local ports.")
        lab.start_web(image, paired_port=second, peer=True)
        front.backends = itertools.cycle((first, second))
        worker = threading.Thread(target=front.serve_forever, daemon=True)
        worker.start()
        try:
            yield
        finally:
            front.shutdown()
            worker.join(timeout=5)
        if worker.is_alive():
            raise RuntimeError("Local service gateway did not stop.")
