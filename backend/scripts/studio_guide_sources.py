"""Source-specific decisions for compiling pinned IDTA models, never for uploads."""

from __future__ import annotations

import io
from zipfile import ZipFile

from app.services.studio.models import nodes, parse_model, verify_model
from app.services.studio.safety import MAX_MODEL, digest

MAINTENANCE = "f0690b71f9befccdfaf4aae29d79006bcfea5b8e99aeb0a8c1c6720c09093771"
AI_MODEL = "f627fe008e804b253b326b6b60927887b75a0020cf7d23f27ecc9a7ffc6d4c2c"
# Distinct identifiers with conflicting definitions and repeated occurrences.
MACHINING = "3041b196f82deeebc54a8e331a98373f7c0d95ddb5e7d3ebadce9c71a91fc325"
PURCHASE_ORDER = "91284b1d71924f30f83fb01657a47140ce556830d99f56048b95d67fd8fbdc0d"
CONNECTORS = "8393888a93f5e1dcc440a10216d81be08f5323fff4abc0d187af06dabb2c4d5b"
DUPLICATES = {
    MAINTENANCE: (1, 1),
    AI_MODEL: (1, 1),
    MACHINING: (1, 1),
    PURCHASE_ORDER: (10, 30),
}
DEVIATION = "https://admin-shell.io/idta/PredictiveMaintenance/Standarddeviation/1/0"
MTP = "2095d50306c94af5aa6eec8d5e7ed0032518f9e6eb850eea51161c8dbf6a60e4"
IEC_STRUCTURE = "e2206d2474d8439a140d399ff61997e43f29cabaff5e3188612c5ce5d56240a6"
PRODUCT_CHANGE = "6f17e2c652a9d2a3056a0e5391530db38881c3e5420903efa73b234a784fc543"
# Expected counts of instance names and corresponding invalid definitions.
COORDINATES = {
    "ca30730ea38620fd59b47117014040711be740899e147136ab46600319bb7b62": (15, 15),
    "1cbffeb17125d78de39f736d5a792f6b9eb8cc8e4d0b992b601a8338bc66d786": (7, 3),
}
MATERIALS = "a4973f94319f3b5aad1e45e737f9aeca8b093e610b7618a65dd47b0e459459be"
CONDITION = "fc3c81609ca4f923b77ca14d21c8dcf5202e385c94b5090b65148fcec870ab75"

# These two source definitions fail the AAS 3.1 model verifier. Keep their
# unmodified semantic references, but never issue them as valid definitions.
OMIT = {
    CONDITION: "urn:samm:io.admin-shell.idta.batterypass.product_condition:1.0.2#stateOfCharge",
    MATERIALS: "urn:samm:io.admin-shell.idta.batterypass.material_composition:1.0.1#MaterialComposition",
}


def _axis_names(env: dict, expected: tuple[int, int]) -> list[str]:
    """Use AASd-002 names only in the new instance plan. Keep semantic IDs."""
    axes = {"X", "Y", "Z"}
    elements = [e for _, e in nodes(env["submodels"]) if e.get("idShort") in axes]
    cds = env["conceptDescriptions"]
    invalid = [d for d in cds if d.get("idShort") in axes]
    if (len(elements), len(invalid)) != expected or any(
        not verify_model({"conceptDescriptions": [cd]}, "3.1") for cd in invalid
    ):
        raise ValueError("Recheck coordinate templates and definitions")
    for element in elements:
        element["idShort"] = "Axis" + element["idShort"]
    env["conceptDescriptions"] = [d for d in cds if d not in invalid]
    return [d["id"] for d in invalid]


def _definitions(env: dict, sha: str) -> list[str]:
    """Coalesce identical definitions. Never choose between conflicting ones."""
    by_id: dict[str, dict] = {}
    conflicts: set[str] = set()
    definitions = env.get("conceptDescriptions", [])
    for cd in definitions:
        if by_id.setdefault(cd["id"], cd) != cd:
            conflicts.add(cd["id"])
    if (len(conflicts), len(definitions) - len(by_id)) != DUPLICATES.get(sha, (0, 0)):
        raise ValueError("Check duplicate definition identifiers against the source")
    if len(definitions) != len(by_id):
        env["conceptDescriptions"] = [
            cd for name, cd in by_id.items() if name not in conflicts
        ]
    return sorted(conflicts)


def _connector_descriptions(env: dict) -> None:
    """One description per language. Preserve each original paragraph and its order."""
    changed = 0
    for _, element in nodes(env["submodels"]):
        original = element.get("description", [])
        by_language: dict[str, list[str]] = {}
        for text in original:
            by_language.setdefault(text["language"], []).append(text["text"])
        if len(by_language) != len(original):
            element["description"] = [
                {"language": lang, "text": "\n\n".join(parts)}
                for lang, parts in by_language.items()
            ]
            changed += 1
    if changed != 148:
        raise ValueError("Check connector descriptions against 02062")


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
    excluded = _definitions(env, sha)
    if sha == CONNECTORS:
        _connector_descriptions(env)
    if sha in OMIT:
        cds = env["conceptDescriptions"]
        (invalid,) = [cd for cd in cds if cd["id"] == OMIT[sha]]
        if not verify_model({"conceptDescriptions": [invalid]}, version):
            raise ValueError("Recheck this source with the current verifier")
        cds.remove(invalid)
        excluded.append(invalid["id"])
    if sha == MAINTENANCE:
        # The PDF and the property both say Double. The source definition
        # assigns model-type labels to this measurement. Do not recode it.
        cds = env["conceptDescriptions"]
        (conflict,) = [cd for cd in cds if cd["id"] == DEVIATION]
        cds.remove(conflict)
        excluded.append(DEVIATION)
    if sha in COORDINATES:
        excluded = _axis_names(env, COORDINATES[sha])
    if sha == PRODUCT_CHANGE:
        # Distinct fixed groups with different semantics. The first is not
        # a repeating __0__ placeholder for the second.
        for _, item in nodes(env["submodels"]):
            if item.get("idShort") in {"PhysicalAddress__0__", "PhysicalAddress__1__"}:
                item["idShort"] = item["idShort"].replace("__", "")
    errors = verify_model(env, "3.1")
    if sha == IEC_STRUCTURE:
        # Eight self-managed entities deliberately have no example identity.
        # The supplier must supply one on each instance (AASd-014).
        if len(errors) != 8 or not all(
            err["message"].startswith("Constraint AASd-014:") for err in errors
        ):
            raise ValueError("Recheck self-managed entities in the IEC structure")
    elif errors:
        raise ValueError(f"Review the source for {original['name']}: {errors[:1]}")
    if version != "3.1":
        raise ValueError(
            f"Review the source for {original['name']} before installation"
        )
    return env, excluded
