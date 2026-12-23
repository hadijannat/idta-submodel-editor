# SPDX-License-Identifier: MPL-2.0
"""IEC CDD TSTM class/property projection (layout-notes based)."""

from __future__ import annotations

import re
from collections import Counter

from app.services.semantic.cdd_archive import read_tables

CODE = re.compile(r"0112/2///\d+(?:_\d+)*#[A-Z]{3}\d{3}", re.A)
IRDI = re.compile(CODE.pattern + r"#\d{3}", re.A)
VER = re.compile(r"\d{1,3}", re.A)
LANG = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{1,8})*", re.A)
MAX_ROWS, MAX_REFS, MAX_DEPTH = 200_000, 512, 64
KEY = {"class": "MDC_P001_5", "property": "MDC_P001_6"}
USED = {
    "class": {"MDC_P010", "MDC_P014", "MDC_P090"},
    "property": {"MDC_P022", "MDC_P023", "MDC_P041"},
}
ODD = ("CLASS_REF", "LEVEL", "ENUM")


def _rows(rows, kind, loss):
    head, out = None, []
    if len(rows) > MAX_ROWS:
        raise ValueError(f"{kind}: too many rows")
    for r in rows:
        c0 = r[0] if r else ""
        if c0 == "#PROPERTY_ID":
            h = [str(x) for x in r[1:]]
            if any(x != x.strip() for x in h):
                raise ValueError(f"{kind}: whitespace in header")
            named = [x for x in h if x]
            if len({x.casefold() for x in named}) != len(named):
                raise ValueError(f"{kind}: duplicate header")
            if (
                KEY[kind] not in named
                or "MDC_P002_1" not in named
                or not any(x.startswith("MDC_P004_1.") for x in named)
            ):
                raise ValueError(f"{kind}: missing required column")
            if head is not None:
                raise ValueError(f"{kind}: header reset")
            head = h
        elif c0 == "":
            if head is None:
                if not any(str(x) for x in r):
                    continue  # blank leading row
                raise ValueError(f"{kind}: data row before header")
            unlabeled = any(str(x) for x in r[len(head) + 1 :]) or any(
                str(v) and not k for k, v in zip(head, r[1:])
            )
            if unlabeled:
                raise ValueError(f"{kind}: unlabeled data cell")
            d = {k: str(v) for k, v in zip(head, r[1:]) if k and str(v) != ""}
            if d:
                out.append(d)
        elif c0.startswith("#"):
            loss["comment_rows"] += 1
        elif (
            head is None
            and c0.isprintable()
            and c0.strip()
            and not any(str(x) for x in r[1:])
        ):
            loss["comment_rows"] += 1
        else:
            raise ValueError(f"{kind}: unexpected first-column value")
    return out


def _ml(d, code):
    p = code + "."
    return {
        k[len(p) :]: v
        for k, v in d.items()
        if k.startswith(p) and LANG.fullmatch(k[len(p) :])
    }


def _refs(text):
    t = text
    if len(t) >= 2 and (t[0], t[-1]) in (("(", ")"), ("{", "}")):
        t = t[1:-1]
    if not t:
        return []
    parts = t.split(",")
    if len(parts) > MAX_REFS:
        raise ValueError("too many references")
    parts = [x.strip() for x in parts]
    if not all(parts) or len(set(parts)) != len(parts):
        raise ValueError("malformed or duplicate reference list")
    return parts


def _resolve(ref, index, ids, what):
    if IRDI.fullmatch(ref):
        if ref not in ids:
            raise ValueError(f"unresolved {what} reference")
        return ref
    if CODE.fullmatch(ref):
        c = index.get(ref, [])
        if len(c) != 1:
            raise ValueError(f"unresolved or ambiguous {what} reference")
        return c[0]
    raise ValueError(f"invalid {what} reference")


