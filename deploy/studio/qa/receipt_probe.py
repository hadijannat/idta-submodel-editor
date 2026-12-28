# SPDX-License-Identifier: MPL-2.0
"""Run the pinned file inspection in a separate, verified buyer environment."""

from __future__ import annotations

import hashlib
import json
import sys
from importlib import metadata
from pathlib import Path
from zipfile import ZipFile


def require(value):
    if not value:
        raise ValueError("The buyer installation, order or delivery did not match.")


def installed(wheel: Path):
    # The caller has already compared this wheel with the independent policy.
    # Check the package behind the interpreter, including its guide resources.
    dist = metadata.distribution("idta-smt")
    root = Path(dist.locate_file("idta_smt"))
    require(sys.prefix != sys.base_prefix and sys.flags.isolated)
    require(root.resolve().is_relative_to(Path(sys.prefix).resolve()))
    require(not root.is_symlink())
    with ZipFile(wheel) as archive:
        files = {
            entry.removeprefix("idta_smt/")
            for entry in archive.namelist()
            if entry.startswith("idta_smt/") and not entry.endswith("/")
        }
        local = set()
        for path in root.rglob("*"):
            require(not path.is_symlink())
            if path.is_file():
                # The isolated probe uses its own empty bytecode cache. An
                # adjacent sourceless module is never part of the buyer wheel.
                if path.suffix == ".pyc" and path.parent.name == "__pycache__":
                    continue
                local.add(path.relative_to(root).as_posix())
        require(local == files)
        for file in sorted(files):
            require((root / file).read_bytes() == archive.read("idta_smt/" + file))
        (info,) = (
            name
            for name in archive.namelist()
            if name.startswith("idta_smt-") and name.endswith(".dist-info/METADATA")
        )
        require(archive.read(info) == Path(dist.locate_file(info)).read_bytes())
    return dist.version, root.resolve()


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def inspect(folder: Path) -> dict:
    version, root = installed(folder / "verifier.whl")
    from idta_smt import verifier

    require(Path(verifier.__file__).resolve().parent == root)
    order = (folder / "order.json").read_bytes()
    archive = (folder / "delivery.zip").read_bytes()
    report = verifier.inspect_receipt(archive, "zip", order)
    reader = report["reader"]
    require(report["passed"] is True and report["requestMatch"] == "matched")
    require(report["buyer"]["schemaVersion"] == 2 and report["target"] == "3.1")
    require(report["format"] in ("aasx-json", "aasx-xml"))
    require(not report["issues"] and report["omittedIssues"] == 0)
    require(reader["status"] == "passed")
    for result in ("modelMatches", "identifiersMatch", "attachmentsMatch"):
        require(reader[result] is True)
    (guide,) = report["buyer"]["guides"]
    require(
        (guide["guide"], guide["version"])
        in {("02006", "4.0"), ("02003", "2.0.4"), ("02004@2.0.4", "2.0.4")}
    )
    terms = folder / "agreement.json"
    # This profile always checks the separately agreed technical quantities.
    require(terms.exists() or guide["guide"] != "02003")
    agreement = None
    if terms.exists():
        verified = verifier.check_quantities(order, archive, terms.read_bytes())
        require(verified["passed"] is True and not verified["failures"])
        require(verified["productSha256"] == report["sha256"])
        require(verified["requestSha256"] == report["original"]["sha256"])
        require(verified["inputSha256"] == report["input"]["sha256"])
        agreement = verified["agreementSha256"]
    report.pop("checkedAt")
    return {
        "verifierVersion": version,
        "originalSha256": report["original"]["sha256"],
        "deliverySha256": report["input"]["sha256"],
        "productSha256": report["sha256"],
        "agreementSha256": agreement,
        "inspectionSha256": fingerprint(report),
        "attachmentManifestSha256": fingerprint(report["parts"]),
        "attachments": reader["attachments"],
        "records": reader["identifiables"],
        "guide": guide["guide"],
        "version": guide["version"],
        "releaseHash": guide["releaseHash"],
        "encoding": report["format"],
    }


if __name__ == "__main__":
    try:
        print(json.dumps(inspect(Path.cwd()), allow_nan=False))
    except (ImportError, OSError, ValueError, RuntimeError, KeyError, TypeError):
        # Never pass file contents or untrusted parser diagnostics to the caller.
        sys.exit(2)
