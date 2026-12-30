# SPDX-License-Identifier: MPL-2.0
"""Explicit identities for new Classic handoffs, independent of template identifiers."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from basyx.aas import model

from app.schemas.form_data import ValidationError
from app.services.submodel_identity import set_shell_id, valid_new_identifier

KINDS = {
    "Instance": model.AssetKind.INSTANCE,
    "Type": model.AssetKind.TYPE,
    "Role": model.AssetKind.ROLE,
    "NotApplicable": model.AssetKind.NOT_APPLICABLE,
}
LABELS = {
    "aasId": "AAS identifier",
    "globalAssetId": "Global asset identifier",
    "submodelId": "Submodel identifier",
}


def requested(metadata: dict[str, Any] | None) -> bool:
    # Old clients only supplied a submodel ID. A partial set of shell identity
    # fields must never quietly enter that compatibility path.
    return bool(
        metadata and {"aasId", "globalAssetId", "assetKind"}.intersection(metadata)
    )


def _errors(
    metadata: dict[str, Any], reserved: Iterable[str | None], specific_ids: bool
) -> list[ValidationError]:
    errors = []

    def reject(key: str, message: str) -> None:
        errors.append(
            ValidationError(field=f"metadata.{key}", message=message, code="identity")
        )

    used = {value.strip() for value in reserved if isinstance(value, str)}
    seen = set()
    for key, label in LABELS.items():
        value = metadata.get(key)
        if not valid_new_identifier(value):
            reject(
                key,
                f"{label} must be 1–2048 printable characters without outer spaces.",
            )
        elif value in used:
            reject(
                key,
                f"{label} must differ from identifiers already present in the source.",
            )
        elif value in seen:
            reject(key, "Use different identifiers for the AAS, asset and submodel.")
        else:
            seen.add(value)
    kind = metadata.get("assetKind")
    if not isinstance(kind, str) or kind not in KINDS:
        reject(
            "assetKind", "Choose Instance, Type, Role or NotApplicable for the asset."
        )
    if specific_ids and metadata.get("confirmSpecificAssetIds") is not True:
        reject(
            "confirmSpecificAssetIds",
            "Review the existing specific asset IDs before keeping them on another asset.",
        )
    return errors


def form_identity_errors(
    schema: dict[str, Any], metadata: dict[str, Any] | None
) -> list[ValidationError]:
    if not metadata:
        return []
    if not requested(metadata):
        value = metadata.get("submodelId")
        if value in (None, "", schema.get("submodelId")) or valid_new_identifier(value):
            return []
        return [
            ValidationError(
                field="metadata.submodelId",
                code="identity",
                message=(
                    "Submodel identifier must be 1–2048 printable characters without outer spaces."
                ),
            )
        ]
    aas = schema.get("aas") or {}
    asset = aas.get("assetInformation") or {}
    reserved = (schema.get("submodelId"), aas.get("id"), asset.get("globalAssetId"))
    return _errors(metadata, reserved, bool(asset.get("specificAssetIds")))


def apply_instance_identity(
    store: model.DictIdentifiableStore[model.Identifiable],
    submodel: model.Submodel,
    metadata: dict[str, Any],
) -> None:
    """Assign the selected model's owning shell or create one for a lone submodel.

    The caller owns a private, freshly parsed store. Never rename an unrelated
    shell or guess which of multiple owners the author intended.
    """
    shells = [obj for obj in store if isinstance(obj, model.AssetAdministrationShell)]
    owners = [
        shell
        for shell in shells
        if any(
            len(ref.key) == 1
            and ref.key[0].type == model.KeyTypes.SUBMODEL
            and ref.key[0].value == submodel.id
            for ref in shell.submodel
        )
    ]
    if shells and len(owners) != 1:
        raise ValueError(
            "Select a submodel with exactly one owning AAS before assigning identities."
        )
    if not shells and sum(isinstance(obj, model.Submodel) for obj in store) != 1:
        raise ValueError(
            "A package with several unowned submodels needs an explicit shell mapping."
        )
    owner = owners[0] if owners else None
    reserved = [obj.id for obj in store]
    reserved.extend(shell.asset_information.global_asset_id for shell in shells)
    specific = owner.asset_information.specific_asset_id if owner else ()
    errors = _errors(metadata, reserved, bool(specific))
    if errors:
        raise ValueError(errors[0].message)
    kind = KINDS[metadata["assetKind"]]
    asset_id = metadata["globalAssetId"]
    if owner is None:
        store.add(
            model.AssetAdministrationShell(
                id_=metadata["aasId"],
                asset_information=model.AssetInformation(
                    asset_kind=kind, global_asset_id=asset_id
                ),
                submodel={model.ModelReference.from_referable(submodel)},
            )
        )
        return

    if any(
        item.name.casefold() == "globalassetid" and item.value != asset_id
        for item in specific
    ):
        raise ValueError(
            "A specific asset ID conflicts with the new global asset identifier."
        )
    set_shell_id(store, owner, metadata["aasId"])
    owner.asset_information.global_asset_id = asset_id
    owner.asset_information.asset_kind = kind
