"""Compile offline authoring plans from the exact published IDTA files.

From backend run python -m scripts.build_studio_guides /path/to/submodel-templates.
The upstream templates stay untouched. Only the installed plans are used at runtime.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
from pathlib import Path
from typing import NamedTuple

from app.services.studio import buyer_schema, releases, requirement_fields
from app.services.studio.models import catalogue, compact, semantic
from app.services.studio.published import CHILDREN, DIRECTORY, LIST
from app.services.studio.safety import digest
from scripts.build_studio_catalogue import OUTPUT, UPSTREAM, repository
from scripts.studio_guide_rules import (
    INTERFACES,
    PRODUCTION_CALENDAR,
    PLANT_DATA,
    interface_source,
    interface_rules,
    property_rules,
    multi_member_list,
)
from scripts.studio_guide_sources import MATERIALS, MTP, source_model

PICKS = Path(__file__).with_name("studio-guides.json")
CLIENT_PINS = PICKS.parents[2] / "frontend/src/studio/guidePins.json"
LIMITS = {
    "one": (1, 1),
    "zerotoone": (0, 1),
    "onetomany": (1, None),
    "zerotomany": (0, None),
    "three": (3, 3),
    "twotomany": (2, None),
}
CARDINALITY = ("SMT/Cardinality", "SMT/SMT/Cardinality", "Cardinality", "Multiplicity")
SUPPORTED = {
    *CHILDREN,
    "Property",
    "MultiLanguageProperty",
    "Range",
    "File",
    "Blob",
    "ReferenceElement",
    "RelationshipElement",
    "Capability",
    "BasicEventElement",
}


CAPABILITY = "84ef928e8ee51e969c28b2a7b05c418e60e90cf12f8263f0ea69f03e7427432f"
DRIVE_SIZING = "903160ab6fe51ace78210c866f5c650e9f8c430dfa2debebcad1e8921a1f80fb"


def _capability_rules(source: dict, plan: dict) -> None:
    """IDTA 02020 v1.0, Tables 8–12 and 18–21, including the three SM constraints."""
    children = {
        c["element"]["idShort"]: c
        for c in plan.get("children", [])
        if "idShort" in c["element"]
    }
    name = source.get("idShort")
    if name == "Capability":
        plan["roles"] = [
            {"type": q["type"], "semanticId": q["semanticId"]}
            for q in source["qualifiers"]
            if q["type"] in ("Required", "Offered", "NotAssigned")
        ]
        if len(plan["roles"]) != 3:
            raise ValueError("Check published role qualifiers")
    if name == "ConstraintSet":
        plan["requireAny"] = [
            "PropertyConstraintContainer",
            "TransitionConstraintContainer",
        ]
    if name in ("PropertyContainer", "PropertyConstraintContainer"):
        variants = (
            [
                "PropertyRange",
                "PropertyProperty",
                "PropertyMultiLanguageProperty",
                "PropertySubmodelList",
            ]
            if name == "PropertyContainer"
            else [
                "BasicConstraint",
                "CustomConstraint",
                "OCLConstraint",
                "OperationConstraint",
            ]
        )
        plan["requireAny"] = variants
        for key in variants:
            child = children[key]
            child.update(minimum=0, maximum=1, exclusive=name)
            child.pop("stem", None)
            child.pop("digits", None)
        if name == "PropertyConstraintContainer":
            plan["discriminator"] = "ConstraintType"
            tag = children["ConstraintType"]
            if set(tag.pop("suggestions")) != set(variants):
                raise ValueError("Recheck constraint choices")
            tag["choices"] = variants


def compile_field(
    source: dict, choices: dict[str, list], *, in_list: bool = False, sha: str = ""
) -> dict:
    if sha in INTERFACES:
        source = interface_source(source, sha)
    kind = source["modelType"]
    if kind not in SUPPORTED:
        raise ValueError(f"No authoring control for {kind}")
    info = {q["type"]: q.get("value", "") for q in source.get("qualifiers", [])}
    rule = next((info[k].strip().lower() for k in CARDINALITY if k in info), "")
    minimum, maximum = LIMITS[rule] if rule else (0, 1)
    if in_list:
        # A prototype describes each row. Its presence does not cap the list at one.
        maximum = None
    plan = {"minimum": minimum}
    if maximum is not None:
        plan["maximum"] = maximum
    name = source.get("idShort", "")
    if not in_list and (maximum != 1 or re.search(r"__0+__$", name)):
        match = re.search(r"__(0+)__$", name)
        plan["stem"] = name[: match.start()] if match else name + "_"
        plan["digits"] = len(match[1]) if match else 2
    if info.get("AllowedIdShort") == r"Policy[\d]{2,3}" and name == "Policy":
        plan.update(stem="Policy", digits=2, numbered=True, maximum=999)
    if exclusive := info.get("SMT/EitherOr"):
        if re.fullmatch(r"[a-zA-Z0-9]+", exclusive):
            plan["exclusive"] = exclusive
    if level := info.get("RequiredAtDQL"):
        plan["qualityLevel"] = level
    if sha == PLANT_DATA and name == "AutomationMLVersion":
        # AR AMLinAAS V1.0 section 3.2 and the 02075 element description.
        plan["choices"] = ["1", "2"]
    if sha == PLANT_DATA and name == "AutomationMLData":
        plan["plantFile"] = True
    if sha == PRODUCTION_CALENDAR and kind == "File" and name == "calendar":
        # 02067 Table 1 specifies text/calendar only when the file is populated.
        plan["requiredMedia"] = "text/calendar"
    if kind == "Blob" and source.get("contentType"):
        plan["mediaHint"] = source["contentType"]
    if kind == "Property":
        property_rules(plan, source, info, sha)
        if (suggestions := info.get("FormChoices")) and (
            "PresetIdShort" in info
            or name
            in {
                "ArcheType",
                "Disabled",
                "Direction",
                "ConstraintType",
                "ControllerType",
            }
        ):
            plan["suggestions"] = [
                s.strip() for s in suggestions.split(";") if s.strip()
            ]
        if (
            semantic(source)
            == "https://admin-shell.io/idta/PowerDriveTrainSizing/RackMovingPart/1/0"
        ):
            # The PDF and JSON require a long but provide two text values. No
            # published numeric mapping exists, so never guess one.
            if (
                sha != DRIVE_SIZING
                or source.get("valueType") != "xs:long"
                or minimum
                or {p["value"] for p in choices[semantic(source)]} != {"Pinion", "Rack"}
            ):
                raise ValueError("Recheck the MovingPart source conflict")
            plan["unavailable"] = True
            # The JSON names RackMovingPart. Section 2.3.3.9 prints MovingPart.
            # Both identify the unresolved field under the same rack drive.
            plan["matchConcepts"] = [
                semantic(source),
                "https://admin-shell.io/idta/PowerDriveTrainSizing/MovingPart/1/0",
            ]
        elif (
            semantic(source)
            == "https://admin-shell.io/idta/PredictiveMaintenance/ModelType/1/0"
        ):
            plan["suggestions"] = ["physical", "data-driven", "hybrid"]
        elif pairs := choices.get(semantic(source)):
            options = [p["value"] for p in pairs]
            if not plan.get("choices"):
                plan["choices"] = options
            if len(set(options)) == len(options):
                plan["valuePairs"] = pairs
    if hint := info.get("SMT/ExampleValue") or info.get("ExampleValue"):
        plan["example"] = hint
    if unit := info.get("unit"):
        plan["unit"] = unit

    # Only declarative attributes belong in a new product. In particular valueId,
    # examples, default values, min/max, media types and form qualifiers do not.
    element = {
        key: source[key]
        for key in (
            "modelType",
            "idShort",
            "category",
            "displayName",
            "description",
            "semanticId",
            "supplementalSemanticIds",
            "valueType",
            "administration",
            "entityType",
            "typeValueListElement",
            "valueTypeListElement",
            "orderRelevant",
            "semanticIdListElement",
        )
        if key in source
    }
    if in_list:
        element.pop("idShort", None)
    if kind == "Submodel":
        element["kind"] = "Instance"
        if name.endswith("__00__"):
            element["idShort"] = name.removesuffix("__00__") + "01"
    plan["element"] = element
    if kind in CHILDREN:
        items = source.get(CHILDREN[kind], [])
        if kind == LIST and not items:
            # Empty lists can declare a fully typed member without an example.
            member = {"modelType": source["typeValueListElement"]}
            if (
                sha == CAPABILITY
                and member["modelType"] == "SubmodelElement"
                and name == "PropertySubmodelList"
            ):
                # IDTA 02020 Table 12. A flat instance specialises the abstract
                # element type to one homogeneous set of capability properties.
                plan["itemTypes"] = ["Property", "Range", "MultiLanguageProperty"]
                element.update(
                    typeValueListElement="Property", valueTypeListElement="xs:string"
                )
                member = {"modelType": "Property", "valueType": "xs:string"}
            elif member["modelType"] in ("Property", "Range"):
                member["valueType"] = source["valueTypeListElement"]
            if "semanticIdListElement" in source:
                member["semanticId"] = source["semanticIdListElement"]
            items = [member]
        plan["children"] = [
            compile_field(item, choices, in_list=kind == LIST, sha=sha)
            for item in items
        ]
        if kind == LIST and len(items) != 1:
            multi_member_list(plan, source, sha)
        if plan.get("itemTypes"):
            plan["children"][0]["minimum"] = 1
    if sha == DRIVE_SIZING and name in ("RackDrive", "TransformationMechanism"):
        # Follow a renamed group only inside its own published parent.
        plan["matchConcepts"] = [semantic(source)]
    if sha == CAPABILITY:
        _capability_rules(source, plan)
    if sha in INTERFACES:
        interface_rules(plan, source)
    return plan


def build(files: dict[str, bytes]) -> dict[str, bytes]:
    library = json.loads(OUTPUT.read_bytes())
    if library["commit"] != UPSTREAM:
        raise ValueError("Rebuild the Studio catalogue first")
    picks = json.loads(PICKS.read_bytes())
    result = {}
    manifest = {}
    for entry in library["entries"]:
        if entry["status"] != "published":
            continue
        release = entry["releases"][0]
        key = entry["number"] + "@" + release["version"]
        codes = [key, key + "~pea"] if key == "02001@1.0.3" else [key]
        for code in codes:
            if code not in picks:
                continue
            pick = picks[code]
            if code in manifest:
                raise ValueError(f"Ambiguous guide key {code}")
            original = next(f for f in release["files"] if f["name"] == pick["file"])
            path = release["path"] + "/" + original["name"]
            data = files[path]
            environment, excluded = source_model(original, data)
            if excluded and not pick.get("notes"):
                raise ValueError("Explain omitted definitions in the guide")
            candidates = [
                m for m in environment["submodels"] if m.get("kind") == "Template"
            ]
            expected = release["checks"]
            if original["sha256"] == MTP:
                if len(candidates) != 2:
                    raise ValueError("Check both MTP templates")
                if code.endswith("~pea"):
                    expected = {
                        "idShort": "ProcessEquipmentAssembly",
                        "semanticId": "https://admin-shell.io/vdi/2658/1/0/PEASubmodel",
                    }
                candidates = [
                    m for m in candidates if m["idShort"] == expected["idShort"]
                ]
            (source,) = candidates
            if (
                source.get("kind") != "Template"
                or not semantic(source)
                or semantic(source) != expected["semanticId"]
                or source["idShort"] != expected["idShort"]
            ):
                raise ValueError(f"Check the model and release identity for {path}")
            choices = {
                cd["id"]: pairs
                for cd in environment.get("conceptDescriptions", [])
                for data in cd.get("embeddedDataSpecifications", [])
                if (
                    pairs := data["dataSpecificationContent"]
                    .get("valueList", {})
                    .get("valueReferencePairs")
                )
            }
            plan = compact(
                {
                    "root": compile_field(source, choices, sha=original["sha256"]),
                    "conceptDescriptions": environment.get("conceptDescriptions", []),
                }
            )
            buf = io.BytesIO()
            with gzip.GzipFile(
                fileobj=buf, mode="wb", mtime=0, compresslevel=9
            ) as stream:
                stream.write(plan)
            result[code + ".json.gz"] = buf.getvalue()
            manifest[code] = {
                "key": code,
                "number": entry["number"],
                "version": release["version"],
                **({"omittedDefinitions": excluded} if excluded else {}),
                **({"embeddedModel": True} if original["sha256"] == MATERIALS else {}),
                **({"notes": pick["notes"]} if pick.get("notes") else {}),
                "title": pick["titles"][0],
                "titleDe": pick["titles"][1],
                "start": pick["start"],
                "source": path,
                "pdf": release["pdf"],
                "commit": UPSTREAM,
                "sha256": original["sha256"],
                "planSha256": digest(plan),
                "semanticId": semantic(source),
                "reference": source["semanticId"],
                "templateId": source.get("administration", {}).get("templateId"),
                "sourceId": source["id"],
            }
    if set(manifest) != set(picks):
        raise ValueError(f"Missing current releases: {set(picks) - set(manifest)}")
    result["index.json"] = (
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    ).encode()
    return result


def buyer_contract() -> dict:
    """Project the server file schema into the bundled client, without a runtime fetch."""
    v1 = buyer_schema.BuyerV1.model_json_schema()["properties"]
    schema = buyer_schema.BuyerV2.model_json_schema()
    properties, definitions = schema["properties"], schema["$defs"]
    rules = definitions["GuideTerms"]["properties"]["rules"]
    mapping = rules["items"]["discriminator"]["mapping"]
    operators = {}
    for operator, ref in mapping.items():
        values = definitions[ref.rsplit("/", 1)[-1]]["properties"]["values"]
        operators[operator] = {
            "min": values.get("minItems", 0),
            "max": values["maxItems"],
        }
    operands = definitions["ChoiceRule"]["properties"]
    return {
        "legacyVersion": v1["schemaVersion"]["const"],
        "schemaVersion": properties["schemaVersion"]["const"],
        "requestBytes": buyer_schema.MAX_REQUEST,
        "maxGuides": properties["guides"]["maxItems"],
        "maxRules": buyer_schema.MAX_RULES,
        "maxName": properties["name"]["maxLength"],
        "maxVersion": properties["version"]["maxLength"],
        "maxLanguages": properties["languages"]["maxItems"],
        "languagePattern": f"^{buyer_schema.LANGUAGE}$",
        "maxNote": operands["note"]["maxLength"],
        "maxValue": operands["values"]["items"]["maxLength"],
        "operators": operators,
    }


class ClientFiles(NamedTuple):
    contract: str
    pins: str
    support: str


def compile_client(
    registry: dict, outputs: dict[str, bytes] | None = None
) -> ClientFiles:
    """Refuse drift before writing any generated frontend or backend files."""
    quick = catalogue()
    selected = releases.select(releases.CURRENT, quick, registry)
    if (
        quick.keys() & registry.keys()
        or selected.keys() != quick.keys() | registry.keys()
    ):
        raise releases.ReleaseMismatch(
            "Add new guides to a new client release before compiling them."
        )
    quick_sources = {
        key: {"version": entry["version"], "sha256": entry["sha256"]}
        for key, entry in selected.items()
        if key in quick
    }
    # Hash the actual field catalogue returned to buyers, including choices,
    # operators and ordering. The source template hash alone cannot detect
    # a different projection generated from the same template.
    fields = {}
    guides = {}
    for key, entry in selected.items():
        if outputs is not None and key in registry:
            raw = gzip.decompress(outputs[key + ".json.gz"])
            if digest(raw) != entry["planSha256"]:
                raise releases.ReleaseMismatch("Staged plan differs from its index.")
            page = requirement_fields.fields_for_root(
                key, entry, json.loads(raw)["root"]
            )
        else:
            page = requirement_fields.field_catalogue(key, entry)
        fields[key] = digest(compact(page.model_dump()))
        # Derive the report and its pin from this exact projection. Keep
        # only the digest and the summary when moving to the next guide.
        guides[key] = {
            "release": entry["version"],
            "fieldsSha256": fields[key],
            **requirement_fields.field_support(page),
        }
    contract = {
        "version": releases.CURRENT,
        "quickStarts": quick_sources,
        "buyerReleases": dict(releases.pins(releases.CURRENT)),
        "buyerFields": fields,
        "buyer": buyer_contract(),
    }
    pins = {k: v["planSha256"] for k, v in selected.items() if k in registry}
    report = {"version": releases.CURRENT, "guides": guides}
    return ClientFiles(
        json.dumps(contract, indent=2) + "\n",
        json.dumps(pins, indent=2) + "\n",
        json.dumps(report, indent=2) + "\n",
    )


def client_contract(
    registry: dict, outputs: dict[str, bytes] | None = None
) -> tuple[str, str]:
    """Keep the original contract and pin interface for release checks."""
    files = compile_client(registry, outputs)
    return files.contract, files.pins


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    files = repository(args.checkout)
    outputs = build(files)
    # A cached client must not open a saved product with a different rule set.
    registry = json.loads(outputs["index.json"])
    contract_path = CLIENT_PINS.with_name("clientRelease.json")
    contract, pins, support = compile_client(registry, outputs)
    support_path = CLIENT_PINS.with_name("buyerFieldSupport.json")
    # Only an exact, reviewed source can lead from a rejected package to a
    # separate blank guide. The reader still refuses to rewrite that package.
    embedded_path = CLIENT_PINS.with_name("embeddedSources.json")
    embedded = (
        json.dumps(
            [
                {"key": k, "bytes": len(files[v["source"]]), "sha256": v["sha256"]}
                for k, v in registry.items()
                if v.get("embeddedModel")
            ],
            indent=2,
        )
        + "\n"
    )
    if args.check:
        if contract_path.read_text() != contract:
            raise SystemExit(
                "The client version, quick starts or buyer fields differ from the release."
            )
        if support_path.read_text() != support:
            raise SystemExit(
                "The buyer field support report differs from the compiled fields."
            )
        if embedded_path.read_text() != embedded:
            raise SystemExit(
                "The embedded source pins differ from the selected releases."
            )
        if CLIENT_PINS.read_text() != pins:
            raise SystemExit("The client guide pins differ from the installed plans.")
        installed = {f.name for f in DIRECTORY.iterdir() if f.is_file()}
        if set(outputs) != installed:
            raise SystemExit("Installed guides differ from the selected releases.")
        for name, data in outputs.items():
            previous = (DIRECTORY / name).read_bytes()
            # zlib releases may use different but equivalent compression.
            if name.endswith(".gz"):
                data, previous = gzip.decompress(data), gzip.decompress(previous)
            if data != previous:
                raise SystemExit(f"Guide differs from the pinned source: {name}")
    else:
        contract_path.write_text(contract)
        support_path.write_text(support)
        embedded_path.write_text(embedded)
        CLIENT_PINS.write_text(pins)
        DIRECTORY.mkdir(exist_ok=True)
        for name, data in outputs.items():
            (DIRECTORY / name).write_bytes(data)
    print(f"{len(outputs) - 1} published guides from {UPSTREAM}")


if __name__ == "__main__":
    main()
