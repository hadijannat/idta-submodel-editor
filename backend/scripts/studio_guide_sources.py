"""Source-specific decisions for compiling pinned IDTA models, never for uploads."""

from __future__ import annotations

import io
from zipfile import ZipFile

from app.services.studio.models import parse_model, verify_model
from app.services.studio.safety import MAX_MODEL, digest

MATERIALS = "a4973f94319f3b5aad1e45e737f9aeca8b093e610b7618a65dd47b0e459459be"
CONDITION = "fc3c81609ca4f923b77ca14d21c8dcf5202e385c94b5090b65148fcec870ab75"

# These two source definitions fail the AAS 3.1 model verifier. Keep their
# unmodified semantic references, but never issue them as valid definitions.
OMIT = {
    CONDITION: "urn:samm:io.admin-shell.idta.batterypass.product_condition:1.0.2#stateOfCharge",
    MATERIALS: "urn:samm:io.admin-shell.idta.batterypass.material_composition:1.0.1#MaterialComposition",
}


def source_model(original: dict, data: bytes) -> tuple[dict, list[str]]:
    """Read one exact source. Fail on any unreviewed content or model error."""
    sha = digest(data)
    if sha != original["sha256"] or original["sample"]:
        raise ValueError(f"Check original bytes for {original['name']}")
    if sha == MATERIALS:
        # This specific release has no JSON file. Its AASX uses external
        # relationships. Read only the pinned model part, never resolve targets.
        with ZipFile(io.BytesIO(data)) as archive:
            part = archive.getinfo("aasx/xml/content.xml")
            if part.file_size > MAX_MODEL:
                raise ValueError("Oversized embedded source model")
            env, version = parse_model(archive.read(part), "xml")
    elif original["opens"]:
        env, version = parse_model(data, "json")
    else:
        raise ValueError(f"Unsupported source for {original['name']}")
    excluded = []
    if sha in OMIT:
        cds = env["conceptDescriptions"]
        (invalid,) = [cd for cd in cds if cd["id"] == OMIT[sha]]
        if not verify_model({"conceptDescriptions": [invalid]}, version):
            raise ValueError("Recheck this source with the current verifier")
        cds.remove(invalid)
        excluded.append(invalid["id"])
    if version != "3.1" or verify_model(env, "3.1"):
        raise ValueError(
            f"Review the source for {original['name']} before installation"
        )
    return env, excluded
