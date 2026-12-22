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
        self.unread = False  # a request got no usable answer
        self.erred = False  # the server reported an internal error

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
            self.unread = True
            return 0, b""
        if time.monotonic() >= self.deadline:
            raise TimeoutError
        if not isinstance(status, int) or not 100 <= status <= 599:
            self.unread = True
            return 0, b""
        self.unread |= status in _LATER
        self.erred |= status >= 500
        self.remaining_bytes -= len(data)
        if self.remaining_bytes < 0:
            raise interop.ResponseLimit
        self._content_types = [
            v for k, v in headers.items() if k.lower() == "content-type"
        ]
        return status, data


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Unfaithful(readback.ReadbackError):
    """Trying again cannot help. What was there before is there, or is back."""


CONCEPTS = "conceptDescriptions"
# Answers that say nothing about the content, only that this is a bad moment.
_LATER = frozenset({408, 429, 502, 503, 504})


def _differs(repo: _Repository) -> bool:
    """Whether a failed comparison proves a difference. Raises if it proves nothing."""
    if repo.unread:
        raise readback.ReadbackError("The repository could not be read.") from None
    return True


def _package(product: bytes, target: str):
    package = readback.read_product(product, "aasx", target)
    try:
        routes = {
            (kind, ident): route
            for kind, ident, route in interop._routes(package.environment)
        }
        count = sum(1 for _ in interop._routes(package.environment))
    except (KeyError, TypeError, AttributeError, UnicodeError):
        raise readback.ReadbackError("Expected records are incomplete.") from None
    if not routes or len(routes) != count:
        raise readback.ReadbackError("Expected records are empty or duplicated.")
    return package, routes


def _shells(routes) -> set:
    return {key for key in routes if key[0] == interop.ROOTS[0]}


def _holds(t: Transport, package, keys) -> bool:
    """Whether the repository has exactly this package's version of these records."""
    env = {
        kind: [r for r in records if (kind, r["id"]) in keys]
        for kind, records in package.environment.items()
        if kind in interop.ROOTS
    }
    used = {node.get("value") for node in readback._file_nodes(env).values()}
    parts = [p for p in package.parts if p.path in used]
    repo = _Repository(t)
    try:
        got = readback.retrieve(repo, env)
        found, _, _ = readback.recover_files(repo, env, got, parts, mongodb_files=True)
        if package.format == "aasx-xml":
            readback.align_named_children(env, found)
        readback.restore_qualifier_defaults(env, found)
    except readback.ReadbackError:
        return not _differs(repo)
    return readback.exact_counts(env, found)[2] or not _differs(repo)


def _present(t: Transport, routes) -> set:
    repo, found = _Repository(t), set()
    for key, route in routes.items():
        code = repo.request("GET", route)[0]
        if code == 200:
            found.add(key)
        elif code != 404:
            raise readback.ReadbackError("Repository state is uncertain.")
    return found


def _remove(t: Transport, routes, keys) -> None:
    # Shells first: a submodel is never missing from a shell that is still listed.
    for key in sorted(keys, key=lambda k: interop.ROOTS.index(k[0])):
        try:
            status, _, _ = t.request("DELETE", BASE + routes[key])
        except TransportError:
            raise readback.ReadbackError("Removal outcome unknown.") from None
        if status not in (204, 404):
            raise readback.ReadbackError("Removal was not accepted.")
    if _present(t, {k: routes[k] for k in keys}):
        raise readback.ReadbackError("Records were not removed.")


def _upload(t: Transport, product: bytes) -> bool:
    """False if the server refused. Raises if the outcome or the reason is unknown."""
    body, ctype = interop.multipart("file", "product.aasx", product, _MEDIA)
    try:
        status, _, _ = t.request(
            "POST", BASE + "/upload", body, {"Content-Type": ctype}
        )
    except TransportError:
        raise readback.ReadbackError("Upload outcome unknown.") from None
    if status in _LATER:
        raise readback.ReadbackError("Upload was not accepted.")
    return 200 <= status < 300


def _verified(t: Transport, product: bytes, order: bytes) -> dict | None:
    """The report of an exact read-back, or None if the content differs."""
    for _ in range(2):
        repo = _Repository(t)
        try:
            report, data = readback.read_back(repo, product, order, mongodb_files=True)
            if report.get("passed") is True and data == product:
                return report
        except readback.ReadbackError:
            pass
        _differs(repo)
        if not repo.erred:  # one internal error of the server proves nothing either
            break
    return None


