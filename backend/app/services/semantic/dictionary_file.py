# SPDX-License-Identifier: MPL-2.0
"""Shared semantic dictionary file parser (JSON array, {"entries": [...]}, CSV)."""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path


def _reject_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _reject_constant(name):
    raise ValueError(f"non-finite JSON constant: {name}")


def _finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"JSON number overflows float: {text}")
    return value


def strict_json(raw):
    if isinstance(raw, bytes):
        # json.loads would let half a surrogate pair pass.
        raw = raw.decode("utf-8-sig")
    value = json.loads(
        raw,
        object_pairs_hook=_reject_duplicates,  # applies to nested objects too
        parse_constant=_reject_constant,  # NaN, Infinity, -Infinity
        parse_float=_finite_float,  # e.g. 1e999 -> inf
    )
    if re.search(r"\\u[dD][89a-fA-F]", raw):
        # Half of a surrogate pair is no character and cannot be written again.
        # The error of the encoder is a ValueError as well.
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    return value


VALID_KINDS = {"property", "class", "unit", "value"}
_FIELDS = {
    "canonicalId": "canonical_id",
    "canonicalIri": "canonical_iri",
    "kind": "kind",
    "preferredName": "preferred_name",
    "definition": "definition",
    "datatypeHint": "datatype_hint",
    "unitHint": "unit_hint",
    "synonyms": "synonyms",
}


def _get(entry: dict, camel: str, idx: int):
    snake = _FIELDS[camel]
    a, b = entry.get(camel), entry.get(snake)
    if camel != snake and camel in entry and snake in entry and a != b:
        raise ValueError(f"Entry {idx}: conflicting {camel}/{snake}")
    value = a if camel in entry else b
    return None if value is None or value == "" else value


def _text(value, name: str, idx: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Entry {idx}: {name} must be a string")
    return value


def _map(value, name: str, idx: int) -> dict | None:
    if value is None:
        return None
    if isinstance(value, str):
        if not value.lstrip().startswith("{"):
            return {"en": value}
        try:
            value = strict_json(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Entry {idx}: invalid {name} JSON: {exc}") from exc
    if (
        not isinstance(value, dict)
        or not value
        or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())
    ):
        raise ValueError(f"Entry {idx}: {name} must be a non-empty string map")
    return value


def _synonyms(value, idx: int) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        if value.lstrip().startswith("["):
            try:
                value = strict_json(value)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Entry {idx}: invalid synonyms JSON: {exc}") from exc
        else:
            value = [v.strip() for v in value.split(",") if v.strip()]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"Entry {idx}: synonyms must be a list of strings")
    return value


def _ident(value, name: str, idx: int) -> str | None:
    value = _text(value, name, idx)
    if value is not None and (not value.strip() or value != value.strip()):
        raise ValueError(f"Entry {idx}: {name} has surrounding whitespace")
    return value


def _normalize(raw, idx: int) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(f"Entry {idx} must be an object")
    if None in raw:
        raise ValueError(f"Entry {idx}: row has extra unnamed columns")
    canonical_id = _ident(_get(raw, "canonicalId", idx), "canonicalId", idx)
    if canonical_id is None:
        raise ValueError(f"Entry {idx} is missing canonicalId")
    kind = _get(raw, "kind", idx) or "property"
    if not isinstance(kind, str) or kind not in VALID_KINDS:
        raise ValueError(f"Entry {idx}: invalid kind {kind!r}")
    # Keep unknown keys intact for later richer features; replace only known aliases.
    entry = {k: v for k, v in raw.items() if k not in _FIELDS.values()}
    entry.update(
        canonicalId=canonical_id,
        canonicalIri=_ident(_get(raw, "canonicalIri", idx), "canonicalIri", idx),
        kind=kind,
        preferredName=_map(_get(raw, "preferredName", idx), "preferredName", idx),
        definition=_map(_get(raw, "definition", idx), "definition", idx),
        datatypeHint=_text(_get(raw, "datatypeHint", idx), "datatypeHint", idx),
        unitHint=_text(_get(raw, "unitHint", idx), "unitHint", idx),
        synonyms=_synonyms(_get(raw, "synonyms", idx), idx),
    )
    return entry


def _read_raw(path: Path, *, strict_wrapper: bool = False) -> list:
    suffix = path.suffix.lower()
    if suffix == ".json":
        data = strict_json(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict) and set(data) >= {"entries"}:
            if strict_wrapper and set(data) != {"entries"}:
                raise ValueError("Unexpected fields in dictionary wrapper")
            data = data["entries"]
        if not isinstance(data, list):
            raise ValueError("Unsupported JSON format")
        return data
    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames
            if not fields:
                raise ValueError("CSV has no header row")
            if any(f is None or not f.strip() for f in fields):
                raise ValueError("CSV header has empty column name")
            if len(set(fields)) != len(fields):
                raise ValueError("CSV header has duplicate column names")
            rows = []
            for row in reader:
                if None in row:
                    raise ValueError(f"line {reader.line_num}: too many fields")
                if any(row[f] is None for f in fields):
                    raise ValueError(f"line {reader.line_num}: too few fields")
                rows.append(row)
            return rows
    raise ValueError("Unsupported input format")


def validate_entries(entries: list[dict]) -> list[dict]:
    """Normalize and validate entries with stable camelCase fields."""
    if not isinstance(entries, list):
        raise ValueError("Entries must be a list")
    if not entries:
        raise ValueError("No entries found")
    result: list[dict] = []
    seen: dict[str, int] = {}
    for idx, item in enumerate(entries):
        entry = _normalize(item, idx)
        for key in {entry["canonicalId"], entry["canonicalIri"]} - {None}:
            if key in seen:
                raise ValueError(
                    f"Duplicate identifier {key!r} (entries {seen[key]}, {idx})"
                )
            seen[key] = idx
        result.append(entry)
    return result


def load_entries(path: Path, *, strict_wrapper: bool = False) -> list[dict]:
    """Parse and validate dictionary entries with stable camelCase fields."""
    return validate_entries(_read_raw(path, strict_wrapper=strict_wrapper))
