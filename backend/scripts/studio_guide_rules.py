"""Reviewed release-specific rules for the offline plan compiler."""

from __future__ import annotations

import re
from copy import deepcopy

INTERFACES_10 = "f1fdfe4c253512a8a5169b5acd2774c52890b614a3e24c697934937e5915e0dc"
INTERFACES_11 = "282fc373e73403ebed52327d83ac7cee4e0a50be0b975b15d6a117af5ddec0c8"
INTERFACES_12 = "107d01ba4f51618fdb42261575c1e18749e700cd2e58bde0b69abf7a0485435d"
INTERFACES = {INTERFACES_10, INTERFACES_11, INTERFACES_12}
PRODUCTION_CALENDAR = "70cf59164203bdc498899519f0af11426bb3f272034c84f558cb90f987cdb0cd"
PLANT_DATA = "3cfe142666a63fcd9e39c4adeab9a259ac9ceef5459a922656ffd95e86948e33"
FLEXIBILITY = "95dbc0c66574dcbb6443b4256ec9eb661a4819b7394f5d80b9b2e86b7ad30d1a"
END_OF_LIFE = "db4048fefb5110b6e17a489dcadc7aa2fb2d026e752ddd120baca555a482953b"
SIF = "6908dfb522077d77d45f51606fd34f76ef1d5fe63ffbda083438d1b662794177"
SIS_DEVICE = "c9cc2b9b1721f4b299166314b6a28cd6a4efb74275671f8419be72d3a1feb5e3"


def property_rules(plan: dict, source: dict, info: dict, sha: str) -> None:
    name = source.get("idShort")
    if interval := info.get("SMT/AllowedRange"):
        if (
            sha == INTERFACES_12
            and name == "href"
            and interval == "[0x00000000 , 0x1fffffff]"
        ):
            # 02017 v1.2 Annex E.2.3.1. The published href example omits the scheme.
            plan["canIdentifier"] = True
        elif sha == FLEXIBILITY and interval == "ZeroToInf":
            plan["nonNegative"] = True
        else:
            bounds = re.fullmatch(r"\[\s*([0-9]+)\s*,\s*([0-9]+)\s*\]", interval)
            allowed = {"xs:decimal"}
            if sha in (INTERFACES_12, FLEXIBILITY):
                allowed.update(("xs:nonNegativeInteger", "xs:unsignedShort"))
            if not bounds or source["valueType"] not in allowed:
                raise ValueError(f"Check the allowed range for {name}")
            low, high = map(int, bounds.groups())
            if not low <= high <= 2**53 - 1:
                raise ValueError(f"Check the interval endpoints for {name}")
            plan["bounds"] = [low, high]
    if options := info.get("SMT/AllowedValue"):
        if sha == END_OF_LIFE:
            if not (options.startswith("(") and options.endswith(")")):
                raise ValueError(f"Review alternatives for {name}")
            options = options[1:-1]
        plan["choices"] = [s.strip() for s in re.split(r"[;|]", options) if s.strip()]
    if (
        sha in (SIF, SIS_DEVICE)
        and (options := info.get("enumeration"))
        and "," in options
    ):
        plan["choices"] = [s.strip() for s in options.split(",") if s.strip()]
    if sha in INTERFACES and (options := info.get("Enumeration")):
        # The BACnet labels differ across the two releases. Keep them advisory.
        plan["suggestions"] = [s.strip() for s in options.split(",") if s.strip()]


def interface_source(source: dict, sha: str) -> dict:
    # Each new instance uses Table 2 protocol IDs. 1.1.2 incorrectly labels
    # both BACnet and OPC UA with the MQTT identifier in the source JSON.
    name = source.get("idShort")
    if sha == INTERFACES_11 and name in (
        "InterfaceTemplateForOPCUA",
        "InterfaceTemplateForBacnet",
    ):
        refs = deepcopy(source["supplementalSemanticIds"])
        key = refs[0]["keys"][0]
        if key["value"] != "http://www.w3.org/2011/mqtt":
            raise ValueError("Check the 1.1 protocol identifiers")
        key["value"] = (
            "http://opcfoundation.org/UA/WoT-Binding/"
            if name.endswith("OPCUA")
            else "http://www.w3.org/2022/bacnet"
        )
        return {**source, "supplementalSemanticIds": refs}
    if (
        sha == INTERFACES_12
        and name == "enum"
        and source.get("typeValueListElement") == "Property"
    ):
        # The AID 1.2 PDF describes these as lists of string Properties.
        return {**source, "valueTypeListElement": "xs:string"}
    if name in ("oneOf", "allOf") and source["modelType"] == "SubmodelElementList":
        # 1.0 Table 25 uses a list of Ref. Later releases specify the
        # semanticId of each reference in section 2.27.9.
        spec = {**source, "typeValueListElement": "ReferenceElement"}
        if sha == INTERFACES_10:
            spec.pop("semanticIdListElement", None)
        else:
            spec["semanticIdListElement"] = {
                "type": "ExternalReference",
                "keys": [
                    {
                        "type": "GlobalReference",
                        "value": "https://www.w3.org/2019/wot/td#definesSecurityScheme",
                    }
                ],
            }
        return spec
    return source


