# SPDX-License-Identifier: MPL-2.0
"""Stdlib-only attestation: code fingerprint and isolation checks."""

import hashlib
import importlib.metadata as md
import importlib.util
import os
import stat
import socket

FILES = ("__init__.py", "attest.py", "claims.py", "probe.py", "signature.py")
WHEEL_PATH = "/verify/wheelhouse/idta_smt-1.0.0-py3-none-any.whl"
RO_MOUNTS = ("/verify", "/opt/inspection")
FORBIDDEN = ("app", "fastapi", "jwt")
FORBIDDEN_DISTS = ("fastapi", "pyjwt", "app")
_HERE = os.path.dirname(os.path.abspath(__file__))


def _hash_file(path, h):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not-regular")
        while True:
            c = os.read(fd, 1 << 20)
            if not c:
                break
            h.update(c)
    finally:
        os.close(fd)
    return h


def fingerprint() -> str:
    h = hashlib.sha256(b"inspection-fingerprint/1\x00")
    for name in sorted(FILES):
        fh = _hash_file(os.path.join(_HERE, name), hashlib.sha256())
        h.update(name.encode("ascii") + b"\x00" + fh.digest())
    return h.hexdigest()


_IFF_UP, _IFF_LOOPBACK, _IFF_RUNNING = 0x1, 0x8, 0x40


def network_isolated(sys_net="/sys/class/net", proc_net="/proc/net", if_nameindex=None):
    """True only if no non-loopback device can carry traffic. Fail closed."""
    try:
        names = {n for _, n in (if_nameindex or socket.if_nameindex)()}
        devs = {
            n for n in os.listdir(sys_net) if os.path.isdir(os.path.join(sys_net, n))
        }
        if not names or names != devs:
            return False
        loop = set()
        for n in names:
            d = os.path.join(sys_net, n)
            with open(os.path.join(d, "flags")) as f:
                flags = int(f.read().strip(), 0)
            if flags & _IFF_LOOPBACK:
                loop.add(n)
                continue
            with open(os.path.join(d, "operstate")) as f:
                oper = f.read().strip()
            if flags & (_IFF_UP | _IFF_RUNNING) or oper != "down":
                return False
        if not loop:
            return False
        with open(os.path.join(proc_net, "route")) as f:
            if any(line.strip() for line in f.readlines()[1:]):
                return False
        for fn in ("ipv6_route", "if_inet6"):
            with open(os.path.join(proc_net, fn)) as f:
                for line in f:
                    if line.strip() and line.split()[-1] not in loop:
                        return False
        return True
    except Exception:
        return False


def check(wheel_sha):
    """Return None if isolated and pinned, else a fixed reason string."""
    try:
        if _hash_file(WHEEL_PATH, hashlib.sha256()).hexdigest() != wheel_sha:
            return "wheel"
    except Exception:
        return "wheel"
    try:
        if md.version("idta-smt") != "1.0.0":
            return "version"
    except Exception:
        return "version"
    for p in RO_MOUNTS:
        try:
            if not os.statvfs(p).f_flag & os.ST_RDONLY:
                return "rw-mount"
        except Exception:
            return "rw-mount"
    if not network_isolated():
        return "network"
    for m in FORBIDDEN:
        try:
            if importlib.util.find_spec(m) is not None:
                return "forbidden-installed"
        except Exception:
            return "forbidden-installed"
    for d in FORBIDDEN_DISTS:
        try:
            md.distribution(d)
            return "forbidden-installed"
        except md.PackageNotFoundError:
            pass
        except Exception:
            return "forbidden-installed"
    return None
