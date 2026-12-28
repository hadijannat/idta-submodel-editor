"""Independent BaSyx read-back of the exact AASX bytes and comparison diagnostics."""

from __future__ import annotations

import io
import logging
from collections import Counter
from contextvars import ContextVar
from importlib.metadata import version
from typing import Any

from basyx.aas import model
from basyx.aas.adapter import aasx
from basyx.aas.adapter import json as basyx_json

from .model_data import compact, nodes
from .package import Part, can_read_package
from .safety import digest, read_json, safe_path

# The BaSyx adapters log paths, identifiers and content before returning.
# Keep diagnostics out of service logs for this call only. Changing a logger's
# level or redirecting stderr would also affect unrelated concurrent requests.
_checking_product = ContextVar("studio_checking_product", default=False)


def _outside_product_check(record: logging.LogRecord) -> bool:
    return not _checking_product.get()


for _adapter in ("aasx", "json.json_deserialization", "xml.xml_deserialization"):
    logging.getLogger("basyx.aas.adapter." + _adapter).addFilter(_outside_product_check)


class _ReaderEncoder(basyx_json.AASToJsonEncoder):
    """Render an empty BaSyx Entity ID collection as an absent optional field."""

    def default(self, obj: object) -> object:
        result = super().default(obj)
        # BaSyx 2.1 initializes this collection even for an absent attribute.
        # AAS JSON requires at least one entry when specificAssetIds is present.
        if (
            isinstance(obj, model.Entity)
            and not obj.specific_asset_id
            and isinstance(result, dict)
            and result.get("specificAssetIds") == []
        ):
            del result["specificAssetIds"]
        return result


_ROOT_COLLECTIONS = frozenset(
    {"assetAdministrationShells", "submodels", "conceptDescriptions"}
)


def _unordered(items: list, field_name: str) -> bool:
    # IDTA 01003-a v3.1.1, Value List Attributes. Compare complete pairs,
    # preserving duplicates and value-to-ID bindings.
    return (
        field_name in _ROOT_COLLECTIONS
        or field_name in {"isCaseOf", "supplementalSemanticIds", "valueReferencePairs"}
        or all(isinstance(v, dict) and "language" in v and "text" in v for v in items)
    )


def comparison_view(value: Any, field_name: str = "") -> Any:
    """Compare two SDK views without rewriting either model or its exported bytes.

    Account for metamodel defaults and set-valued associations. Reference keys,
    ordinary values, list indices and the text of every definition remain exact.
    See IDTA 01001, HasKind, Qualifier and SubmodelElementList.
    """
    if isinstance(value, dict):
        item = {key: comparison_view(v, key) for key, v in value.items()}
        if value.get("modelType") == "Submodel":
            item.setdefault("kind", "Instance")
        if value.get("modelType") == "SubmodelElementList":
            item.setdefault("orderRelevant", True)
        if field_name == "qualifiers":
            item.setdefault("kind", "ConceptQualifier")
        # Give each nested object a consistent key order for set comparison.
        return dict(sorted(item.items()))
    if isinstance(value, list):
        items = [comparison_view(v, field_name) for v in value]
        if len(items) > 1 and _unordered(items, field_name):
            return sorted(items, key=compact)
        return items
    return value


def _set_difference(
    source: list, left: list, right: list, path: str, field_name: str
) -> str:
    """Locate a single unambiguous change in an unordered collection."""
    # Sorted positions belong to the comparison view, never to the supplier.
    # Only the failure path needs to count the original entries.
    before, after = [compact(v) for v in left], [compact(v) for v in right]
    original, observed = Counter(before), Counter(after)
    removed, added = original - observed, observed - original
    if removed.total() != 1 or added.total() != 1:
        return path
    old, new = next(iter(removed)), next(iter(added))
    if original[old] != 1:
        return path
    for index, value in enumerate(source):
        if compact(comparison_view(value, field_name)) == old:
            return (
                first_change(
                    left[before.index(old)],
                    right[after.index(new)],
                    f"{path}[{index}]",
                    source=value,
                    field_name=field_name,
                )
                or path
            )
    return path


def first_change(
    left: Any,
    right: Any,
    path: str = "environment",
    *,
    source: Any = None,
    field_name: str = "",
) -> str | None:
    """Locate a difference without copying any supplier values into diagnostics."""
    if left == right:
        return None
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(left.keys() | right.keys()):
            if key not in left or key not in right:
                return f"{path}.{key}"
            if left[key] != right[key]:
                return first_change(
                    left[key],
                    right[key],
                    f"{path}.{key}",
                    source=source.get(key) if isinstance(source, dict) else None,
                    field_name=key,
                )
    elif isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return path
        if isinstance(source, list) and len(left) > 1 and _unordered(left, field_name):
            return _set_difference(source, left, right, path, field_name)
        for index, (a, b) in enumerate(zip(left, right)):
            if a != b:
                return first_change(
                    a,
                    b,
                    f"{path}[{index}]",
                    source=source[index] if isinstance(source, list) else None,
                    field_name=field_name,
                )
    return path


