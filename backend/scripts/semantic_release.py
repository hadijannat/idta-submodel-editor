#!/usr/bin/env python
# SPDX-License-Identifier: MPL-2.0
"""Admin-only local CLI for the private semantic release store."""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from datetime import datetime
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if not __package__:
    _BACKEND = str(_REPO / "backend")
    if _BACKEND not in sys.path:
        sys.path.insert(0, _BACKEND)

from app.services.semantic.releases import ReleaseStore  # noqa: E402


def _ids(m) -> dict:
    return {
        "release_id": m.release_id,
        "version": m.version,
        "built_at": m.built_at.isoformat(),
        "expires_at": m.expires_at.isoformat() if m.expires_at else None,
        "entry_count": m.entry_count,
    }


def _root(raw: str) -> Path:
    p = Path(raw)
    if not p.is_absolute():
        raise ValueError
    st = os.lstat(p)
    if (
        not stat.S_ISDIR(st.st_mode)
        or stat.S_IMODE(st.st_mode) != 0o700
        or st.st_uid != os.getuid()
    ):
        raise PermissionError
    r = p.resolve(strict=True)
    if r == _REPO or _REPO in r.parents or r in _REPO.parents:
        raise PermissionError
    return p


def _args(argv):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", required=True)
    common.add_argument("--org", required=True)
    common.add_argument("--provider", required=True)
    ap = argparse.ArgumentParser(description="Semantic release admin")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pub = sub.add_parser("publish", parents=[common])
    pub.add_argument("--source", required=True)
    pub.add_argument("--sha256", required=True, help="expected raw sha256")
    pub.add_argument("--rights", required=True)
    pub.add_argument("--expires-at", required=True, type=datetime.fromisoformat)
    pub.add_argument("--version", required=True)
    pub.add_argument("--licence", required=True)
    for c in ("status", "list", "rollback"):
        sub.add_parser(c, parents=[common])
    sub.add_parser("activate", parents=[common]).add_argument(
        "--release-id", required=True
    )
    return ap.parse_args(argv)


def main(argv=None) -> int:
    a = _args(argv)
    try:
        s = ReleaseStore(_root(a.root))
        o, p = a.org, a.provider
        if a.cmd == "publish":
            out = _ids(
                s.publish(
                    o,
                    p,
                    Path(a.source),
                    version=a.version,
                    licence_id=a.licence,
                    rights=a.rights,
                    expires_at=a.expires_at,
                    expected_sha256=a.sha256,
                )
            )
        elif a.cmd == "status":
            h = s.health(o, p)
            out = {"health": h}
            if h == "ready":
                out["active"] = _ids(s.active(o, p)[0])
        elif a.cmd == "list":
            out = {"releases": [_ids(m) for m in s.list(o, p)]}
        elif a.cmd == "activate":
            out = _ids(s.activate(o, p, a.release_id))
        else:
            out = _ids(s.rollback(o, p))
    except Exception as e:  # never leak paths, licence or data
        print(json.dumps({"ok": False, "error": type(e).__name__}))
        return 1
    print(json.dumps({"ok": True, "cmd": a.cmd, **out}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
