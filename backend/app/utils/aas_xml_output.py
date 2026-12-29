# SPDX-License-Identifier: MPL-2.0
"""Correct the generated AAS model part before independent XML read-back."""

from lxml import etree

_AAS = "{https://admin-shell.io/aas/3/1}"


def omit_absent_blob_values(data: bytes) -> bytes:
    """Remove only bare, textless value elements directly inside Blob.

    BaSyx 2.1 writes a value element even for Blob.value=None. The optional
    value is absent in the JSON representation. The caller still compares
    the complete reopened XML to that JSON before permitting a download.
    This also rejects any loss of an explicitly supplied zero-byte payload.
    """
    if b"blob" not in data:
        return data
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    root = etree.fromstring(data, parser)
    if root.tag != _AAS + "environment":
        return data
    changed = False
    for blob in root.iter(_AAS + "blob"):
        value = blob.find(_AAS + "value")
        if value is not None and value.text is None and not value.attrib and not len(value):
            blob.remove(value)
            changed = True
    if not changed:
        return data
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)
