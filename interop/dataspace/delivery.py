# SPDX-License-Identifier: MPL-2.0
"""Protected HTTP pull delivery: staging, buyer proof, fetch."""

import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import time
from pathlib import Path

import jwt
from jwt.algorithms import RSAAlgorithm

AUD = "http://supplier:8185/public"
MAX = 32 * 1024 * 1024
_HEX = re.compile(r"^[0-9a-f]{64}$")
_TOK = re.compile(r"^[\x21-\x7e]{16,8192}$")
_JWT = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
MARK, TOMB, TMP = "enabled", "withdrawn", ".tmp-"


class DeliveryError(RuntimeError):
    pass


def _hex(v):
    if not isinstance(v, str) or not _HEX.fullmatch(v):
        raise DeliveryError("invalid identifier")
    return v


def _opendir(parent, name, create):
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
    fd = os.open(name, _DIR, dir_fd=parent)
    if not stat.S_ISDIR(os.fstat(fd).st_mode):
        os.close(fd)
        raise DeliveryError("not a directory")
    return fd


def _revdir(labroot, rev, create):
    root = os.open(Path(labroot), _DIR)
    try:
        files = _opendir(root, "files", create)
    finally:
        os.close(root)
    try:
        return _opendir(files, rev, create)
    finally:
        os.close(files)


def _publish(d, name, data):
    """Exclusive atomic create: temp + fsync + link (fails if present)."""
    tmp = TMP + secrets.token_hex(16)
    fd = os.open(
        tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=d
    )
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, name, src_dir_fd=d, dst_dir_fd=d, follow_symlinks=False)
    finally:
        try:
            os.unlink(tmp, dir_fd=d)
        except FileNotFoundError:
            pass
        os.fsync(d)


def _reg(d, name):
    """lstat only. Returns None if absent. Rejects symlink, FIFO, dir, etc."""
    try:
        st = os.stat(name, dir_fd=d, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode):
        raise DeliveryError("unexpected entry")
    return st


def _readreg(d, name, limit):
    if _reg(d, name) is None:
        return None
    # O_NONBLOCK: a FIFO swapped in after lstat cannot block open()
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=d)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise DeliveryError("unexpected entry")
        data = f.read(limit + 1)
    if len(data) > limit:
        raise DeliveryError("entry too large")
    return data


def _state(d, prod):
    """Under lock. Returns (enabled, withdrawn).
    Raises if the revision is bound to another product."""
    blob, want = prod + ".aasx", prod.encode()
    for n in os.listdir(d):
        if n.startswith(TMP):
            continue
        if n.endswith(".aasx") and n != blob:
            raise DeliveryError("revision bound to other product")
        if n not in (MARK, TOMB, blob):
            raise DeliveryError("unexpected entry")
        _reg(d, n)
    mark, tomb = _readreg(d, MARK, 64), _readreg(d, TOMB, 64)
    for v in (mark, tomb):
        if v is not None and v != want:
            raise DeliveryError("revision bound to other product")
    return mark is not None, tomb is not None


def _sweep(d):
    for n in os.listdir(d):
        if n.startswith(TMP) and _reg(d, n) is not None:
            os.unlink(n, dir_fd=d)


def _locked(labroot, rev):
    d = _revdir(labroot, rev, True)
    try:
        fcntl.flock(d, fcntl.LOCK_EX)  # released on close
    except BaseException:
        os.close(d)
        raise
    return d


def stage(labroot, revision, product, restored: bytes) -> None:
    rev, prod = _hex(revision), _hex(product)
    if not isinstance(restored, bytes) or not 0 < len(restored) <= MAX:
        raise DeliveryError("invalid size")
    if not secrets.compare_digest(hashlib.sha256(restored).hexdigest(), prod):
        raise DeliveryError("digest mismatch")
    d = _locked(labroot, rev)
    try:
        enabled, withdrawn = _state(d, prod)
        if withdrawn:
            raise DeliveryError("revision withdrawn")  # never re-enable
        _sweep(d)
        blob = prod + ".aasx"
        cur = _readreg(d, blob, MAX)
        if cur is None:
            _publish(d, blob, restored)
        elif not secrets.compare_digest(cur, restored):
            raise DeliveryError("conflicting staged content")
        if not enabled:  # also repairs a lost marker
            _publish(d, MARK, prod.encode())  # marker last, binds product
        os.fsync(d)
    finally:
        os.close(d)


def retire(labroot, revision, product) -> None:
    rev, prod = _hex(revision), _hex(product)
    d = _locked(labroot, rev)
    try:
        enabled, withdrawn = _state(d, prod)  # mismatch -> raise, no tombstone
        if not withdrawn:
            _publish(d, TOMB, prod.encode())  # tombstone first, then marker
        if enabled:
            os.unlink(MARK, dir_fd=d)
        _sweep(d)
        os.fsync(d)
    finally:
        os.close(d)


def _token(token):
    if not isinstance(token, str) or not _TOK.fullmatch(token):
        raise DeliveryError("unsafe token")
    return token


def proof(keys: Path, token: str, revision: str, product: str, *, role="buyer") -> str:
    if role not in ("buyer", "denied"):
        raise DeliveryError("role not allowed")
    tok, rev, prod = _token(token), _hex(revision), _hex(product)
    try:
        base = Path(keys).resolve(strict=True)
        p = base / role / "private.json"
        if p.resolve(strict=True) != p or not stat.S_ISREG(os.lstat(p).st_mode):
            raise DeliveryError("key path invalid")
        key = RSAAlgorithm.from_jwk(json.loads(p.read_text("utf-8")))
        now = int(time.time())
        claims = {
            "iss": "buyer",
            "sub": "buyer",
            "aud": AUD,
            "ath": hashlib.sha256(tok.encode()).hexdigest(),
            "htm": "GET",
            "htu": AUD,
            "revision": rev,
            "product": prod,
            "iat": now,
            "exp": now + 20,
            "jti": secrets.token_urlsafe(24),
        }
        return jwt.encode(claims, key, algorithm="RS256")
    except Exception:
        raise DeliveryError("proof generation failed") from None


def fetch(t, token, proof=None):
    hdrs = {"Authorization": _token(token)}
    if proof is not None:
        if (
            not isinstance(proof, str)
            or len(proof) > 16384
            or not _JWT.fullmatch(proof)
        ):
            raise DeliveryError("unsafe proof")
        hdrs["X-Buyer-Proof"] = proof
    try:
        status, headers, body = t.request("GET", AUD, b"", hdrs)
    except Exception:
        raise DeliveryError("fetch failed") from None
    finally:
        hdrs.clear()
    return status, headers, body
