# SPDX-License-Identifier: MPL-2.0
"""Org-scoped, authorised, exact online dictionary lookup."""

import hashlib
import time
from pathlib import Path

from . import online_config, online_store
from . import online_transport as wire
from .online_store import OnlineError
from .dictionary_file import strict_json, _normalize
from .eclass_get import project, _LANG
from .prepare import CORE, EXTRA, PREFIXES, _details, _id, validate_details

_MAX = 262144
_IEC_FMT = "studio-iec-cdd-property/1"


def _demo(v) -> bool:
    if isinstance(v, str):
        return v.startswith("urn:demo:")
    if isinstance(v, dict):
        return any(_demo(k) or _demo(x) for k, x in v.items())
    if isinstance(v, list):
        return any(_demo(x) for x in v)
    return False


def _check(entry: dict, ident: str, provider: str) -> None:
    pn = entry.get("preferredName")
    if (
        not isinstance(entry, dict)
        or entry.get("canonicalId") != ident
        or entry.get("kind") != "property"
        or _demo(entry)
        or not isinstance(pn, dict)
        or not pn
        or not all(
            isinstance(k, str) and k and isinstance(v, str) and v.strip()
            for k, v in pn.items()
        )
        or any(
            not isinstance(m, dict)
            or not all(isinstance(k, str) and _LANG.fullmatch(k) for k in m)
            for m in (entry.get(f) for f in ("preferredName", "definition"))
            if m is not None
        )
    ):
        raise ValueError
    d = _details(entry, PREFIXES[provider], False)
    if "replacementId" in d or "propertyIds" in d:
        raise ValueError
    if "unitId" in d:
        u = d["unitId"]
        if u == ident or not isinstance(u, str) or _demo(u):
            raise ValueError
        _id(u, PREFIXES[provider], "unitId")
    validate_details([dict(entry)], [(ident, dict(d))])


def _validate(provider: str, raw, ident: str, release: str):
    if not isinstance(raw, (bytes, bytearray)) or not raw or len(raw) > _MAX:
        raise ValueError
    if not isinstance(release, str) or not release or "LATEST" in release.upper():
        raise ValueError
    doc = strict_json(bytes(raw).decode("utf-8", "strict"))
    if provider == "eclass":
        if (
            not isinstance(doc, dict)
            or "responses" in doc
            or not ident.startswith("0173-1#02-")
        ):
            raise ValueError
        env = {
            "format": "eclass-json-get/1",
            "release": release,
            "responses": [{"endpoint": "properties", "irdi": ident, "body": doc}],
        }
        entries, loss = project(env, release)
        if len(entries) != 1:
            raise ValueError
        entry = dict(entries[0])
    else:
        if (
            not isinstance(doc, dict)
            or set(doc) != {"format", "release", "property"}
            or doc["format"] != _IEC_FMT
            or doc["release"] != release
            or not isinstance(doc["property"], dict)
            or set(doc["property"]) - (CORE | EXTRA)
        ):
            raise ValueError
        p = doc["property"]
        if (
            not {"canonicalId", "kind", "preferredName"} <= set(p)
            or "canonicalIri" in p
            or p["kind"] != "property"
            or p["canonicalId"] != ident
        ):
            raise ValueError
        norm = _normalize(dict(p), 0)
        if not isinstance(norm, dict) or any(norm.get(k) is None for k in p):
            raise ValueError
        entry = {k: norm[k] for k in p}
        if set(entry) - (CORE | EXTRA):
            raise ValueError
        loss = {}
    _check(entry, ident, provider)
    return entry, {str(k): int(v) for k, v in loss.items()}


def _cfg(root: Path, org: str, provider: str, now: int):
    if not all(isinstance(x, str) and x for x in (org, provider)):
        raise ValueError
    if provider not in PREFIXES:
        raise ValueError
    cfg = online_config.load(root, org, provider, now)
    if cfg.org != org or cfg.provider != provider or cfg.rights_until <= now:
        raise ValueError
    return cfg


def _same(root, org, provider, cfg) -> None:
    now = int(time.time())
    if _cfg(root, org, provider, now) != cfg or cfg.rights_until <= now:
        raise ValueError


def resolve(root: Path, org: str, provider: str, identifier: str, release: str) -> dict:
    try:
        if not isinstance(identifier, str) or not isinstance(release, str):
            raise ValueError
        now = int(time.time())
        cfg = _cfg(root, org, provider, now)
        if cfg.release != release or not wire.valid_identifier(provider, identifier):
            raise ValueError
        _id(identifier, PREFIXES[provider], "identifier")
        if _demo(identifier):
            raise ValueError
        gen = online_store.generation(cfg.directory)
        raw = online_store.reserve(cfg, identifier, now, generation=gen)
        cached = raw is not None
        if not cached:
            if online_store.generation(cfg.directory) != gen:
                raise ValueError
            raw = wire.fetch(cfg, identifier)
        entry, loss = _validate(provider, raw, identifier, release)
        _same(root, org, provider, cfg)
        if not cached:
            online_store.finish(
                cfg, identifier, bytes(raw), int(time.time()), generation=gen
            )
            _same(root, org, provider, cfg)
        out = {
            "provider": provider,
            "release": release,
            "sourceFormat": "eclass-json-get/1" if provider == "eclass" else _IEC_FMT,
            "sourceSha256": hashlib.sha256(bytes(raw)).hexdigest(),
            "internalUseOnly": True,
            "embeddable": False,
            "cached": cached,
            "entry": entry,
            "projectionLoss": loss,
        }
        if online_store.generation(cfg.directory) != gen:
            raise ValueError
        return out
    except OnlineError as e:
        raise OnlineError("budget" if str(e) == "budget" else "unavailable") from None
    except Exception:
        raise OnlineError("unavailable") from None


def status(root: Path, org: str, provider: str) -> dict:
    try:
        now = int(time.time())
        cfg = _cfg(root, org, provider, now)
        st = online_store.status(cfg, now)
        return {
            "provider": provider,
            "release": cfg.release,
            "remainingDaily": int(st["remainingDaily"]),
            "remainingMinute": int(st["remainingMinute"]),
            "cachedCount": int(st["cachedCount"]),
            "cacheSeconds": int(cfg.cache_seconds),
            "rightsUntil": int(cfg.rights_until),
        }
    except Exception:
        raise OnlineError("unavailable") from None