def _by_identifier(items: Any) -> dict[str, dict] | None:
    """Index a root collection without collapsing malformed or repeated IDs."""
    if not isinstance(items, list):
        return None
    indexed: dict[str, dict] = {}
    for item in items:
        identifier = item.get("id") if isinstance(item, dict) else None
        if not isinstance(identifier, str) or not identifier or identifier in indexed:
            return None
        indexed[identifier] = item
    return indexed


def source_difference(obj: dict, independent: dict) -> str | None:
    """Match root objects by stable ID and report only supplier positions."""
    for name in sorted(obj.keys() | independent.keys()):
        path = f"environment.{name}"
        if name not in obj or name not in independent:
            return path
        if name not in _ROOT_COLLECTIONS:
            diff = first_change(
                comparison_view(obj[name], name),
                comparison_view(independent[name], name),
                path,
                source=obj[name],
                field_name=name,
            )
            if diff:
                return diff
            continue

        source = _by_identifier(obj[name])
        observed = _by_identifier(independent[name])
        if source is None or observed is None or len(source) != len(observed):
            return path
        # Do not sort by mutable fields such as the description. One edit
        # can otherwise move an object ahead of an unchanged neighbour.
        for index, (identifier, item) in enumerate(source.items()):
            if identifier not in observed:
                return f"{path}[{index}].id"
            left = comparison_view(item)
            right = comparison_view(observed[identifier])
            if left != right:
                return first_change(left, right, f"{path}[{index}]", source=item)
    return None


def reader_message(reader: dict, obj: dict, target: str, fmt: str) -> str:
    if (
        fmt == "aasx-xml"
        and not can_read_package(target, fmt)
        and reader.get("reason") == "KeyError"
    ):
        return (
            "BaSyx 2.1 requires the 3.1 XML namespace. "
            "For a second read of AAS 3.0, use an AASX with JSON."
        )
    diff = reader.get("firstDifference")
    if diff and ".qualifiers[" in diff and diff.endswith(".value"):
        return (
            "BaSyx returned a different qualifier value. It can omit an explicit false. "
            "Check the recipient's reader. The original model was kept."
        )
    if diff and ".specificAssetIds" in diff:
        return (
            "BaSyx returned different specificAssetIds. Check the asset identifiers "
            "with the recipient. The original model was kept."
        )
    if diff and diff.endswith(".value"):
        row = next(
            (el for path, el in nodes(obj, "environment") if f"{path}.value" == diff),
            {},
        )
        if row.get("valueType") == "xs:duration":
            return (
                "BaSyx did not return this duration exactly. Check the original measurement. "
                "For zero use P0D. For exactly one hour use PT1H. No value was changed."
            )
        if row.get("valueType") in ("xs:float", "xs:double"):
            return (
                "BaSyx did not return this floating-point value exactly. Check precision "
                "and notation with the buyer. For example, 0 can return as 0.0. "
                "The original value was kept."
            )
        if row.get("valueType") == "xs:dateTime":
            return (
                "BaSyx did not return this timestamp exactly. Check the time zone and "
                "fractional seconds. For UTC, Z can return as +00:00. "
                "The original value was kept."
            )
    return "The independent reader could not confirm the entire model, identifiers and attachments."


def independent(data: bytes, obj: dict, parts: list[Part]) -> dict:
    info = {"engine": "BaSyx Python"}
    token = _checking_product.set(True)
    try:
        info["engine"] += " " + version("basyx-python-sdk")
        store: model.DictIdentifiableStore[model.Identifiable] = (
            model.DictIdentifiableStore()
        )
        files = aasx.DictSupplementaryFileContainer()
        with aasx.AASXReader(io.BytesIO(data), failsafe=False) as reader:
            reader.read_into(store, files)
        expected = {o["id"] for kind in _ROOT_COLLECTIONS for o in obj.get(kind, [])}
        observed = {o.id for o in store}
        wanted = {
            p.path: (digest(p.content), p.media) for p in parts if p.role == "file"
        }
        actual = {
            safe_path(name): (
                files.get_sha256(name).hex(),
                files.get_content_type(name),
            )
            for name in files
        }
        # Ask BaSyx for the complete store in memory. Keep the same encoder
        # and strict JSON read, without streaming tokens through StringIO.
        rendered = basyx_json.object_store_to_json(store, encoder=_ReaderEncoder)
        independent = read_json(rendered.encode())
        first_change = source_difference(obj, independent)
        model_match = first_change is None
        match = expected == observed and wanted == actual and model_match
        return {
            **info,
            "status": "passed" if match else "different",
            "modelMatches": model_match,
            "firstDifference": first_change,
            "identifiersMatch": expected == observed,
            "attachmentsMatch": wanted == actual,
            "identifiables": len(observed),
            "attachments": len(actual),
        }
    except Exception as exc:
        # A second reader is evidence, never a fallback for the normative model check.
        return {**info, "status": "unreadable", "reason": type(exc).__name__}
    finally:
        _checking_product.reset(token)
