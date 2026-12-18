# SPDX-License-Identifier: MPL-2.0
"""Read, write and verify AAS 3.0 and 3.1 with the aas-core SDKs.

Each function selects its SDK through one table. A version or encoding that
is not in the table is refused. Nothing falls back to another version.
"""

from __future__ import annotations

from itertools import islice
from types import ModuleType
from typing import Any, NamedTuple

import aas_core3
import aas_core3_1
from aas_core3 import jsonization as j30, verification as v30, xmlization as x30
from aas_core3_1 import jsonization as j31, verification as v31, xmlization as x31

from .guide_integers import excessive_digits, integer_length_hint
from .model_data import compact, issue, nodes
from .safety import MAX_MODEL, StudioError, read_json, xml_root


class _Version(NamedTuple):
    """The SDK modules and the reading rules of one metamodel version."""

    engine: str
    json: ModuleType
    xml: ModuleType
    verification: ModuleType
    # AAS 3.0 requires contentType on File and Blob. AAS 3.1 made it optional,
    # so an element without a file can be read there.
    missing_media_type: str | None


_VERSIONS = {
    "3.1": _Version(f"aas-core3.1 {aas_core3_1.__version__}", j31, x31, v31, None),
    "3.0": _Version(
        f"aas-core3.0 {aas_core3.__version__}",
        j30,
        x30,
        v30,
        "AAS 3.0 requires a media type here. Attach a real file, remove the optional element or choose AAS 3.1 if the buyer accepts it.",
    ),
}
_NAMESPACES = {version.xml.NAMESPACE: target for target, version in _VERSIONS.items()}
ENGINES = {target: version.engine for target, version in _VERSIONS.items()}
ENCODINGS = frozenset({"json", "xml"})
FORMATS = {"aasx-json", "aasx-xml", "json", "xml"}


class ModelError(StudioError):
    def __init__(self, path: str, message: str):
        self.path = path
        super().__init__(message)


MODEL_ERRORS = (
    j30.DeserializationException,
    x30.DeserializationException,
    j31.DeserializationException,
    x31.DeserializationException,
)


def _version(target: Any) -> _Version:
    version = _VERSIONS.get(target) if isinstance(target, str) else None
    if version is None:
        raise StudioError("Select AAS 3.0 or 3.1.")
    return version


def _encoding(fmt: Any) -> str:
    if not isinstance(fmt, str) or fmt not in ENCODINGS:
        raise StudioError("Select JSON or XML for the AAS model.")
    return fmt


def model_from_json(obj: dict, target: str) -> Any:
    version = _version(target)
    if not any(
        k in obj
        for k in ("assetAdministrationShells", "submodels", "conceptDescriptions")
    ):
        raise StudioError(
            "Expected an AAS environment with shells, submodels or concept descriptions."
        )
    codec = version.json
    try:
        model = codec.environment_from_jsonable(obj)
        if codec.to_jsonable(model) != obj:
            raise StudioError(
                "Some fields would change on read-back. The environment was left untouched."
            )
        return model
    except MODEL_ERRORS as exc:
        path = str(exc.path).lstrip(".")
        if version.missing_media_type and "contentType" in exc.cause:
            raise ModelError(path, version.missing_media_type) from exc
        raise ModelError(
            path, f"AAS {target} at {path or 'root'} · {exc.cause[:300]}"
        ) from exc
    except (
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        ValueError,
        OverflowError,
    ) as exc:
        if isinstance(exc, StudioError):
            raise
        raise StudioError(f"The model could not be decoded as AAS {target}.") from exc


