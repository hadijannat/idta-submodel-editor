# SPDX-License-Identifier: MPL-2.0
import contextlib
import fcntl
import json
import os
import pathlib
import stat
import uuid
import offers
from transport import strict_loads

_MAX = 65536
_KEYS = {"v", "intent", "state", "identity"}


def _err(msg="journal failure"):
    return offers.OfferError(msg)


def _canon(obj):
    try:
        s = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        raise _err("invalid intent") from None
    if len(s) > _MAX // 4:
        raise _err("intent too large")
    return s


def _uuid4(s):
    try:
        u = uuid.UUID(s)
    except (ValueError, TypeError, AttributeError):
        raise _err("invalid identity") from None
    if u.version != 4 or str(u) != s:
        raise _err("invalid identity")
    return s


def _check_fd(fd):
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077 or st.st_uid != os.getuid():
        raise _err("unsafe journal file")
    return st


def _read(p, want):
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        if _check_fd(fd).st_size > _MAX:
            raise _err("journal too large")
        raw = os.read(fd, _MAX + 1)
    finally:
        os.close(fd)
    if len(raw) > _MAX:
        raise _err("journal too large")
    try:
        rec = strict_loads(raw)
    except (ValueError, RecursionError):
        raise _err("corrupt journal") from None
    if (
        not isinstance(rec, dict)
        or set(rec) != _KEYS
        or type(rec["v"]) is not int
        or rec["v"] != 1
    ):
        raise _err("corrupt journal")
    if _canon(rec["intent"]) != want:
        raise _err("intent mismatch")
    if rec["state"] == "pending":
        if rec["identity"] is not None:
            raise _err("corrupt journal")
    elif rec["state"] == "bound":
        _uuid4(rec["identity"])
    else:
        raise _err("corrupt journal")
    return rec


def _write(p, rec):
    data = json.dumps(
        rec, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    if len(data) > _MAX:
        raise _err("journal too large")
    tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        if os.write(fd, data) != len(data):
            raise _err("short write")
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        tmp.unlink(missing_ok=True)
        raise
    os.close(fd)
    try:
        os.replace(tmp, p)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    dfd = os.open(p.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


class Ticket:
    def __init__(self, path, intent, canon, rec):
        self._p, self._c, self._rec = path, canon, rec
        self.intent = intent
        self.existing = rec
        self.ended = frozenset()

    @property
    def identity(self):
        return self._rec["identity"] if self._rec else None

    def prepare(self):
        if self._rec is not None:
            raise _err("journal already exists")
        rec = {
            "v": 1,
            "intent": json.loads(self._c),
            "state": "pending",
            "identity": None,
        }
        _write(self._p, rec)
        self._rec = rec

    def bind(self, ident):
        ident = _uuid4(ident)
        if self._rec is None or self._rec["state"] != "pending":
            raise _err("no pending commit")
        rec = dict(self._rec, state="bound", identity=ident)
        _write(self._p, rec)
        self._rec = rec


# Seconds of lease held when a request leaves. It must exceed the transport timeout,
# because a fence cannot stop a request that was already sent.
LEASE = 180


class Durable:
    """Journal backed by a leased exchange operation instead of a local file."""

    def __init__(self, claim, *, now, ended=()):
        self._claim, self._now = claim, now
        self.existing = None
        # Remote ids of earlier attempts at the same request, all recorded as ended.
        self.ended = frozenset(ended)

    def _call(self, name, *args):
        try:
            return getattr(self._claim, name)(*args)
        except ValueError as exc:  # store conflicts carry fixed, secret-free text
            raise _err(f"claim refused: {exc}") from None

    @property
    def identity(self):
        return self.existing["identity"] if self.existing else None

    def load(self, intent, canon):
        row = self._call("read", self._now())
        if row["kind"] != intent.get("operation") or _canon(row["intent"]) != canon:
            raise _err("intent mismatch")
        self.intent = intent
        self.existing = {
            "requested": None,
            "prepared": {"state": "pending", "identity": None},
            "bound": {"state": "bound", "identity": row["remote"]},
        }[row["state"]]

    def prepare(self):
        self._call("renew", self._now(), LEASE)
        self._call("prepare", self.intent, self._now())
        self.existing = {"state": "pending", "identity": None}

    def bind(self, ident):
        self._call("bind", _uuid4(ident), self._now())
        self.existing = {"state": "bound", "identity": ident}


@contextlib.contextmanager
def action(path, intent):
    if not isinstance(intent, dict):
        raise _err("invalid intent")
    canon = _canon(intent)
    if isinstance(path, Durable):
        path.load(intent, canon)
        yield path
        return
    p = pathlib.Path(path)
    try:
        lfd = os.open(
            p.with_name(p.name + ".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
        )
    except OSError:
        raise _err("journal lock failure") from None
    try:
        try:
            _check_fd(lfd)
            fcntl.flock(lfd, fcntl.LOCK_EX)
            rec = _read(p, canon)
        except OSError:
            raise _err() from None
        t = Ticket(p, intent, canon, rec)
        try:
            yield t
        except OSError:
            raise _err() from None
    finally:
        os.close(lfd)
