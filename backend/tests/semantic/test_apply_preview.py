from app.schemas.semantic import SemanticEntry
from app.services.semantic.apply import preview_application


def test_apply_preview_prefers_iri():
    entry = SemanticEntry(
        provider="eclass_offline",
        kind="property",
        canonicalId="0173-1#02-AAO677#002",
        canonicalIri="https://api.eclass-cdp.com/0173-1#02-AAO677#002",
        preferredName="Torque",
    )

    semantic_id, element_type, value_type, warnings, notes = preview_application(
        entry,
        current_element_type="Property",
        current_value_type="xs:double",
        prefer_iri=True,
    )

    assert semantic_id == entry.canonicalIri
    assert warnings == []
    assert notes == []


def test_apply_preview_warns_on_mismatch():
    entry = SemanticEntry(
        provider="eclass_offline",
        kind="property",
        canonicalId="0173-1#02-AAB113#004",
        canonicalIri=None,
        preferredName="Manufacturer name",
        datatypeHint="STRING_TRANSLATABLE",
    )

    semantic_id, element_type, value_type, warnings, notes = preview_application(
        entry,
        current_element_type="Property",
        current_value_type="xs:string",
        prefer_iri=True,
    )

    assert semantic_id == entry.canonicalId
    assert element_type == "MultiLanguageProperty"
    assert warnings


def _preview(hint, element_type, value_type):
    entry = SemanticEntry(
        provider="demo",
        kind="property",
        canonicalId="urn:example:fictional:cd:width",
        datatypeHint=hint,
    )
    return preview_application(entry, element_type, value_type, prefer_iri=False)[3]


def test_apply_preview_accepts_compatible_value_types():
    # A URL is a string, and xs:long or xs:integer hold only integers.
    assert _preview("STRING", "Property", "xs:anyURI") == []
    assert _preview("INTEGER_MEASURE", "Property", "xs:integer") == []
    assert _preview("INTEGER_MEASURE", "Property", "xs:long") == []
    assert _preview("REAL_MEASURE", "Property", "xs:decimal") == []


def test_apply_preview_still_warns_on_incompatible_value_types():
    assert _preview("REAL_MEASURE", "Property", "xs:string")
    assert _preview("INTEGER_MEASURE", "Property", "xs:double")
    assert _preview("BOOLEAN", "Property", "xs:string")
    # Hints outside the AAS enumeration keep the earlier equality check.
    assert _preview("real", "Property", "xs:string")
    assert _preview("real", "Property", "xs:double") == []


def test_apply_preview_kind_warning_only_between_property_kinds():
    # A File, list or Range that cites a plain concept is ordinary content.
    assert _preview("STRING", "File", None) == []
    assert _preview("STRING", "SubmodelElementList", None) == []
    assert _preview("REAL_MEASURE", "Range", "xs:double") == []
    assert _preview("STRING", "MultiLanguageProperty", None) == []
    assert _preview("REAL_MEASURE", "MultiLanguageProperty", None)
    assert _preview("STRING_TRANSLATABLE", "Property", "xs:string")
