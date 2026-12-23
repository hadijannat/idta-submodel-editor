"""Semantic apply-preview helpers."""

from __future__ import annotations

from app.schemas.semantic import SemanticEntry
from app.services.semantic.validate import type_compatibility
from app.utils.xsd_mapping import XSD_INTEGER_BOUNDS


ECLASS_DATATYPE_MAP: dict[str, tuple[str, str | None]] = {
    "STRING_TRANSLATABLE": ("MultiLanguageProperty", "xs:string"),
    "STRING": ("Property", "xs:string"),
    "REAL_MEASURE": ("Property", "xs:double"),
    "REAL": ("Property", "xs:double"),
    "INTEGER_MEASURE": ("Property", "xs:int"),
    "INTEGER": ("Property", "xs:int"),
    "BOOLEAN": ("Property", "xs:boolean"),
    "DATE": ("Property", "xs:date"),
    "DATE_TIME": ("Property", "xs:dateTime"),
}


def preview_application(
    entry: SemanticEntry,
    current_element_type: str | None,
    current_value_type: str | None,
    prefer_iri: bool,
) -> tuple[str, str | None, str | None, list[str], list[str]]:
    warnings: list[str] = []
    notes: list[str] = []

    semantic_id = (
        entry.canonicalIri if prefer_iri and entry.canonicalIri else entry.canonicalId
    )

    suggested_element_type: str | None = None
    suggested_value_type: str | None = None

    if entry.datatypeHint:
        mapping = ECLASS_DATATYPE_MAP.get(entry.datatypeHint.upper())
        if mapping:
            suggested_element_type, suggested_value_type = mapping
            hint = entry.datatypeHint.upper()
            # Official IDTA templates cite STRING concepts from every kind of
            # element. A number, boolean or date needs an element that holds one.
            if hint == "STRING_TRANSLATABLE":
                unfit = current_element_type == "Property"
            else:
                unfit = hint != "STRING" and current_element_type not in (
                    None,
                    "",
                    "Property",
                    "Range",
                    "SubmodelElementList",
                )
            if unfit:
                warnings.append(
                    f"Dictionary datatype suggests {suggested_element_type}"
                )
            if current_value_type and suggested_value_type:
                outcome = type_compatibility(hint, current_value_type)
                if hint.startswith("REAL") and current_value_type in XSD_INTEGER_BOUNDS:
                    notes.append(
                        f"{current_value_type} holds only whole numbers; "
                        f"the dictionary datatype is {hint}"
                    )
                # Hints outside the table keep the plain comparison.
                if outcome == "incompatible" or (
                    outcome is None and current_value_type != suggested_value_type
                ):
                    warnings.append(
                        f"Dictionary datatype suggests valueType {suggested_value_type}"
                    )
        else:
            notes.append(f"No datatype mapping available for {entry.datatypeHint}")

    return semantic_id, suggested_element_type, suggested_value_type, warnings, notes
