# SPDX-License-Identifier: MPL-2.0
"""Single-process receiver used only inside a throwaway Docker network."""

from __future__ import annotations

import json
import secrets
import ssl
import sys
import time
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROUTES = {
    "/operations": ("StudioMonitoringDegraded", "page"),
    "/access": ("StudioAccessRefusals", "warn"),
}
TOKENS = {
    "/operations": Path("/run/studio/operations-token"),
    "/access": Path("/run/studio/access-token"),
}


def classify(path: str, message: dict) -> tuple[str, str]:
    name, severity = ROUTES[path]
    expected = {"alertname": name, "severity": severity}
    (event,) = message["alerts"]
    state = message["status"]
    if (
        message["receiver"] != path[1:]
        or message["groupLabels"] != expected
        or message["commonLabels"] != expected
        or event["labels"] != expected
        or set(event["annotations"]) != {"summary"}
        or state not in {"firing", "resolved"}
        or event["status"] != state
        or message["truncatedAlerts"] != 0
    ):
        raise ValueError("Unexpected alert or destination.")
    return name, state


class Receiver(BaseHTTPRequestHandler):
    refuse_once = True

    def log_message(self, *_):
        # Keep headers, URLs and alert bodies out of the report.
        pass

    def reply(self, status: int) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        token = TOKENS.get(self.path)
        if token is None:
            return self.reply(404)
        key = token.read_text()
        if not secrets.compare_digest(
            self.headers.get("Authorization", ""), "Bearer " + key
        ):
            return self.reply(401)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 32_768:
                raise ValueError("Invalid size.")
            name, state = classify(self.path, json.loads(self.rfile.read(size)))
        except (ValueError, KeyError, TypeError):
            print("invalid", flush=True)
            return self.reply(400)
        status = 200
        if self.path == "/operations" and state == "firing" and Receiver.refuse_once:
            Receiver.refuse_once = False
            status = 503
        print(json.dumps([name, state, status, time.monotonic()]), flush=True)
        self.reply(status)


def check_queues():
    """Only discarded credentials from these temporary queues enter this test."""
    context = ssl.create_default_context(cafile="/tls/ca.pem")
    for route, other in (("operations", "access"), ("access", "operations")):
        wrong = TOKENS["/" + other].read_text()
        for headers in ({}, {"Authorization": "Bearer " + wrong}):
            connection = HTTPSConnection("127.0.0.1", 9443, timeout=3, context=context)
            try:
                connection.request("POST", "/" + route, b"{}", headers)
                if connection.getresponse().status != 401:
                    raise RuntimeError("Cross-queue or anonymous access was accepted.")
            finally:
                connection.close()
    print("4 refusals")


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        check_queues()
        sys.exit(0)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain("/tls/tls.crt", "/tls/tls.key")
    with HTTPServer(("0.0.0.0", 9443), Receiver) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.serve_forever()
