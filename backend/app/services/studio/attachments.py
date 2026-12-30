"""Validate file references, package parts and AutomationML links without network I/O."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from . import plant
from .model_data import template_issues
from .models import GuideMatch, field, issue, nodes
from .package import Part
from .safety import AML_TYPES, MEDIA, StudioError, media_type, safe_path


def web_address(value: Any, *, https: bool = False) -> bool:
    if not isinstance(value, str) or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return False
    try:
        url = urlsplit(value)
        return bool(
            url.scheme in (("https",) if https else ("https", "http"))
            and url.hostname
            and url.username is None
            and url.password is None
            and not url.netloc.endswith(":")
            and url.port != 0
        )
    except ValueError:
        return False


def package_path(value: str) -> str:
    """Interpret a relative AAS file value at the package root."""
    return safe_path(value if value.startswith("/") else "/" + value)


def file_checks(
    obj: dict, parts: list[Part], matches: tuple[GuideMatch, ...], *, embedded: bool
) -> list[dict]:
    supplied = {p.path: p for p in parts if p.role != "metadata"}
    used = set()
    result = []
    for path, node in nodes(obj):
        if node["modelType"] == "File":
            value = node.get("value")
        elif node["modelType"] == "AssetAdministrationShell":
            node = node["assetInformation"].get("defaultThumbnail", {})
            value = node.get("path")
            path += ".assetInformation.defaultThumbnail"
        else:
            continue
        if not value:
            continue
        if value.startswith("/") or not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", value):
            try:
                local = package_path(value)
            except (ValueError, UnicodeError):
                result.append(
                    issue(
                        "files",
                        "The package path is not a valid local reference.",
                        path,
                    )
                )
                continue
            used.add(local)
            if local not in supplied:
                result.append(issue("files", f"Select the missing file {value}.", path))
            elif (
                node.get("contentType")
                and supplied[local].media.lower() != node["contentType"].lower()
            ):
                result.append(
                    issue(
                        "files",
                        f"The media type of {value} differs from its AAS reference.",
                        path,
                    )
                )
        else:
            if web_address(value):
                result.append(
                    issue(
                        "buyer" if embedded else "files",
                        "Embed this file for the buyer."
                        if embedded
                        else "External file link. Its content was not retrieved.",
                        path,
                        warning=not embedded,
                    )
                )
            else:
                result.append(
                    issue(
                        "files",
                        "Choose an attachment or use an absolute HTTP(S) URL.",
                        path,
                    )
                )
    projects: dict[str, plant.Project | None] = {}
    properties: set[str] = set()
    for i, sm, code in matches:
        if code != plant.GUIDE:
            continue
        if not properties:
            properties = plant.property_names()
        path = f"submodels[{i}]"
        project = None
        file = field(sm, "AutomationMLData")
        value = file.get("value")
        if file.get("modelType") == "File" and value and not web_address(value):
            try:
                local = package_path(value)
            except StudioError:
                continue  # Reported by the package-path check above.
            if local in supplied:
                if local not in projects:
                    try:
                        if media_type(supplied[local].media) not in AML_TYPES:
                            raise StudioError(
                                "Select an AutomationML project for AutomationMLData."
                            )
                        projects[local] = plant.project(supplied[local].content)
                    except StudioError as exc:
                        projects[local] = None
                        result.append(issue("files", str(exc), path))
                project = projects[local]
        result.extend(
            template_issues(
                plant.check_links(sm, path, project, properties),
                path,
                kind="AutomationML link",
            )
        )
    for path, item in supplied.items():
        if media_type(item.media) not in MEDIA.values() and not projects.get(path):
            result.append(
                issue(
                    "files",
                    f"Preserved the bytes of {path}. This file type was not inspected.",
                    path,
                    warning=True,
                )
            )
        if path not in used and item.role == "file":
            result.append(
                issue(
                    "files",
                    f"Unreferenced supplementary file retained in the package · {path}",
                    warning=True,
                )
            )
    return result