def _load(rows, kind, loss):
    out, index = {}, {}
    key = KEY[kind]
    for d in _rows(rows, kind, loss):
        # no strip: whitespace-altered IDs must fail the fullmatch below
        code, ver = d.get(key, ""), d.get("MDC_P002_1", "")
        if not CODE.fullmatch(code) or not VER.fullmatch(ver):
            raise ValueError(f"{kind}: invalid code or version")
        cid = f"{code}#{ver.zfill(3)}"
        if cid in out:
            raise ValueError(f"{kind}: duplicate code+version")
        name = _ml(d, "MDC_P004_1")
        if not name:
            raise ValueError(f"{kind}: missing preferred name")
        used = {key, "MDC_P002_1"} | USED[kind]
        used |= {
            k
            for k in d
            if k.split(".")[0] in ("MDC_P004_1", "MDC_P005")
            and LANG.fullmatch(k.partition(".")[2])
        }
        loss["ignored_fields"] += sum(1 for k in d if k not in used)
        out[cid] = (d, name)
        index.setdefault(code, []).append(cid)
    return out, index


def project(raw: bytes, release: str) -> tuple[list[dict], dict[str, int]]:
    tables = read_tables(raw, release)
    if not isinstance(tables, dict) or set(tables) != {"class", "property"}:
        raise ValueError("missing class or property table")
    loss: Counter = Counter()
    props, pidx = _load(tables["property"], "property", loss)
    classes, cidx = _load(tables["class"], "class", loss)
    if not classes or not props:
        raise ValueError("empty class or property table")
    if set(props) & set(classes) or set(pidx) & set(cidx):
        raise ValueError("conflicting class/property identifiers")
    parent, own = {}, {}
    for cid, (d, _) in classes.items():
        sup = d.get("MDC_P010", "")
        parent[cid] = _resolve(sup, cidx, classes, "superclass") if sup else None
        refs = _refs(d.get("MDC_P014", "")) + _refs(d.get("MDC_P090", ""))
        ids = dict.fromkeys(_resolve(r, pidx, props, "property") for r in refs)
        if len(ids) != len(refs) or len(ids) > MAX_REFS:
            raise ValueError("class: duplicate or excessive property references")
        own[cid] = list(ids)

    def chain(cid):
        seen, c = [], cid
        while c is not None:
            if c in seen:
                raise ValueError("cyclic superclass chain")
            if len(seen) >= MAX_DEPTH:
                raise ValueError("superclass chain too deep")
            seen.append(c)
            c = parent[c]
        return seen

    out, total = [], 0
    for cid in sorted(classes):
        d, name = classes[cid]
        ids: dict = {}
        anc = chain(cid)
        for c in anc:
            ids.update(dict.fromkeys(own[c]))
            if len(ids) > MAX_REFS:
                raise ValueError("class: too many effective properties")
        if any(own[c] for c in anc[1:]):
            loss["inheritance_flattened"] += 1
        total += len(ids)
        if total > MAX_ROWS:
            raise ValueError("too many class/property links")
        item = {
            "canonicalId": cid,
            "kind": "class",
            "preferredName": name,
            "definition": _ml(d, "MDC_P005") or None,
            "propertyIds": list(ids),
        }
        if parent[cid]:
            loss["superclass_links"] += 1
        out.append(item)
    for pid in sorted(props):
        d, name = props[pid]
        item = {
            "canonicalId": pid,
            "kind": "property",
            "preferredName": name,
            "definition": _ml(d, "MDC_P005") or None,
        }
        hint = d.get("MDC_P022", "")
        if hint:
            item["datatypeHint"] = hint
            if any(o in hint.upper() for o in ODD):
                loss["complex_type_hints"] += 1
        unit = d.get("MDC_P023", "")
        if unit:
            item["unitHint"] = unit
        uid = d.get("MDC_P041", "")
        if uid:
            if IRDI.fullmatch(uid):
                item["unitId"] = uid
            else:
                loss["omitted_unit_codes"] += 1
        out.append(item)
    return out, dict(loss)