def _take_back(t: Transport, routes, was, free) -> Unfaithful:
    """Remove a package that did not survive, and store the former one again."""
    left = _present(t, {k: r for k, r in routes.items() if k[0] != CONCEPTS})
    free(left)
    _remove(t, routes, left)
    if was is None:
        return Unfaithful("Read-back failed. The package was removed again.")
    body, package, known = was
    main = {k for k in known if k[0] != CONCEPTS}
    if not _upload(t, body) or not _holds(t, package, main):
        raise readback.ReadbackError("The former revision could not be given back.")
    return Unfaithful("Read-back failed. The former revision is back.")


def store(
    t: Transport,
    product: bytes,
    order: bytes,
    *,
    after_upload=None,
    former=(),
    shell=None,
    standing=None,
    begun=(),
    taken=None,
    starting=None,
) -> tuple[dict, bytes]:
    """Store a package and prove by read-back that the repository holds it exactly.

    `former` lists other revisions of the same product that this one may replace, as
    (package, target). One with another shell is another product and is ignored.
    Anything else found under its identifiers is refused. BaSyx cannot replace a
    package in one step, so the old shell and submodels are deleted first. A repeated
    call goes on from whatever an interrupted one left.

    A caller with a durable record gives more: the approved `shell`, the package
    `standing` there last, and the packages whose write was `begun` and not concluded.
    Records of these that match no package are leftovers of ours. `taken` returns the
    (kind, identifier) pairs other products may hold, which are never touched.
    `starting` is called before the first change. If the new package cannot be held,
    the standing one is given back.

    Concepts are shared between products. They are never deleted, and a concept that
    differs is refused: the server would keep its own version and report success.
    """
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
    package, routes = _package(product, receipt["target"])
    if shell is not None and _shells(routes) != {(interop.ROOTS[0], shell)}:
        raise Unfaithful("The approval names another shell.")
    known = [(product, package, routes)]
    others = [(b, *_package(b, target)) for b, target in former]
    known += [o for o in others if _shells(o[2]) == _shells(routes)]

    def free(keys) -> set:
        """What other products hold. Raises if that is one of these identifiers."""
        theirs = set() if taken is None else set(taken())
        if not theirs.isdisjoint(keys):
            raise readback.ReadbackError("Another product has these identifiers.")
        return theirs

    everything = {k: r for _, _, rs in known for k, r in rs.items()}
    found = _present(t, everything)
    own = {k for k in routes if k[0] != CONCEPTS}
    if not found <= set(routes):
        # An identifier that only another revision has may belong to someone else.
        # `free` refuses for `own` later, with its own message.
        found -= free(()) - own
    replaced, newly, report = None, False, None
    if found == set(routes):
        report = _verified(t, product, order)
        if report is None and len(known) == 1 and not begun:
            raise readback.ReadbackError("Read-back verification failed.")
    if report is None:
        concepts = {k for k in found if k[0] == CONCEPTS and k in routes}
        if concepts and not _holds(t, package, concepts):
            raise readback.ReadbackError("A stored concept differs.")
        main = {k for k in found if k[0] != CONCEPTS}
        free(own)  # also what is not there yet: someone may be about to write it
        if main:
            holders = (
                b for b, p, rs in known if main <= set(rs) and _holds(t, p, main)
            )
            replaced = next(holders, None) if len(known) > 1 else None
            ours = {k for b, _, rs in known if b in begun for k in rs}
            if begun:
                ours |= {k for b, _, rs in known if b == standing for k in rs}
            if replaced is None and not main <= ours:
                raise readback.ReadbackError("Repository is partial or holds others.")
        if starting is not None:
            starting()
            try:
                # Nobody else writes from here on. What others hold is never deleted.
                main -= free(own)
            except readback.ReadbackError as exc:
                if begun:
                    raise
                # Taken a moment ago. Waiting as a writer would block that product.
                raise Unfaithful(str(exc)) from None
        if main:
            _remove(t, everything, main)
        newly = _upload(t, product)
        if newly:
            if after_upload is not None:
                after_upload()
            report = _verified(t, product, order)
    if report is None:
        was = next((k for k in known[1:] if k[0] == (standing or replaced)), None)
        if was is None and starting is None:  # no record of what was there
            raise readback.ReadbackError("Read-back verification failed.")
        raise _take_back(t, routes, was, free)
    counted: dict[str, int] = {}
    for kind, _ in routes:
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
        "sha256": _sha(product),
        "orderSha256": _sha(order),
        "passed": True,
    }
    if replaced not in (None, product):
        summary["replaced"] = _sha(replaced)
    return summary, product
