"""Reusable request builders for buyer, review and transfer tests."""

from app.services.studio import releases
from app.services.studio.requirement_fields import installed


def rule(field="SerialNumber", operator="present", *values, **changes):
    return {
        "field": field,
        "operator": operator,
        "values": list(values),
        "severity": "required",
        "scope": "every",
        "note": "",
        **changes,
    }


def guide(code="02006", *rules, **changes):
    return {
        "guide": code,
        "version": installed()[code]["version"],
        "releaseHash": releases.pins(releases.CURRENT)[code],
        "rules": list(rules),
        **changes,
    }


def request_v2(*guides, **changes):
    return {
        "schemaVersion": 2,
        "name": "Inlet valves",
        "version": "2026.1",
        "target": "3.1",
        "format": "aasx-json",
        "template": "any",
        "languages": [],
        "require": ["reader"],
        "guides": list(guides),
        **changes,
    }