def parse_model(data: bytes, fmt: str, target: str = "3.1") -> tuple[dict, str]:
    """Read one model. JSON is read as ``target``. XML selects its own namespace."""
    fmt = _encoding(fmt)
    _version(target)
    if len(data) > MAX_MODEL:
        raise StudioError("Choose an AAS environment under 6 MiB.")
    if fmt == "json":
        obj = read_json(data)
        if obj.get("modelType") == "Submodel":
            obj = {"submodels": [obj]}
        model_from_json(obj, target)
        return obj, target
    root = xml_root(data)
    namespace = root.tag[1:].partition("}")[0] if root.tag.startswith("{") else ""
    if namespace not in _NAMESPACES:
        raise StudioError("Choose AAS XML with the 3.0 or 3.1 namespace.")
    target = _NAMESPACES[namespace]
    version = _VERSIONS[target]
    try:
        source = data.decode("utf-8-sig")
        if root.tag.endswith("}submodel"):
            submodel = version.xml.submodel_from_str(source)
            obj = {"submodels": [version.json.to_jsonable(submodel)]}
        else:
            obj = version.json.to_jsonable(version.xml.environment_from_str(source))
        return obj, target
    except MODEL_ERRORS as exc:
        raise StudioError(
            f"Unable to read XML at {exc.path} · {exc.cause[:300]}"
        ) from exc
    except (
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        ValueError,
        OverflowError,
    ) as exc:
        raise StudioError("The AAS XML structure could not be read.") from exc


def serialize(obj: dict, fmt: str, target: str) -> bytes:
    fmt = _encoding(fmt)
    model = model_from_json(obj, target)
    if fmt == "json":
        return compact(obj)
    return _version(target).xml.to_str(model).encode()


def verify_model(obj: dict, target: str) -> list[dict]:
    model = model_from_json(obj, target)
    engine = _version(target).verification
    try:
        errors = [
            issue("model", e.cause, str(e.path).lstrip("."))
            for e in islice(engine.verify(model), 101)
        ]
        if len(errors) > 100:
            errors[-1] = issue(
                "model",
                "More than 100 model errors. Fix these and run the checks again.",
            )
        return errors
    except (ValueError, TypeError, RecursionError, IndexError, OverflowError) as exc:
        if isinstance(exc, ValueError):
            # The SDK can raise before reporting a path. Locate the original
            # field only on failure, keeping the successful verification fast.
            for path, row in nodes(obj):
                if row["modelType"] not in ("Property", "Range"):
                    continue
                for key in (
                    ("min", "max") if row["modelType"] == "Range" else ("value",)
                ):
                    if excessive_digits(row, key):
                        name = row.get("idShort") or row["modelType"]
                        raise ModelError(
                            f"{path}.{key}", integer_length_hint(name)
                        ) from exc
        raise StudioError(
            "Model verification did not finish. Check typed values and numeric ranges."
        ) from exc


# IDTA-01003-a v3.1.1, "Data Specification IEC61360 Template Specification".
# Match the four published aliases only, never a prefix or an arbitrary semantic ID.
IEC61360_ID = (
    "https://admin-shell.io/DataSpecificationTemplates/DataSpecificationIec61360/3"
)
IEC61360_ALIASES = frozenset(
    f"{scheme}://admin-shell.io/DataSpecificationTemplates/DataSpecification{case}61360/3/0"
    for scheme in ("http", "https")
    for case in ("IEC", "Iec")
)


def legacy_iec_count(obj: dict, target: str) -> int:
    """A compatibility note for 3.1, independent of validation and original-CD matching."""
    _version(target)
    if target != "3.1":
        return 0
    count = 0
    for cd in obj.get("conceptDescriptions", []):
        for entry in cd.get("embeddedDataSpecifications", []):
            ref = entry.get("dataSpecification", {})
            keys = ref.get("keys", [])
            if (
                entry.get("dataSpecificationContent", {}).get("modelType")
                == "DataSpecificationIec61360"
                and set(ref) == {"type", "keys"}
                and ref["type"] == "ExternalReference"
                and len(keys) == 1
                and keys[0].get("type") == "GlobalReference"
                and keys[0].get("value") in IEC61360_ALIASES
            ):
                count += 1
    return count
