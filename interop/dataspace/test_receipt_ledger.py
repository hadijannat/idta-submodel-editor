# SPDX-License-Identifier: MPL-2.0
"""Real on-disk tests for the receipt Ledger (no network)."""

import os
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parent))

from inspection import claims  # noqa: E402
from inspection import signature as S  # noqa: E402
from inspection.claims import Refused  # noqa: E402
from inspection.ledger import Ledger, deliver  # noqa: E402
from test_receipt import binding, NOW  # noqa: E402

KEY, OTHER = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
PEM, OPEM = S.public(KEY), S.public(OTHER)
FP, OFP = claims.sha(PEM), claims.sha(OPEM)


@pytest.fixture
def b():
    return binding()


@pytest.fixture
def side(tmp_path, b):
    out, inn = Ledger(tmp_path / "out"), Ledger(tmp_path / "in")
    raw = S.sign(KEY, b, b["pins"], now=NOW)
    rid = out.put(raw, b, PEM, trusted=FP, forbidden=set(), now=NOW)
    return tmp_path, out, inn, raw, rid


def dl(out, inn, rid, b, pem=PEM, trusted=FP, forbidden=(), now=NOW, **k):
    return deliver(
        out, inn, rid, b, pem, trusted=trusted, forbidden=set(forbidden), now=now, **k
    )


def test_drop_ack_then_restart_adopts_exact(side, b):
    tmp, out, inn, raw, rid = side
    with pytest.raises(TimeoutError):
        dl(out, inn, rid, b, drop_ack=True)
    assert inn.get(rid) == raw and not out.marked(rid)
    out2, inn2 = Ledger(tmp / "out"), Ledger(tmp / "in")
    assert dl(out2, inn2, rid, b) == rid
    assert out2.marked(rid) and inn2.count() == 1 and inn2.get(rid) == raw


def test_absence_sends_once(side, b):
    _, out, inn, raw, rid = side
    assert dl(out, inn, rid, b) == rid and dl(out, inn, rid, b) == rid
    assert inn.count() == 1 and out.marked(rid)


def test_fresh_and_stale_replay(side, b):
    _, out, inn, raw, rid = side
    dl(out, inn, rid, b)
    assert dl(out, inn, rid, b, now=NOW + 599) == rid
    with pytest.raises(Refused, match="stale"):
        dl(out, inn, rid, b, now=NOW + 600)
    with pytest.raises(Refused, match="stale"):
        inn.put(raw, b, PEM, trusted=FP, forbidden=set(), now=NOW + 600)


def test_changed_binding_or_forbidden_refused_on_existing(side, b):
    _, out, inn, raw, rid = side
    dl(out, inn, rid, b)
    other = dict(b, agreementSha256="0" * 64)
    with pytest.raises(Refused, match="wrong-binding"):
        dl(out, inn, rid, other)
    with pytest.raises(Refused, match="forbidden-signer"):
        dl(out, inn, rid, b, forbidden={FP})
    with pytest.raises(Refused, match="forbidden-signer"):
        inn.put(raw, b, PEM, trusted=FP, forbidden={FP}, now=NOW)


def test_altered_signature(side, b):
    _, out, inn, raw, rid = side
    env = claims.parse(raw)
    s = env["signature"]
    env["signature"] = s[:-1] + ("0" if s[-1] != "0" else "1")
    with pytest.raises(Refused, match="bad-signature"):
        inn.put(claims.canonical(env), b, PEM, trusted=FP, forbidden=set(), now=NOW)


def test_competing_receipt_conflict(side, b):
    _, out, inn, raw, rid = side
    comp = S.sign(OTHER, b, b["pins"], now=NOW)
    with pytest.raises(Refused, match="conflict"):
        out.put(comp, b, OPEM, trusted=OFP, forbidden=set(), now=NOW)
    assert out.count() == 1


def test_same_path_and_symlink(side, b):
    tmp, out, inn, raw, rid = side
    with pytest.raises(Refused, match="same-side"):
        dl(out, out, rid, b)
    (tmp / "link").symlink_to(tmp / "out")
    with pytest.raises(Refused, match="dir-not-directory"):
        Ledger(tmp / "link")


def test_permissions(side, b):
    tmp, out, inn, raw, rid = side
    os.chmod(out.db, 0o644)
    with pytest.raises(Refused, match="db-unsafe"):
        out.get(rid)
    os.chmod(out.db, 0o600)
    os.link(out.db, tmp / "hard")
    with pytest.raises(Refused, match="db-unsafe"):
        out.count()
    os.unlink(tmp / "hard")
    os.chmod(out.dir, 0o755)
    with pytest.raises(Refused, match="dir-mode"):
        out.count()


def test_tampered_db(side, b):
    _, out, inn, raw, rid = side
    c = sqlite3.connect(out.db)
    c.execute("UPDATE r SET raw=? WHERE rid=?", (raw + b" ", rid))
    c.commit()
    c.close()
    with pytest.raises(Refused, match="corrupt"):
        out.get(rid)
    with pytest.raises(Refused, match="corrupt"):
        dl(out, inn, rid, b)


def test_concurrent_same_resend(side, b):
    _, out, inn, raw, rid = side
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda _: dl(out, inn, rid, b), range(4)))
    assert res == [rid] * 4 and inn.count() == 1 and out.marked(rid)


def test_only_an_expired_receipt_without_an_answer_is_renewed(side, b):
    _, out, inn, raw, rid = side
    late = NOW + S.MAX_AGE
    trust = dict(trusted=FP, forbidden=set())
    early, new = (S.sign(KEY, b, b["pins"], now=t) for t in (NOW + 1, late))
    with pytest.raises(Refused, match="conflict"):  # the old one is still valid
        out.put(early, b, PEM, **trust, now=NOW + 1, renew=True)
    with pytest.raises(Refused, match="conflict"):  # nobody asked for that
        out.put(new, b, PEM, **trust, now=late)
    assert out.get(rid) == raw
    assert out.put(new, b, PEM, **trust, now=late, renew=True) == rid
    assert out.get(rid) == new and out.count() == 1


def test_an_acknowledged_receipt_is_never_renewed(side, b):
    _, out, inn, raw, rid = side
    dl(out, inn, rid, b)
    late = NOW + S.MAX_AGE
    new = S.sign(KEY, b, b["pins"], now=late)
    with pytest.raises(Refused, match="conflict"):
        out.put(new, b, PEM, trusted=FP, forbidden=set(), now=late, renew=True)
    assert out.get(rid) == raw


def test_a_side_file_may_vanish_while_it_is_checked(side, monkeypatch):
    _, out, *_ = side
    real = os.lstat

    def gone(p, *a, **k):
        if str(p).endswith("-wal"):
            raise FileNotFoundError(p)
        return real(p, *a, **k)

    monkeypatch.setattr(os, "lstat", gone)
    monkeypatch.setattr(os.path, "lexists", lambda p: True)
    out._check()


def test_unknown(side, b):
    _, out, inn, raw, rid = side
    with pytest.raises(Refused, match="unknown"):
        dl(out, inn, "0" * 64, b)
    with pytest.raises(Refused, match="unknown"):
        out._ack("0" * 64, raw)
