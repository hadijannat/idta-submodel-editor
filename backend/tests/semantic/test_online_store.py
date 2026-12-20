# SPDX-License-Identifier: MPL-2.0
"""Private paid-lookup budget and cache store tests (no network; unit = upstream call)."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from app.services.semantic import online_store as store
from app.services.semantic.online_config import Config, OnlineError

NOW = 6_000_000  # minute-aligned


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    d = tmp_path.resolve() / "org" / "eclass"
    d.mkdir(parents=True)
    os.chmod(d, 0o700)
    return Config(
        org="org",
        provider="eclass",
        directory=d,
        release="r",
        host="www.eclass-cdp.com",
        licence="lic",
        rights_until=NOW + 10_000,
        daily_limit=50,
        minute_limit=5,
        cache_seconds=300,
        timeout_seconds=5,
        fingerprint="a" * 64,
        cert=d / "client.pem",
        key=d / "client-key.pem",
    )


def _rows(cfg: Config) -> int:
    with sqlite3.connect(str(cfg.directory / "online.sqlite3")) as c:
        return c.execute("SELECT COUNT(*) FROM cache").fetchone()[0]


def _try(cfg: Config, ident: str, now: int) -> str:
    try:
        return "hit" if store.reserve(cfg, ident, now) is not None else "spent"
    except OnlineError as e:
        return e.code


def test_threads_simultaneous_at_cap(cfg):
    out, barrier = [], threading.Barrier(20)

    def run(i):
        barrier.wait()
        out.append(_try(cfg, f"id{i}", NOW))

    ts = [threading.Thread(target=run, args=(i,)) for i in range(20)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out.count("spent") == cfg.minute_limit
    assert out.count("budget") == 20 - cfg.minute_limit
    assert store.status(cfg, NOW)["remainingMinute"] == 0


def test_subprocesses_simultaneous_at_cap(cfg):
    code = (
        "import sys\n"
        f"from {store.__name__} import reserve\n"
        f"from {Config.__module__} import Config, OnlineError\n"
        "c = Config.model_validate_json(sys.argv[1])\n"
        "try:\n"
        f"    print('spent' if reserve(c, sys.argv[2], {NOW}) is None else 'hit')\n"
        "except OnlineError as e:\n"
        "    print(e.code)\n"
    )
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path))
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", code, cfg.model_dump_json(), f"p{i}"],
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        for i in range(10)
    ]
    out = [p.communicate(timeout=60)[0].strip() for p in procs]
    assert out.count("spent") == cfg.minute_limit
    assert out.count("budget") == 10 - cfg.minute_limit


def test_cache_hit_spends_nothing_and_fingerprint_releases(cfg):
    assert store.reserve(cfg, "x", NOW) is None
    store.finish(cfg, "x", b"body", NOW)
    assert store.reserve(cfg, "x", NOW + 1) == b"body"
    assert store.status(cfg, NOW + 1)["remainingMinute"] == cfg.minute_limit - 1
    rotated = cfg.model_copy(update={"fingerprint": "b" * 64})
    assert store.reserve(rotated, "x", NOW + 2) is None
    store.finish(rotated, "y", b"other", NOW + 2)
    assert store.status(cfg, NOW + 2)["cachedCount"] == 0
    assert _rows(cfg) == 1


def test_ttl_and_rights(cfg):
    short = cfg.model_copy(update={"rights_until": NOW + 10})
    store.finish(short, "z", b"b", NOW)
    assert store.reserve(short, "z", NOW + 9) == b"b"
    with pytest.raises(OnlineError) as e:
        store.reserve(short, "z", NOW + 10)
    assert e.value.code == "unavailable"
    store.finish(short, "q", b"b", NOW + 10)
    assert store.status(short, NOW + 10)["cachedCount"] == 0
    t = NOW + 20
    store.finish(cfg, "x", b"b", t)
    assert store.reserve(cfg, "x", t + cfg.cache_seconds - 1) == b"b"
    assert store.reserve(cfg, "x", t + cfg.cache_seconds) is None


def test_no_cache_policy_never_saves_bodies(cfg):
    nc = cfg.model_copy(update={"cache_seconds": 0})
    assert store.reserve(nc, "x", NOW) is None
    store.finish(nc, "x", b"secret", NOW)
    assert _rows(nc) == 0
    assert store.reserve(nc, "x", NOW) is None
    assert b"secret" not in (nc.directory / "online.sqlite3").read_bytes()


def test_budget_survives_purge_and_restart(cfg):
    day = cfg.model_copy(update={"daily_limit": 3})
    for i in range(3):
        assert store.reserve(day, f"i{i}", NOW + 60 * i) is None
    store.finish(day, "i0", b"b", NOW + 120)
    store.purge(day.directory)
    assert _rows(day) == 0
    restarted = Config.model_validate_json(day.model_dump_json())
    assert _try(restarted, "i0", NOW + 300) == "budget"
    assert store.status(restarted, NOW + 300)["remainingDaily"] == 0


def test_clock_rollback_previous_minute_rejected(cfg):
    for i in range(cfg.minute_limit):
        store.reserve(cfg, f"i{i}", NOW)
    assert _try(cfg, "late", NOW - 1) == "unavailable"
    assert store.status(cfg, NOW)["remainingMinute"] == 0


@pytest.mark.parametrize("target", ["db", "sidecar", "dir"])
def test_invalid_permissions_rejected(cfg, target):
    store.status(cfg, NOW)
    d = cfg.directory
    if target == "db":
        os.chmod(d / "online.sqlite3", 0o644)
    elif target == "sidecar":
        (d / "online.sqlite3-journal").write_bytes(b"")
        os.chmod(d / "online.sqlite3-journal", 0o644)
    else:
        os.chmod(d, 0o755)
    with pytest.raises(OnlineError):
        store.reserve(cfg, "x", NOW)


def test_symlinked_db_rejected(cfg, tmp_path):
    other = tmp_path / "elsewhere"
    other.write_bytes(b"")
    os.chmod(other, 0o600)
    os.symlink(other, cfg.directory / "online.sqlite3")
    with pytest.raises(OnlineError):
        store.reserve(cfg, "x", NOW)


def test_tampered_body_not_served(cfg):
    store.finish(cfg, "x", b"good", NOW)
    with sqlite3.connect(str(cfg.directory / "online.sqlite3")) as c:
        c.execute("UPDATE cache SET body=?", (b"evil",))
    assert store.reserve(cfg, "x", NOW + 1) is None
    assert _rows(cfg) == 0
    assert store.status(cfg, NOW + 1)["remainingMinute"] == cfg.minute_limit - 1
