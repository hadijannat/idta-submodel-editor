# SPDX-License-Identifier: MPL-2.0
"""What a product says and means, field by field, to compare it after every hop.

The comparison names the field and the property that changed. It repairs nothing: a
default that a receiver adds or drops counts as a change.
"""

import hashlib
import json

from scripts.studio_interop import ROOTS, elements

# Where a record keeps its fields. They have entries of their own.
_CHILDREN = ("submodelElements", "statements", "annotations")
_NESTED = ("SubmodelElementCollection", "SubmodelElementList")


def digest(value) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _node(node: dict) -> dict:
    """Every property, also one that this comparison has never heard of."""
    kind, out = node.get("modelType"), {}
    for key, value in node.items():
        below = key in _CHILDREN or (key == "value" and kind in _NESTED)
        if key == "value" and kind == "MultiLanguageProperty" and value:
            for text in value:
                _put(out, f"value@{text['language']}", text["text"])
        elif not (below and value):  # an empty list is not the same as none
            out[key] = value
    return out


def _put(out: dict, place: str, value) -> None:
    """A second record at the same place is a fact too, and never hides the first."""
    n, free = 1, place
    while free in out:
        n += 1
        free = f"{place} (no. {n})"
    out[free] = value


def _concept(record: dict) -> dict:
    """The parts worth naming, and a digest that notices all others."""
    out = {"whole": digest(record)}
    for i, spec in enumerate(record.get("embeddedDataSpecifications") or []):
        content = spec.get("dataSpecificationContent") or {}
        for name in ("dataType", "unit", "unitId", "valueFormat"):
            if name in content:
                out[f"{name}[{i}]"] = content[name]
        for name in ("preferredName", "definition"):
            for text in content.get(name) or []:
                _put(out, f"{name}[{i}]@{text['language']}", text["text"])
    return out


def facts(environment: dict) -> dict[str, dict]:
    """Every statement by its place. The order of records does not matter."""
    shells, submodels, concepts = (environment.get(kind) or [] for kind in ROOTS)
    out: dict[str, dict] = {}
    for shell in shells:
        _put(out, f"shell {shell['id']}", dict(shell))
    for submodel in submodels:
        place = f"submodel {submodel['id']}"
        _put(out, place, _node(submodel))
        for path, node in elements(submodel):
            _put(out, f"{place} {path}", _node(node))
    for concept in concepts:
        _put(out, f"concept {concept['id']}", _concept(concept))
    return out


def changes(wanted: dict, got: dict) -> list[str]:
    """`place: property` for everything that is missing, added or different."""
    a, b = facts(wanted), facts(got)
    out = [f"{place}: missing" for place in a if place not in b]
    out += [f"{place}: added" for place in b if place not in a]
    for place in a.keys() & b.keys():
        x, y = a[place], b[place]
        out += [
            f"{place}: {k}"
            for k in x.keys() | y.keys()
            if (k in x, x.get(k)) != (k in y, y.get(k))
        ]
    return sorted(out)


def uses(environment: dict, identifier: str) -> list[dict]:
    """Where a dictionary identifier is cited, and as what kind of field."""
    out = []
    for submodel in environment.get("submodels") or []:
        for path, node in elements(submodel):
            reference = node.get("semanticId") or {}
            if any(k["value"] == identifier for k in reference.get("keys") or []):
                out.append(
                    {
                        "path": path,
                        "element": node["modelType"],
                        "reference": reference["type"],
                        "keyTypes": [k["type"] for k in reference["keys"]],
                        "valueType": node.get("valueType"),
                        "value": node.get("value"),
                    }
                )
    return out
