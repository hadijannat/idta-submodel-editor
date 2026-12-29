"""
AAS JSON output that respects "no empty arrays".

The AAS JSON schema forbids empty arrays: an attribute without entries is
left out. The SDK's JSON serializer writes ``"specificAssetIds": []`` for
every entity without specific asset IDs, which makes each export that
contains such an entity fail conformance checks. The helpers here remove
empty arrays from serialized output, both for plain JSON and for the JSON
part inside an AASX package. The package writer also handles missing Blob
values in the XML model part.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from typing import Any, BinaryIO

from basyx.aas.adapter import aasx

from app.utils.aas_xml_output import omit_absent_blob_values


def drop_empty_arrays(node: Any) -> Any:
    """Remove every object member whose value is an empty array, at any depth."""
    if isinstance(node, dict):
        return {
            key: drop_empty_arrays(value)
            for key, value in node.items()
            if not (isinstance(value, list) and not value)
        }
    if isinstance(node, list):
        return [drop_empty_arrays(item) for item in node]
    return node


def normalize_aas_json(text: str) -> str:
    """Return ``text`` without empty arrays; text that is not JSON is returned as is."""
    try:
        document = json.loads(text)
    except ValueError:
        return text
    return json.dumps(drop_empty_arrays(document))


def _json_bytes(data: bytes) -> bytes:
    return normalize_aas_json(data.decode("utf-8")).encode("utf-8")


class _ModelPart(io.BytesIO):
    """Buffer just the model and write its normalized bytes on close."""

    def __init__(self, target: BinaryIO, transform: Callable[[bytes], bytes]) -> None:
        super().__init__()
        self._target = target
        self._transform = transform

    def close(self) -> None:
        if self.closed:
            return
        data = self.getvalue()
        super().close()
        try:
            self._target.write(self._transform(data))
        finally:
            self._target.close()


class NormalizingAASXWriter(aasx.AASXWriter):
    """Normalize the model only. JSON and XML attachments are opaque user data."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._model_part: str | None = None
        open_part = self.writer.open_part

        def open_normalized_part(name: str, content_type: str) -> BinaryIO:
            part = open_part(name, content_type)
            if name != self._model_part:
                return part
            media_type = content_type.split(";")[0].strip()
            if media_type == "application/json":
                return _ModelPart(part, _json_bytes)
            if media_type == "application/xml":
                return _ModelPart(part, omit_absent_blob_values)
            return part

        self.writer.open_part = open_normalized_part

    def write_all_aas_objects(self, part_name: str, *args: Any, **kwargs: Any) -> None:
        previous, self._model_part = self._model_part, part_name
        try:
            super().write_all_aas_objects(part_name, *args, **kwargs)
        finally:
            self._model_part = previous
