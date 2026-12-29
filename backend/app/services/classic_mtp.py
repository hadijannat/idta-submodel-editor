# SPDX-License-Identifier: MPL-2.0
"""Explicit review of the same missing MTP file in a package and its assembly.

A reviewed decision can refer to an HTTPS location or one approved MTP
package part. Do not fetch a link or change an unrelated reference.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from io import BytesIO
from zipfile import ZipFile

from basyx.aas import model
from basyx.aas.adapter import aasx

from app.services.classic_files import PackageFileError, package_references
from app.services.classic_mtp_package import MTP_MEDIA, MTP_PART
from app.services.classic_uploads import attachment_suffix, part_key
from app.services.template_constraints import extract_constraints

_SEMANTIC = "https://admin-shell.io/vdi/2658/1/0/MTPSUCLib/ModuleTypePackage"
_LINK = re.compile(
    r"https://(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
    r"[A-Za-z]{2,63}/(?:[A-Za-z0-9_~-][A-Za-z0-9._~-]*/)*"
    r"[A-Za-z0-9_~-][A-Za-z0-9._~-]*\.[mM][tT][pP]"
)


def _locked(item) -> bool:
    qualifiers = [{"type": q.type, "value": q.value} for q in item.qualifier or ()]
    return bool(extract_constraints(qualifiers).get("readOnly"))


def _mtp_file(submodel: model.Submodel) -> model.File | None:
    if submodel.kind != model.ModellingKind.TEMPLATE or _locked(submodel):
        return None
    for item in submodel.submodel_element:
        if (
            isinstance(item, model.File)
            and item.id_short == "MTPFile"
            and item.content_type == MTP_MEDIA
            and isinstance(item.semantic_id, model.ExternalReference)
            and len(item.semantic_id.key) == 1
            and item.semantic_id.key[0].type == model.KeyTypes.GLOBAL_REFERENCE
            and item.semantic_id.key[0].value == _SEMANTIC
            and not _locked(item)
        ):
            return item
    return None


@dataclass(frozen=True)
class SharedMtp:
    path: str
    other_id: str
    primary: model.File
    companion: model.File

    def proposal(self) -> dict[str, str]:
        return {"path": self.path, "companionId": self.other_id}


def shared_mtp(
    objects: model.DictObjectStore,
    files: aasx.DictSupplementaryFileContainer,
    submodel: model.Submodel,
    source: bytes,
) -> SharedMtp | None:
    """Offer one unambiguous pair only, and never replace stored content."""
    if submodel.id_short != "ModuleTypePackage":
        return None
    primary = _mtp_file(submodel)
    if not primary or not primary.value or not primary.value.startswith("/aasx/"):
        return None
    path = primary.value
    try:
        if attachment_suffix(path) not in {".aml", ".mtp"}:
            return None
    except PackageFileError:
        return None
    key = part_key(path)
    if any(part_key(name) == key for name in files):
        return None
    uses = [
        (name, kind)
        for name, kind in package_references(objects)
        if part_key(name) == key
    ]
    if uses != [(path, MTP_MEDIA), (path, MTP_MEDIA)]:
        return None
    # A missing relationship or unreadable part can leave a source entry out
    # of the SDK store. Never replace a link to those bytes, including aliases.
    with ZipFile(BytesIO(source)) as archive:
        if any(part_key("/" + name.lstrip("/")) == key for name in archive.namelist()):
            return None
    for target in objects:
        if (
            isinstance(target, model.Submodel)
            and target.id_short == "ProcessEquipmentAssembly"
        ):
            companion = _mtp_file(target)
            if (
                companion
                and companion.value == path
                and companion.semantic_id == primary.semantic_id
            ):
                return SharedMtp(path, target.id, primary, companion)
    return None


def reviewed_link(proposal: dict | None, digest: str | None, data: dict) -> str | None:
    """Validate the saved decision against the exact template and current File edit."""
    decision = (data.get("metadata") or {}).get("sharedMtpLink")
    if decision is None:
        return None
    edited = (data.get("elements") or {}).get("MTPFile")
    if (
        not isinstance(decision, dict)
        or not isinstance(edited, dict)
        or not proposal
        or not digest
        or set(decision) != {"templateSha256", "companionId", "href"}
        or decision["templateSha256"] != digest
        or decision["companionId"] != proposal["companionId"]
        or decision["href"] != edited.get("value")
        or edited.get("contentType", MTP_MEDIA) != MTP_MEDIA
        or edited.get("semanticId", _SEMANTIC) != _SEMANTIC
        or edited.get("occurrences")
    ):
        raise ValueError(
            "Clear the stale MTP link decision and review both references."
        )
    href = decision["href"]
    if href == MTP_PART:
        return href
    if not isinstance(href, str) or len(href) > 1024 or not _LINK.fullmatch(href):
        raise ValueError(
            "Use a plain HTTPS link to an MTP file without credentials, parameters or fragments."
        )
    return href


def pending_mtp_link(
    objects: model.DictObjectStore,
    files: aasx.DictSupplementaryFileContainer,
    submodel: model.Submodel,
    source: bytes,
    data: dict,
) -> tuple[SharedMtp, str] | None:
    if (data.get("metadata") or {}).get("sharedMtpLink") is None:
        return None
    pair = shared_mtp(objects, files, submodel, source)
    href = reviewed_link(
        pair.proposal() if pair else None, hashlib.sha256(source).hexdigest(), data
    )
    if not pair or not href:
        raise ValueError("Review the original MTP references again.")
    if href == MTP_PART:
        # A second path may name a stored part, even if the SDK omitted it.
        key = part_key(MTP_PART)
        aliases = [
            name for name, _ in package_references(objects)
            if part_key(name) == key and name != pair.path
        ]
        with ZipFile(BytesIO(source)) as archive:
            stored = any(part_key("/" + n.lstrip("/")) == key for n in archive.namelist())
        if aliases or stored or any(part_key(name) == key for name in files):
            raise ValueError("The reviewed MTP package path is already in use.")
    return pair, href


def apply_mtp_link(pending: tuple[SharedMtp, str] | None) -> None:
    if pending is None:
        return
    pair, href = pending
    if (
        pair.primary.value != href
        or pair.primary.content_type != MTP_MEDIA
        or pair.primary.semantic_id != pair.companion.semantic_id
        or pair.companion.value != pair.path
    ):
        raise ValueError("The MTP file edit no longer matches the reviewed link.")
    pair.companion.value = href
