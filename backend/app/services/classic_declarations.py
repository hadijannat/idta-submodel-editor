# SPDX-License-Identifier: MPL-2.0
"""Validate sparse Classic edits to declarations. No broker or device is contacted."""

from __future__ import annotations

from typing import Any

from basyx.aas import model
from basyx.aas.model import datatypes as dt

from app.services.template_constraints import extract_constraints
from app.utils.aas_verification import v31

_KINDS = {"Capability": "capability", "BasicEventElement": "event"}
_TEXTS = {"displayName": "display_name", "description": "description"}
_EVENT = {"direction", "state", "messageTopic", "minInterval", "maxInterval"}
_READ_ONLY = {"observed", "messageBroker", "lastUpdate"}
_OPERATION_VARIABLES = {
    "inputVariables", "outputVariables", "inoutputVariables", "inOutputVariables"
}
_DECLARATIONS = _OPERATION_VARIABLES | {"event", "capability"}


def capability_values(element: model.Capability) -> dict:
    """Only the element's own texts. A dictionary definition is never copied in."""
    return {
        "displayName": dict(element.display_name or {}),
        "description": dict(element.description or {}),
    }


def event_values(element: model.BasicEventElement) -> dict:
    return {
        "direction": element.direction.name.lower(),
        "state": element.state.name.lower(),
        "messageTopic": element.message_topic,
        "minInterval": dt.xsd_repr(element.min_interval)
        if element.min_interval is not None
        else None,
        "maxInterval": dt.xsd_repr(element.max_interval)
        if element.max_interval is not None
        else None,
    }


def _translations(key: str, original: dict, patch: dict):
    if not isinstance(patch, dict):
        raise ValueError(f"Supply {key} as a language-to-text map.")  # noqa: TRY004
    result = dict(original)
    spelling = {language.lower(): language for language in original}
    label = key == "displayName"
    limit = 128 if label else 1023
    for language, text in patch.items():
        if (
            not isinstance(language, str)
            or len(language) > 255
            or any(v31.verify_bcp_47_language_tag(language))
        ):
            raise ValueError(f"Use a BCP 47 language tag for {key}.")
        if spelling.setdefault(language.lower(), language) != language:
            raise ValueError(
                f"Use the existing language spelling in {key}, once per language."
            )
        if not isinstance(text, str):
            raise ValueError(  # noqa: TRY004
                f"Use text or an empty string to remove a {key} translation."
            )
        if not text:
            result.pop(language, None)
        elif (
            not text.strip()
            or len(text) > limit
            or not v31.matches_xml_serializable_string(text)
        ):
            raise ValueError(
                f"Use 1 to {limit} XML-safe characters for each {key} translation."
            )
        else:
            result[language] = text
    if not result:
        return None
    cls = model.MultiLanguageNameType if label else model.MultiLanguageTextType
    return cls(result)


def _interval(value: str | None):
    if value in ("", None):
        return None
    if (
        not isinstance(value, str)
        or len(value) > 128
        or not value.startswith("P")
        or not v31.matches_xs_duration(value)
    ):
        raise ValueError("Use a non-negative ISO 8601 interval, for example PT30S.")
    try:
        duration = dt.from_xsd(value, dt.Duration)
        serialized = dt.xsd_repr(duration)
    except (ValueError, OverflowError) as exc:
        raise ValueError("The interval cannot be represented by this editor.") from exc
    if serialized != value:
        raise ValueError(
            "Use an interval that round-trips exactly, for example PT1M30S or P0D. "
            "Use at most six fractional digits."
        )
    return duration


def _parts(duration) -> tuple[int, int]:
    """Months have no fixed length. Compare calendar and fixed units separately."""
    seconds = (
        (duration.days * 24 + duration.hours) * 3600
        + duration.minutes * 60
        + duration.seconds
    )
    return (
        duration.years * 12 + duration.months,
        seconds * 1_000_000 + duration.microseconds,
    )


def _event_changes(schema: dict, patch: dict) -> dict:
    if patch.keys() - _EVENT or not all(
        isinstance(text, str) for text in patch.values()
    ):
        raise ValueError(
            "Use event text fields only. References and the timestamp are read-only."
        )
    current = {**schema, **patch}
    if current.get("direction") not in ("input", "output") or current.get(
        "state"
    ) not in ("on", "off"):
        raise ValueError("Use direction input or output, and state on or off.")
    if current["direction"] == "input" and current.get("maxInterval"):
        raise ValueError("Clear the maximum interval before using input direction.")
    topic = current.get("messageTopic")
    if topic and (not topic.strip() or any(v31.verify_message_topic_type(topic))):
        raise ValueError("Use 1 to 255 XML-safe characters for the message topic.")
    low = _interval(current.get("minInterval"))
    high = _interval(current.get("maxInterval"))
    if (
        low is not None
        and high is not None
        and any(a > b for a, b in zip(_parts(low), _parts(high)))
    ):
        raise ValueError(
            "Use comparable intervals with the minimum at or below the maximum."
        )
    return {
        "direction": model.Direction[current["direction"].upper()],
        "state": model.StateOfEvent[current["state"].upper()],
        "message_topic": topic or None,
        "min_interval": low,
        "max_interval": high,
    }


def declaration_changes(schema: dict, submitted: dict) -> dict[str, Any]:
    """Shared by the form validator and direct hydration. Never drop misplaced edits."""
    if not _OPERATION_VARIABLES.isdisjoint(submitted):
        raise ValueError("Operation variables are read-only. Keep the source declarations.")
    if schema.get("modelType") == "Operation" and submitted.get("value") not in (None, ""):
        raise ValueError("An operation has no editable scalar value.")
    kind = _KINDS.get(schema.get("modelType"))
    if ("event" in submitted and kind != "event") or (
        "capability" in submitted and kind != "capability"
    ):
        raise ValueError("These declaration fields do not belong to this element.")
    if kind is None:
        return {}
    if submitted.get("value") not in (None, "") or submitted.keys() & (
        _EVENT | _READ_ONLY | _TEXTS.keys()
    ):
        raise ValueError(
            f"Use the {kind} object to edit declarations. This element has no scalar value."
        )
    patch = submitted.get(kind, {})
    if not isinstance(patch, dict):
        raise ValueError(f"Supply {kind} changes as an object.")  # noqa: TRY004
    if not patch:
        return {}
    if schema.get("readOnly"):
        raise ValueError("The template marks this declaration read-only.")
    if kind == "event":
        return _event_changes(schema, patch)
    if patch.keys() - _TEXTS.keys():
        raise ValueError(
            "A capability accepts displayName and description translations only."
        )
    original = schema.get("capabilityMetadata") or {}
    return {
        _TEXTS[key]: _translations(key, original.get(key) or {}, edits)
        for key, edits in patch.items()
    }


def apply_declaration(element: model.SubmodelElement, submitted: dict) -> None:
    schema: dict = {"modelType": type(element).__name__}
    if isinstance(element, model.Capability):
        schema["capabilityMetadata"] = capability_values(element)
    elif isinstance(element, model.BasicEventElement):
        schema.update(event_values(element))
    elif not isinstance(element, model.Operation) and _DECLARATIONS.isdisjoint(submitted):
        return
    if element.qualifier:
        qualifiers = [{"type": q.type, "value": q.value} for q in element.qualifier]
        schema["readOnly"] = extract_constraints(qualifiers).get("readOnly")
    changes = declaration_changes(schema, submitted)
    if isinstance(element, model.BasicEventElement) and changes:
        # The SDK enforces the input/maximum constraint on each assignment.
        element.max_interval = None
    for name, value in changes.items():
        setattr(element, name, value)
