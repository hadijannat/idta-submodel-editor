# SPDX-License-Identifier: MPL-2.0
"""Store and verify an AASX package in BaSyx :8081 through the private transport."""

import hashlib
import pathlib
import sys
import time
import urllib.parse

_BACKEND = pathlib.Path(__file__).resolve().parents[2] / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from scripts import studio_interop as interop  # noqa: E402
from scripts import studio_readback as readback  # noqa: E402

from transport import Transport, TransportError  # noqa: E402

BASE = "http://basyx:8081"
_TIMEOUT = 420.0  # 199 records
_MEDIA = "application/asset-administration-shell-package"


class _Repository(readback.Repository):
    """GET-only receiver over the transport; inherits .json and .attachment."""

    def __init__(self, t: Transport):
        super().__init__(
            urllib.parse.urlsplit(BASE), authorization=None, timeout=_TIMEOUT
        )
        self._t = t

    def request(self, method, path, *args, **kwargs):
        if method != "GET" or args or kwargs:
            raise readback.ReadbackError("Read-back permits GET only.")
        if not isinstance(path, str) or not path.startswith("/") or "//" in path:
            raise readback.ReadbackError("Path is invalid.")
        self._content_types = None
        if time.monotonic() >= self.deadline:
            raise TimeoutError
        try:
            status, headers, data = self._t.request(
                "GET", BASE + path, b"", {"Accept": "*/*"}
            )
        except TransportError:
            return 0, b""
        if time.monotonic() >= self.deadline:
            raise TimeoutError
        if not isinstance(status, int) or not 100 <= status <= 599:
            return 0, b""
        self.remaining_bytes -= len(data)
        if self.remaining_bytes < 0:
            raise interop.ResponseLimit
        self._content_types = [
            v for k, v in headers.items() if k.lower() == "content-type"
        ]
        return status, data


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def store(
    t: Transport, product: bytes, order: bytes, *, after_upload=None
) -> tuple[dict, bytes]:
    if not isinstance(t, Transport):
        raise readback.ReadbackError("Transport is invalid.")
    if (
        not isinstance(product, bytes)
        or not product
        or not isinstance(order, bytes)
        or not order
    ):
        raise readback.ReadbackError("Input is not usable.")
    if after_upload is not None and not callable(after_upload):
        raise readback.ReadbackError("Hook is invalid.")
    receipt = readback.inspect_receipt(product, "aasx", order)
    reader = receipt.get("reader") if isinstance(receipt, dict) else None
    if (
        not isinstance(receipt, dict)
        or receipt.get("passed") is not True
        or not isinstance(reader, dict)
        or reader.get("status") != "passed"
    ):
        raise readback.ReadbackError("The package did not pass inspection.")
    expected = readback.read_product(product, "aasx", receipt["target"]).environment
    try:
        routes = list(interop._routes(expected))
    except (KeyError, TypeError, AttributeError, UnicodeError):
        raise readback.ReadbackError("Expected records are incomplete.") from None
    ids = {(kind, ident) for kind, ident, _ in routes}
    if not routes or len(ids) != len(routes):
        raise readback.ReadbackError("Expected records are empty or duplicated.")

    repo = _Repository(t)
    codes = [repo.request("GET", route)[0] for _, _, route in routes]
    if all(code == 404 for code in codes):
        body, ctype = interop.multipart("file", "product.aasx", product, _MEDIA)
        if time.monotonic() >= repo.deadline:
            raise TimeoutError
        try:
            status, _, _ = t.request(
                "POST", BASE + "/upload", body, {"Content-Type": ctype}
            )
        except TransportError:
            raise readback.ReadbackError("Upload outcome unknown.") from None
        if not 200 <= status < 300:
            raise readback.ReadbackError("Upload was not accepted.")
        newly = True
        if after_upload is not None:
            after_upload()
    elif all(code == 200 for code in codes):
        newly = False
    else:
        raise readback.ReadbackError("Repository state is partial or uncertain.")

    report, verified = readback.read_back(repo, product, order, mongodb_files=True)
    if report.get("passed") is not True or verified is None or verified != product:
        raise readback.ReadbackError("Read-back verification failed.")
    counted: dict[str, int] = {}
    for kind, _ in ids:
        counted[kind] = counted.get(kind, 0) + 1
    summary = {
        "newlyStored": newly,
        "ids": counted,
        "records": int(report.get("records", 0)),
        "files": int(report.get("verifiedFiles", 0)),
        "movedFiles": int(report.get("movedFiles", 0)),
        "bareUuidFiles": int(report.get("bareUuidFiles", 0)),
        "rawExactRecords": int(report.get("rawExactRecords", 0)),
        "restoredExactRecords": int(report.get("restoredExactRecords", 0)),
        "sha256": _sha(verified),
        "orderSha256": _sha(order),
        "passed": True,
    }
    return summary, verified