def interface_rules(plan: dict, source: dict) -> None:
    name = source.get("idShort", "")
    children = {
        c["element"]["idShort"]: c
        for c in plan.get("children", [])
        if "idShort" in c["element"]
    }
    if source["modelType"] == "Submodel":
        # Table 2 requires one or more interfaces, not every protocol.
        plan["requireAny"] = list(children)
        plan["protocols"] = True
        for key, child in children.items():
            if not key.startswith("InterfaceTemplateFor") or not child["element"].get(
                "supplementalSemanticIds"
            ):
                raise ValueError(f"Check protocol template {key}")
            child["minimum"] = 0
            child["protocol"] = True
    elif name == "forms" and "canv_payloadMapping" in children:
        # 02017 v1.2 Table 40, direct offsets and object mapping are alternatives.
        plan["canForm"] = True
    elif name == "securityDefinitions":
        if not children or any(not k.endswith("_sc") for k in children):
            raise ValueError("Check the supplied security schemes")
        plan["requireAny"] = list(children)
        plan["schemes"] = True
        # The scheme kind is identified by its semantic reference. An interface
        # can supply several independently named configurations of one kind.
        for key, child in children.items():
            child.pop("maximum", None)
            child.update(stem=key + "_", digits=2)
    elif name.endswith("_sc") and "scheme" in children:
        scheme = next(e["value"] for e in source["value"] if e["idShort"] == "scheme")
        children["scheme"]["choices"] = [scheme]
        if name == "combo_sc":
            plan["requireAny"] = ["oneOf", "allOf"]
            plan["combination"] = True
            for key in plan["requireAny"]:
                children[key].update(minimum=0, exclusive="combination")
    elif (
        name in ("oneOf", "allOf", "security")
        and source["modelType"] == "SubmodelElementList"
    ):
        member = plan["children"][0]
        if member["element"]["modelType"] != "ReferenceElement":
            raise ValueError(f"Check the reference type in {name}")
        member["minimum"] = 1 if name == "security" else 2
        member["schemeReference"] = True


def multi_member_list(plan: dict, source: dict, sha: str) -> None:
    """Handle distinct anonymous members without copying any supplier examples."""
    members = plan["children"]
    if (
        sha == PRODUCTION_CALENDAR
        and source["idShort"] == "specificationExtensionVariables"
    ):
        # 02067 Tables 2 and 3. Names are mandatory, not example input values.
        names = [row["value"][0]["value"] for row in source["value"]]
        if names != ["X_BREAK", "X_PRODUCTION_DAY", "X_MAINTENANCE"]:
            raise ValueError("Recheck calendar extensions")
        for child in members:
            field = child["children"][0]
            if field["element"]["idShort"] != "variableName":
                raise ValueError("Recheck calendar extension names")
            field["element"].pop("description", None)
            field["suggestions"] = names
        if any(c != members[0] for c in members[1:]):
            raise ValueError("Recheck calendar extension fields")
        members[0]["minimum"] = len(names)
        plan["children"] = members[:1]
        plan["requiredNames"] = names
    elif (
        sha == PLANT_DATA
        and source["idShort"] == "AutomationMLAttributeAndInterfaceList"
    ):
        # 02075 Table 1 specifies 21 individually named attribute groups.
        # The order in the PDF is illustrative (orderRelevant = No).
        plan["element"]["orderRelevant"] = False
        keys = set()
        for child in members:
            prop, link = child["children"]
            key = prop["element"]["idShort"]
            if (
                link["element"]["idShort"] != "RelationBetweenPropertyAndAttribute"
                or key in keys
            ):
                raise ValueError("Recheck AutomationML list")
            keys.add(key)
            child.update(minimum=1, maximum=1, memberKey=key)
        if len(keys) != 21:
            raise ValueError("Recheck AutomationML attributes")
    else:
        raise ValueError(f"Check list prototypes for {source.get('idShort')}")
