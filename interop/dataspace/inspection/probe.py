# SPDX-License-Identifier: MPL-2.0
"""Buyer probe: init | hold | inspect | inspect-candidate. Runs with network=none.

The vault keeps the buyer's key and every order the buyer has placed. An inspection names
one of those orders and brings none. It proves the file against that order. Which order it
is, and what the receipt says about agreement and transfer, is the statement of the buyer's
worker: nothing in here can check it.
"""

import os
import stat
import sys
import time
import tempfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .claims import canonical, parse, sha, Refused, require
from .signature import sign, public
from .claims import snapshot, WHEEL
from .attest import check

VAULT, KEY = "/vault", "/vault/key.pem"
ORDER_IN, WHICH, PRODUCT, BINDING = (
    "/buyer/order.json",
    "/input/order.sha256",
    "/input/product.aasx",
    "/input/binding.json",
)
CAP = {"order": 1 << 20, "product": 256 << 20, "binding": 1 << 20, "key": 4096}
FORBIDDEN = ("app", "fastapi", "jwt")
REASONS = frozenset(
    {
        "received-digest",
        "pins-mismatch",
        "binding-shape",
        "held-order-changed",
        "order-not-held",
        "not-passed",
    }
)


def _read(path, cap):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_size <= cap, "input-shape")
        buf = b""
        while len(buf) <= cap:
            c = os.read(fd, 1 << 20)
            if not c:
                break
            buf += c
        require(len(buf) <= cap, "input-size")
        return buf
    finally:
        os.close(fd)


def _write_once(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400)
    try:
        require(os.write(fd, data) == len(data), "short write")
        os.fsync(fd)
    finally:
        os.close(fd)


def _guard():
    for m in FORBIDDEN:
        require(
            m not in sys.modules
            and not any(k.startswith(m + ".") for k in sys.modules),
            "forbidden-import",
        )
    require(stat.S_ISDIR(os.lstat(VAULT).st_mode), "vault")
    bad = check(WHEEL)
    require(bad is None, "env-%s" % bad)


def _place(which):
    ok = isinstance(which, str) and len(which) == 64
    require(ok and set(which) <= set("0123456789abcdef"), "order-name")
    return f"{VAULT}/order-{which}.json"


def _held(which):
    place = _place(which)
    require(os.path.lexists(place), "order-not-held")
    order = _read(place, CAP["order"])
    require(sha(order) == which, "held-order-changed")
    return order


def _keep(order):
    parse(order)  # must be well-formed JSON (duplicate keys rejected)
    _write_once(_place(sha(order)), order)


def _observe(order):
    # Private, buyer-owned copy so the reader and snapshot see identical bytes.
    from idta_smt.verifier import StudioError, inspect_files

    product = _read(PRODUCT, CAP["product"])
    with tempfile.TemporaryDirectory(dir="/tmp") as d:
        p = os.path.join(d, "product.aasx")
        _write_once(p, product)
        try:
            report = inspect_files(_place(sha(order)), p)
        except StudioError:  # not even readable as a product
            raise Refused("not-passed") from None
    _held(sha(order))
    try:
        return snapshot(order, product, report), report
    except Refused:
        raise Refused("not-passed") from None


def init():
    _guard()
    order = _read(ORDER_IN, CAP["order"])
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    _write_once(KEY, pem)
    _keep(order)
    return canonical(
        {"publicPem": public(key).decode("ascii"), "orderSha256": sha(order)}
    )


def hold():
    """One more order. The buyer's own act, and never part of an inspection."""
    _guard()
    order = _read(ORDER_IN, CAP["order"])
    if not os.path.lexists(_place(sha(order))):
        _keep(order)
    return canonical({"orderSha256": sha(_held(sha(order)))})


def inspect():
    _guard()
    require(not os.path.lexists(ORDER_IN), "external-order")
    key = serialization.load_pem_private_key(_read(KEY, CAP["key"]), None)
    require(isinstance(key, Ed25519PrivateKey), "key-type")
    binding = parse(_read(BINDING, CAP["binding"]))
    require(
        isinstance(binding, dict) and isinstance(binding.get("pins"), dict),
        "binding-shape",
    )
    want = binding["pins"].get("productSha256")
    require(isinstance(want, str) and len(want) == 64, "binding-shape")
    require(sha(_read(PRODUCT, CAP["product"])) == want, "received-digest")
    observed, report = _observe(_held(binding["pins"].get("orderSha256")))
    require(observed.get("productSha256") == want, "received-digest")
    require(canonical(observed) == canonical(binding["pins"]), "pins-mismatch")
    raw = sign(key, binding, observed, now=int(time.time()))
    return canonical({"envelope": parse(raw), "inspection": report})


def inspect_candidate():
    _guard()
    require(not os.path.lexists(ORDER_IN), "external-order")
    order = _held(_read(WHICH, 64).decode("ascii"))
    observed, _ = _observe(order)
    require(observed["orderSha256"] == sha(order), "order-mismatch")
    if os.path.lexists(BINDING):
        b = parse(_read(BINDING, CAP["binding"]))
        require(
            isinstance(b, dict) and canonical(b.get("pins")) == canonical(observed),
            "pins-mismatch",
        )
    return canonical({"pins": observed})  # no key, signer or party identity


CMDS = {
    "init": init,
    "hold": hold,
    "inspect": inspect,
    "inspect-candidate": inspect_candidate,
}


def main(argv):
    if len(argv) != 1 or argv[0] not in CMDS:
        sys.stderr.write(
            "usage: python -m inspection.probe init|hold|inspect|inspect-candidate\n"
        )
        return 2
    try:
        out = CMDS[argv[0]]()
    except Refused as e:
        r = str(e)
        sys.stdout.buffer.write(canonical({"refused": r if r in REASONS else "other"}))
        sys.stdout.flush()
        return 3
    except BaseException:
        sys.stderr.write("refused: internal\n")  # never print tracebacks
        return 1
    sys.stdout.buffer.write(out)
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
