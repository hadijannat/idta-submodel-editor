"""Common assertions for guided examples and local group membership."""

from app.services.studio.models import template_checks


def _errors(env: dict) -> list[str]:
    return [i["message"] for i in template_checks(env) if i["severity"] == "error"]


def _member(parent: dict, name: str) -> dict:
    return next(row for row in parent["value"] if row["idShort"] == name)
