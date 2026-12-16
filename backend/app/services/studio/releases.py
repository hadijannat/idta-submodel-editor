"""Immutable client contracts shared by the API and the offline guide compiler."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Literal, get_args

from .safety import StudioError, digest, read_json

Version = Literal["v1", "v2", "v3", "v4", "v5", "v6"]
CURRENT: Version = "v6"
MANIFEST = Path(__file__).with_name("resources") / "guide-releases.json"


class ReleaseMismatch(StudioError):
    """The service was packaged with incompatible guide resources."""


class PlanUnavailable(ReleaseMismatch):
    """The registry is intact, but a specific on-demand plan cannot be used."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@lru_cache(maxsize=1)
def _contracts() -> dict[Version, Mapping[str, str]]:
    # Each entry records additions only. A released plan URL has no client
    # version in it, so a later release must never redefine an existing key.
    try:
        additions = read_json(MANIFEST.read_bytes())
    except (OSError, StudioError) as exc:
        raise ReleaseMismatch("The installed guide releases cannot be read.") from exc
    versions = sorted(get_args(Version), key=lambda v: int(v[1:]))
    if set(additions) != set(versions) or versions[-1] != CURRENT:
        raise ReleaseMismatch("The installed guide releases are inconsistent.")
    result = {}
    known: dict[str, str] = {}
    for version in versions:
        batch = additions[version]
        if (
            not isinstance(batch, dict)
            or not batch
            or any(
                not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha)
                for sha in batch.values()
            )
        ):
            raise ReleaseMismatch("Invalid guide release pins.")
        if known.keys() & batch.keys():
            raise ReleaseMismatch("A later guide release repeats an existing key.")
        known = {**known, **batch}
        result[version] = MappingProxyType(known)
    return result


def pins(version: Version) -> Mapping[str, str]:
    return _contracts()[version]


def release_pin(entry: dict) -> str:
    """Bind source and plan digests to the identity used to check a product."""
    # The catalogue commit, PDF and display copy may evolve independently.
    fields = (
        "key",
        "number",
        "version",
        "source",
        "sha256",
        "sourceId",
        "semanticId",
        "reference",
        "templateId",
        "planSha256",
        "omittedDefinitions",
        "embeddedModel",
    )
    contract = {key: entry[key] for key in fields if key in entry}
    return digest(json.dumps(contract, sort_keys=True, separators=(",", ":")).encode())


def check_plan(key: str, entry: dict, expected: Mapping[str, str]) -> None:
    if (
        not isinstance(entry, dict)
        or entry.get("key") != key
        or key not in expected
        or not isinstance(entry.get("title"), str)
        or release_pin(entry) != expected[key]
    ):
        raise ReleaseMismatch("The installed guide does not match the client release.")


def select(version: Version, quick: dict, plans: dict) -> dict[str, dict]:
    """Select only pinned sources, preserving each released client's display order."""
    expected = pins(version)
    result = {}
    for key, sha in expected.items():
        if "@" not in key:
            entry = quick.get(key)
            if not entry or entry.get("number") != key or release_pin(entry) != sha:
                raise ReleaseMismatch(
                    "A quick start does not match the client release."
                )
            result[key] = entry
    # v5 displayed the existing v4 set first, then its 23 additions. The
    # other releases follow the IDTA index, including the two 02011 entries.
    keys = [key for key in plans if key in expected and "@" in key]
    if version == "v5":
        previous = pins("v4")
        keys.sort(key=lambda key: key not in previous)
    for key in keys:
        check_plan(key, plans[key], expected)
        result[key] = plans[key]
    if result.keys() != expected.keys():
        raise ReleaseMismatch("A guide required by the client release is missing.")
    return result
