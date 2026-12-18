"""Compatible entry point for the AAS model modules.

The code lives in four modules. Import from the one you need in new code:

- ``model_data``: plain helpers for AAS JSON, without an AAS SDK.
- ``model_codecs``: reading, writing and verifying AAS 3.0 and 3.1.
- ``model_sources``: quick starts, released guides and template matching.
- ``model_checks``: field-level checks against a quick start or guide.

Each module looks a name up in itself. A test that replaces a function must
patch the module whose code calls it. Replacing a name here changes nothing.
"""

from .model_checks import (
    FIELD_NAMES,
    GuideMatch,
    check_guide,
    excessive_duration_precision,
    has_guided_values,
    match_guides,
    present,
    template_checks,
)
from .model_codecs import (
    ENGINES,
    FORMATS,
    IEC61360_ALIASES,
    IEC61360_ID,
    MODEL_ERRORS,
    ModelError,
    legacy_iec_count,
    model_from_json,
    parse_model,
    serialize,
    verify_model,
)
from .model_data import compact, field, issue, nodes, semantic
from .model_sources import (
    RESOURCES,
    TEMPLATES,
    catalogue,
    definitions_for,
    matches_source,
    source_for,
    template_of,
)

__all__ = [
    "ENGINES",
    "FIELD_NAMES",
    "FORMATS",
    "IEC61360_ALIASES",
    "IEC61360_ID",
    "MODEL_ERRORS",
    "RESOURCES",
    "TEMPLATES",
    "GuideMatch",
    "ModelError",
    "catalogue",
    "check_guide",
    "compact",
    "definitions_for",
    "excessive_duration_precision",
    "field",
    "has_guided_values",
    "issue",
    "legacy_iec_count",
    "match_guides",
    "matches_source",
    "model_from_json",
    "nodes",
    "parse_model",
    "present",
    "semantic",
    "serialize",
    "source_for",
    "template_checks",
    "template_of",
    "verify_model",
]
