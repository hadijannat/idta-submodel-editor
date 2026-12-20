#!/usr/bin/env python
# SPDX-License-Identifier: MPL-2.0
"""POSIX-only offline admin CLI for online lookup status and cache purge."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_BACKEND = str(_REPO / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.services.semantic import online_service, online_store  # noqa: E402
from app.services.semantic.online_config import _dir  # noqa: E402
from app.services.semantic.release_meta import safe_org, safe_provider  # noqa: E402
from scripts.semantic_release import _root  # noqa: E402

_CMDS = ("status", "purge-cache", "disable", "enable", "audit")
_KEYS = ("--root", "--org", "--provider")


def _parse(argv):
    if not isinstance(argv, list) or len(argv) != 7 or argv[0] not in _CMDS:
        raise ValueError
    opts = {}
    for k, v in zip(argv[1::2], argv[2::2]):
        if k not in _KEYS or k in opts or not isinstance(v, str):
            raise ValueError
        opts[k] = v
    if set(opts) != set(_KEYS):
        raise ValueError
    return argv[0], opts["--root"], opts["--org"], opts["--provider"]


def _target(raw_root, raw_org, raw_provider):
    if os.name != "posix":
        raise OSError
    root = _root(raw_root)
    if os.path.realpath(root) != str(root):
        raise PermissionError
    org, provider = safe_org(raw_org), safe_provider(raw_provider)
    if org != raw_org or provider != raw_provider:
        raise ValueError
    directory = root / org / provider
    for p in (root, root / org, directory):
        _dir(p)
    if os.path.realpath(directory) != str(directory):
        raise PermissionError
    return root, org, provider, directory


def main(argv=None) -> int:
    try:
        cmd, r, o, p = _parse(list(sys.argv[1:] if argv is None else argv))
        root, org, provider, directory = _target(r, o, p)
        if cmd == "status":
            s = online_service.status(root, org, provider)
            out = {
                k: s[k]
                for k in (
                    "provider",
                    "release",
                    "cachedCount",
                    "cacheSeconds",
                    "remainingDaily",
                    "remainingMinute",
                )
            }
        elif cmd == "disable":
            seq = online_store.switch(directory, False, int(time.time()))
            out = {"enabled": False, "sequence": int(seq)}
        elif cmd == "enable":
            now = int(time.time())
            online_service._cfg(root, org, provider, now)
            seq = online_store.switch(directory, True, now)
            out = {"enabled": True, "sequence": int(seq)}
        elif cmd == "audit":
            recs = online_store.audit(directory)
            if not isinstance(recs, list):
                raise ValueError
            out = {"records": recs[-100:]}
        else:
            online_store.purge(directory)  # cache only; budget persists
            out = {"purged": True}
    except Exception:
        sys.stderr.write("error: unavailable\n")
        return 2
    sys.stdout.write(json.dumps(out, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
