# SPDX-License-Identifier: MPL-2.0
"""SEM4 release preparation: verified source snapshot -> private SQLite index."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
import stat
from pathlib import Path

from app.services.semantic.index_builder import build_index
from app.services.semantic.dictionary_file import load_entries, strict_json

MAX_BYTES = 256 << 20
PREFIXES = {
    "eclass": ("0173-", "urn:demo:eclass:"),
    "iec_cdd": ("0112/", "urn:demo:iec_cdd:"),
}
CORE = {
    "canonicalId",
    "canonicalIri",
    "kind",
    "preferredName",
    "definition",
    "datatypeHint",
    "unitHint",
    "synonyms",
}
EXTRA = {"deprecated", "allowedValues", "propertyIds", "unitId", "replacementId"}


IRDI = {
    "eclass": r"0173-1#\d{2}-[A-Z]{3}\d{3}#\d{3}|urn:demo:eclass:[A-Za-z0-9._\-]+",
    "iec_cdd": r"0112/{1,2}2///\d+(?:_\d+)*#[A-Z]{3}\d{3}#\d{3}|urn:demo:iec_cdd:[A-Za-z0-9._\-]+",
}


def _id(value, prefixes, what: str) -> str:
    pat = IRDI["eclass" if prefixes == PREFIXES["eclass"] else "iec_cdd"]
    if not (isinstance(value, str) and re.fullmatch(pat, value, re.ASCII)):
        raise ValueError(f"{what}: foreign or invalid IRDI {value!r}")
    return value


def _details(e: dict, prefixes, csv: bool) -> dict:
    cid = _id(e["canonicalId"], prefixes, "canonicalId")
    out = {}
    for key, val in e.items():
        if key in CORE:
            continue
        if key not in EXTRA:
            raise ValueError(f"{cid}: unknown key {key!r}")
        if csv and isinstance(val, str):
            if val == "":
                continue
            val = (
                {"true": True, "false": False}.get(val)
                if key == "deprecated"
                else (
                    strict_json(val) if key in ("allowedValues", "propertyIds") else val
                )
            )
        if key == "deprecated" and not isinstance(val, bool):
            raise ValueError(f"{cid}: deprecated must be bool")
        if key in ("unitId", "replacementId"):
            _id(val, prefixes, f"{cid}.{key}")
        if key == "propertyIds":
            if not isinstance(val, list):
                raise ValueError(f"{cid}: propertyIds must be a list")
            for p in val:
                _id(p, prefixes, f"{cid}.propertyIds")
        if key == "allowedValues":
            if not isinstance(val, list):
                raise ValueError(f"{cid}: allowedValues must be a list")
            for av in val:
                if (
                    not isinstance(av, dict)
                    or not isinstance(av.get("value"), str)
                    or set(av) - {"value", "id", "label"}
                    or ("label" in av and not isinstance(av["label"], str))
                ):
                    raise ValueError(f"{cid}: invalid allowedValues item")
                if "id" in av:
                    _id(av["id"], prefixes, f"{cid}.allowedValues.id")
        out[key] = val
    return out


def _check_work(work: Path) -> None:
    st = os.lstat(work)
    if (
        not stat.S_ISDIR(st.st_mode)
        or stat.S_IMODE(st.st_mode) & 0o077
        or (hasattr(os, "getuid") and st.st_uid != os.getuid())
        or any(work.iterdir())
    ):
        raise ValueError("work must be a new, empty, private directory")


def validate_details(entries, details):
    kinds = {e["canonicalId"]: e["kind"] for e in entries}
    if len(kinds) != len(entries):
        raise ValueError("duplicate canonicalId")
    dep = {c for c, d in details if d.get("deprecated")}
    for cid, d in details:
        k = kinds.get(cid)
        if "propertyIds" in d:
            p = d["propertyIds"]
            if (
                k != "class"
                or len(set(p)) != len(p)
                or any(kinds.get(x) != "property" for x in p)
            ):
                raise ValueError(f"{cid}: invalid propertyIds")
        if "replacementId" in d:
            r = d["replacementId"]
            if not d.get("deprecated") or r == cid or kinds.get(r) != k or r in dep:
                raise ValueError(f"{cid}: invalid replacementId")
        if "allowedValues" in d:
            av = d["allowedValues"]
            vals = [a["value"] for a in av]
            ids = [a["id"] for a in av if "id" in a]
            if (
                k != "property"
                or len(set(vals)) != len(vals)
                or len(set(ids)) != len(ids)
            ):
                raise ValueError(f"{cid}: invalid allowedValues")


def build_snapshot(
    work: Path,
    source: Path,
    provider: str,
    expected_sha256: str,
    release: str | None = None,
) -> tuple[str, int]:
    if provider not in PREFIXES:
        raise ValueError(f"Unknown provider {provider!r}")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256 or ""):
        raise ValueError("expected_sha256 must be 64 lowercase hex chars")
    work, source = Path(work), Path(source)
    suffix = source.suffix.lower()
    cdd = source.name.endswith(".cdd.zip")
    if suffix not in (".json", ".csv") and not cdd:
        raise ValueError("Source must be .json, .csv or .cdd.zip")
    if os.path.realpath(source) != str(source.absolute()):
        raise ValueError("Symlinks are not allowed in source path")
    adapter = source.name.endswith(".eclass.json")
    if adapter and (
        provider != "eclass" or not isinstance(release, str) or not release
    ):
        raise ValueError("eclass_get needs provider eclass and explicit release")
    if cdd and (provider != "iec_cdd" or not isinstance(release, str) or not release):
        raise ValueError("cdd_tstm needs provider iec_cdd and explicit release")
    _check_work(work)

    fd = os.open(
        source,
        os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
    )
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
            raise ValueError("Source must be a regular file <= 256 MiB")
        with os.fdopen(fd, "rb", closefd=False) as fh:
            data = fh.read(MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_BYTES:
        raise ValueError("Source exceeds 256 MiB")
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), expected_sha256):
        raise ValueError("Source sha256 mismatch")

    snap, out = work / f"snapshot{suffix}", work / "semantic.sqlite"
    loss = None
    if cdd:
        from app.services.semantic import cdd_tstm

        entries, loss = cdd_tstm.project(data, release)
        del data
    elif adapter:
        from app.services.semantic import eclass_get

        env = strict_json(data.decode("utf-8"))
        del data
        if not isinstance(env, dict):
            raise ValueError("eclass_get envelope must be an object")
        entries, loss = eclass_get.project(env, release)
    if adapter or cdd:
        if (
            not isinstance(entries, list)
            or not all(isinstance(e, dict) for e in entries)
            or not isinstance(loss, dict)
            or not all(
                isinstance(k, str) and type(v) is int and v >= 0
                for k, v in loss.items()
            )
        ):
            raise ValueError("invalid adapter projection")
    else:
        try:
            sfd = os.open(
                snap, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
            )
            with os.fdopen(sfd, "wb") as fh:
                fh.write(data)
            del data
            entries = load_entries(snap, strict_wrapper=True)
        finally:
            snap.unlink(missing_ok=True)  # no raw export retained

    prefixes = PREFIXES[provider]
    details = [
        (e["canonicalId"], _details(e, prefixes, suffix == ".csv")) for e in entries
    ]
    validate_details(entries, details)
    build_index(out, [{k: v for k, v in e.items() if k in CORE} for e in entries])

    conn = sqlite3.connect(out)
    try:
        with conn:
            conn.execute(
                "CREATE TABLE semantic_details (canonical_id TEXT PRIMARY KEY "
                "REFERENCES semantic_entries(canonical_id), details_json TEXT NOT NULL)"
            )
            conn.executemany(
                "INSERT INTO semantic_details VALUES (?, ?)",
                [
                    (c, json.dumps(d, ensure_ascii=False, sort_keys=True))
                    for c, d in details
                    if d
                ],
            )
            conn.execute(
                "CREATE TABLE semantic_meta (key TEXT PRIMARY KEY, value TEXT)"
            )
            conn.executemany(
                "INSERT INTO semantic_meta VALUES (?, ?)",
                [("provider", provider), ("source_sha256", expected_sha256)]
                + (
                    [
                        ("adapter", "cdd_tstm" if cdd else "eclass_get"),
                        ("loss_json", json.dumps(loss, sort_keys=True)),
                    ]
                    if adapter or cdd
                    else []
                ),
            )
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity check failed")
        count = conn.execute("SELECT COUNT(*) FROM semantic_entries").fetchone()[0]
        orphans = conn.execute(
            "SELECT COUNT(*) FROM semantic_details d LEFT JOIN "
            "semantic_entries e USING (canonical_id) "
            "WHERE e.id IS NULL"
        ).fetchone()[0]
    finally:
        conn.close()
    if count != len(entries) or orphans:
        raise ValueError("Index count/consistency mismatch")
    os.chmod(out, 0o600)
    from app.services.semantic.release_meta import sha256_private_file

    return sha256_private_file(out), count
