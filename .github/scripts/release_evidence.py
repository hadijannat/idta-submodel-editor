# SPDX-License-Identifier: MPL-2.0
"""Read the evidence attached to a digest-pinned, single-platform BuildKit index."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Callable

REPOSITORY = "hadijannat/idta-submodel-editor"
IMAGE_PREFIX = f"ghcr.io/{REPOSITORY}"
COMPONENTS = ("backend", "frontend")
SPDX = "https://spdx.dev/Document"
SLSA = "https://slsa.dev/provenance/v1"


def digest(value: str) -> str:
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", value):
        raise ValueError(f"invalid image digest {value!r}")
    return value


def fetch(repo: str, sha: str, kind: str) -> dict:
    raw = subprocess.check_output(["crane", kind, f"{repo}@{digest(sha)}"], timeout=180)
    if "sha256:" + hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError(f"{repo}: wrong {kind} digest for {sha}")
    return json.loads(raw)


def check_provenance(data: dict, component: str, commit: str, platform: str = "linux/amd64") -> None:
    definition = data["buildDefinition"]
    metadata = data["runDetails"]["metadata"]["buildkit_metadata"]
    if (
        definition["buildType"]
        != "https://github.com/moby/buildkit/blob/master/docs/attestations/slsa-definitions.md"
        or not definition["resolvedDependencies"]
        or definition["internalParameters"]["targetPlatform"] != platform
        or metadata["vcs"]["revision"] != commit
        or metadata["vcs"]["localdir:context"] != ("." if component == "studio" else component)
        or (component == "studio" and metadata["vcs"].get("localdir:dockerfile") != "deploy/studio")
    ):
        raise ValueError(f"{component}: unexpected BuildKit provenance or source revision")


def evidence(component: str, sha: str, version: str, commit: str) -> dict[str, bytes]:
    """Derive both downloads from the signed index, checking every link to its subject."""
    repo = f"{IMAGE_PREFIX}-{component}"
    return index_evidence(component, sha, version, commit, "linux/amd64", lambda key, kind: fetch(repo, key, kind))


def index_evidence(
    component: str, sha: str, version: str, commit: str, platform: str,
    read: Callable[[str, str], dict],
) -> dict[str, bytes]:
    """Registry and offline OCI reads must both verify the raw bytes of each digest."""
    if platform not in ("linux/amd64", "linux/arm64"):
        raise ValueError(f"{component}: unexpected platform")
    target = tuple(platform.split("/"))
    manifests = read(digest(sha), "manifest")["manifests"]
    by_platform = {(m["platform"]["os"], m["platform"]["architecture"]): m for m in manifests}
    if len(manifests) != 2 or set(by_platform) != {target, ("unknown", "unknown")}:
        raise ValueError(f"{component}: expected one {platform} image and its attestations")
    image = digest(by_platform[target]["digest"])
    attestation = by_platform["unknown", "unknown"]
    annotations = attestation["annotations"]
    if (
        annotations["vnd.docker.reference.type"] != "attestation-manifest"
        or annotations["vnd.docker.reference.digest"] != image
    ):
        raise ValueError(f"{component}: attestations attached to another image")

    config = read(image, "manifest")["config"]["digest"]
    labels = read(digest(config), "blob")["config"]["Labels"]
    expected = {
        "revision": commit,
        "version": version,
        "source": f"https://github.com/{REPOSITORY}",
        "title": f"IDTA Submodel Editor {component}",
    }
    for key, value in expected.items():
        if labels.get(f"org.opencontainers.image.{key}") != value:
            raise ValueError(f"{component}: wrong image {key}")

    predicates = {}
    binding = read(digest(attestation["digest"]), "manifest")
    if "subject" in binding and binding["subject"]["digest"] != image:
        raise ValueError(f"{component}: OCI subject differs from the image")
    for layer in binding["layers"]:
        kind = layer["annotations"]["in-toto.io/predicate-type"]
        if kind not in {SPDX, SLSA} or kind in predicates:
            raise ValueError(f"{component}: unexpected or duplicate predicate {kind}")
        statement = read(digest(layer["digest"]), "blob")
        if (
            layer["mediaType"] != "application/vnd.in-toto+json"
            or statement["_type"] != "https://in-toto.io/Statement/v1"
            or statement["predicateType"] != kind
            or not statement["subject"]
            or any(s["digest"]["sha256"] != image[7:] for s in statement["subject"])
        ):
            raise ValueError(f"{component}: invalid statement or subject for {kind}")
        predicates[kind] = statement["predicate"]

    if set(predicates) != {SPDX, SLSA}:
        raise ValueError(f"{component}: missing SPDX inventory or SLSA provenance")
    spdx = predicates[SPDX]
    if (
        not spdx["spdxVersion"].startswith("SPDX-2.")
        or not isinstance(spdx["packages"], list)
        or not spdx["packages"]
        or not all(p.get("name") for p in spdx["packages"])
    ):
        raise ValueError(f"{component}: invalid SPDX package inventory")
    check_provenance(predicates[SLSA], component, commit, platform)
    return {
        f"idta-submodel-editor-{component}-{version}.{ext}.json": (
            json.dumps(data, sort_keys=True) + "\n"
        ).encode()
        for ext, data in (("spdx", spdx), ("provenance", predicates[SLSA]))
    }
