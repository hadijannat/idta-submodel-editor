# SPDX-License-Identifier: MPL-2.0
"""Resolve overlapping IDTA guides from the original AASX, before hydration."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

# Only read the pinned data file. Importing the Studio runtime here would
# couple the classic editor to the independent inspection service.
CATALOGUE = Path(__file__).parent / "studio" / "resources" / "idta-catalogue.json"
SHARED_GUIDES = frozenset({"02004", "02035-2", "02023", "02035-3"})


@lru_cache(maxsize=1)
def _index() -> dict[str, tuple[str, tuple[str, ...], int]]:
    """Only unambiguous primary files can select a guide-specific rule set."""
    sources: dict[str, list[tuple[str, str, int]]] = defaultdict(list)
    for entry in json.loads(CATALOGUE.read_text(encoding="utf-8"))["entries"]:
        for release in entry["releases"]:
            primary = release["primary"]
            if not primary.lower().endswith(".aasx"):
                continue
            for file in release["files"]:
                if file["name"] == primary:
                    sources[file["sha256"]].append(
                        (entry["number"], release["version"], file["bytes"])
                    )

    index = {}
    for digest, matches in sources.items():
        number, _, size = matches[0]
        if number not in SHARED_GUIDES:
            continue
        if any(n != number or length != size for n, _, length in matches):
            continue
        # The 02023 1.0 and 1.0.1 archives are byte-identical. Do not invent a
        # unique version when both releases use the very same validation rules.
        index[digest] = number, tuple(version for _, version, _ in matches), size
    return index


def identify_template(aasx: bytes) -> dict[str, Any] | None:
    """Never infer a battery exemption from names, client fields or semantic IDs."""
    digest = hashlib.sha256(aasx).hexdigest()
    match = _index().get(digest)
    if not match or match[2] != len(aasx):
        return None
    number, versions, _ = match
    return {"number": number, "versions": list(versions), "sha256": digest}
