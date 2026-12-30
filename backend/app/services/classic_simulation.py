# SPDX-License-Identifier: MPL-2.0
"""Flag two conflicts with IDTA 02005 v1.1 without altering template content."""

from basyx.aas import model

from app.services.submodel_elements import iterate_all_elements

_IDTA = "https://admin-shell.io/idta/"


def _matches(ref: model.Reference | None, suffix: str, *, root: bool = False) -> bool:
    if ref is None or len(ref.key) != 1 or ref.key[0].value != _IDTA + suffix:
        return False
    # The 1.1 and 1.1.1 packages use a Submodel key at the root.
    if root and isinstance(ref, model.ModelReference):
        return ref.key[0].type == model.KeyTypes.SUBMODEL
    return (
        isinstance(ref, model.ExternalReference)
        and ref.key[0].type == model.KeyTypes.GLOBAL_REFERENCE
    )


def simulation_notices(submodel: model.Submodel) -> list[str]:
    """Use the declared semantics and exact conflict, never a filename alone."""
    if submodel.kind != model.ModellingKind.TEMPLATE or not _matches(
        submodel.semantic_id, "SubmodelTemplate/SimulationModels/1/1", root=True
    ):
        return []

    joined = csv_conflict = False
    for field in iterate_all_elements(submodel.submodel_element):
        if isinstance(field, model.Property) and _matches(
            field.semantic_id, "SimulationModels/InitStateMethod/1/0"
        ):
            joined |= any(
                q.type == "FormChoices"
                and isinstance(q.value, str)
                and any(
                    part.strip() == "not necessary, by user interface"
                    for part in q.value.split(";")
                )
                for q in field.qualifier
            )
        elif isinstance(field, model.File) and _matches(
            field.semantic_id, "SimulationModels/QualityMetricFile/1/1"
        ):
            csv_conflict |= (
                (field.value or "").lower().endswith(".csv")
                and (field.content_type or "").lower() == "text/plain"
                and any(
                    q.type == "FormInfo"
                    and isinstance(q.value, str)
                    and q.value.strip().startswith("AML File ")
                    for q in field.qualifier
                )
            )

    notices = []
    if joined:
        notices.append(
            'InitStateMethod combines "not necessary" and "by user interface" in one '
            "suggestion. IDTA 02005 v1.1, table 26 lists two choices. "
            "Enter the actual method and confirm it with the provider."
        )
    if csv_conflict:
        notices.append(
            "QualityMetricFile names a CSV with type text/plain. The field notes "
            "and IDTA 02005 v1.1 describe an AML quality evaluation. "
            "Confirm the file and its media type with the provider before sharing."
        )
    return notices
