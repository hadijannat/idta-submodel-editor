"""Restrictions on field, operand and branch combinations inside a request."""

import pytest

from app.services.studio.requirements import validate_requirements
from app.services.studio.safety import StudioError

from .test_studio_requirements import guide, request_v2, rule


@pytest.mark.parametrize(
    ("code", "bad"),
    [
        ("02006", rule("MarkingFile")),
        ("02006", rule("Markings[0].MarkingFile")),
        ("02006", rule("SerialNumber", "between", "1", "2")),
        ("02006", rule("SerialNumber", "equals", "a", "b")),
        ("02006", rule("SerialNumber", "equals", False)),
        ("02006", rule("SerialNumber", "oneOf", "a", "a")),
        ("02006", rule("SerialNumber", "equals", " \ufeff ")),
        ("02006", rule("SerialNumber", "present", "unused")),
        ("02006", rule("ManufacturerName", "languages", "En-us")),
        ("02006", rule("CompanyLogo", "mediaTypes", "image/*")),
        ("02006", rule("CompanyLogo", "mediaTypes", "image/png; q=1")),
        ("02006", rule("CompanyLogo", "script", "alert(1)")),
        ("02006", rule("DateOfManufacture", "equals", "March")),
        ("02066", rule("ActualPersonnelWorkTime.key", "equals", "AUPT")),
        (
            "02010@1.0.3",
            rule("ServiceRequestNotification.Priority", "oneOf", "High", "Urgent"),
        ),
        (
            "02011@1.1.4",
            rule("EntryNode.Node.BulkCount", "between", "0", "18446744073709551616"),
        ),
        ("02011@1.1.4", rule("EntryNode.Node.BulkCount", "between", "10", "1")),
        ("02011@1.1.4", rule("EntryNode.Node.BulkCount", "between", "0", "Infinity")),
        ("02011@1.1.4", rule("EntryNode.Node.BulkCount", "between", "0", "1.5")),
        ("02021@1.0.3", rule("TransformationMechanism.RackDrive.MovingPart")),
        (
            "02076@1.0.3",
            rule(
                "flexibilitySpace_operationalPotential.storages[].energyLoss",
                "between",
                "1",
                "101",
            ),
        ),
    ],
)
def test_bad_rules_are_located_and_rejected(code, bad):
    with pytest.raises(StudioError, match="rule 1"):
        validate_requirements(request_v2(guide(code, bad)))


def test_contradictory_requirements():
    prefix = "InterfaceTemplateForHTTP.EndpointMetadata.securityDefinitions.combo_sc."
    terms = guide("02017@1.0.1", rule(prefix + "oneOf"), rule(prefix + "allOf[]"))
    with pytest.raises(StudioError, match="mutually exclusive"):
        validate_requirements(request_v2(terms))
    with pytest.raises(StudioError, match="embedded"):
        validate_requirements(
            request_v2(
                guide("02006", rule("CompanyLogo", "https")), require=["embedded"]
            )
        )


@pytest.mark.parametrize(
    ("left", "right"),
    [("any", "any"), ("every", "any"), ("any", "every"), ("every", "every")],
)
def test_alternative_scope_is_local_to_each_matching_submodel(left, right):
    prefix = "ProductData.SemiFinishedProductSpecification."
    first = rule(prefix + "Tube.WallThickness", scope=left)
    second = rule(prefix + "RectangularTube", scope=right)
    with pytest.raises(StudioError, match="mutually exclusive"):
        validate_requirements(request_v2(guide("02032@1.0.1", first, second)))
    second["severity"] = "recommended"
    validate_requirements(request_v2(guide("02032@1.0.1", first, second)))
    # A repeated parent can use a different branch in two separate rows.
    prefix = "BatteryMaterials[].BatteryMaterialLocation."
    terms = guide(
        "02035-6@1.0.2",
        rule(prefix + "ComponentName", scope=left),
        rule(prefix + "ComponentId", scope=right),
    )
    if left == right == "any":
        validate_requirements(request_v2(terms))
    else:
        with pytest.raises(StudioError, match="mutually exclusive"):
            validate_requirements(request_v2(terms))


@pytest.mark.parametrize(
    ("code", "bad"),
    [
        ("02067@1.0.2", rule("calendar", "mediaTypes", "image/png")),
        ("02075@1.0.2", rule("AutomationMLData", "mediaTypes", "image/png")),
        (
            "02017@1.2.2",
            rule(
                "InterfaceTemplateForCAN.InteractionMetadata.properties.property_name.forms.href",
                "equals",
                "bad",
            ),
        ),
        (
            "02076@1.0.3",
            rule(
                "flexibilitySpace_operationalPotential.flexibleLoads[].regenerationDuration",
                "between",
                "-0.1",
                "1",
            ),
        ),
        (
            "02066",
            rule(
                "ActualPersonnelWorkTime.currentValue", "equals", "PT0.1234567890123S"
            ),
        ),
        (
            "02006",
            rule(
                "ManufacturerName",
                "languages",
                *[f"e{letter}" for letter in "abcdefghijklm"],
            ),
        ),
    ],
)
def test_source_restrictions_and_language_limit_apply_to_operands(code, bad):
    with pytest.raises(StudioError, match="rule 1"):
        validate_requirements(request_v2(guide(code, bad)))


def test_twelve_languages_and_source_specific_values_are_supported():
    validate_requirements(
        request_v2(
            guide(
                "02006",
                rule(
                    "ManufacturerName",
                    "languages",
                    *[f"e{letter}" for letter in "abcdefghijkl"],
                ),
            ),
            guide("02067@1.0.2", rule("calendar", "mediaTypes", "text/calendar")),
            guide(
                "02075@1.0.2", rule("AutomationMLData", "mediaTypes", "application/xml")
            ),
            guide(
                "02017@1.2.2",
                rule(
                    "InterfaceTemplateForCAN.InteractionMetadata.properties.property_name.forms.href",
                    "equals",
                    "0x2a",
                ),
            ),
            guide(
                "02076@1.0.3",
                rule(
                    "flexibilitySpace_operationalPotential.flexibleLoads[].regenerationDuration",
                    "between",
                    "0",
                    "1",
                ),
            ),
            guide(
                "02066",
                rule(
                    "ActualPersonnelWorkTime.currentValue",
                    "equals",
                    "PT0.123456789012S",
                ),
            ),
        )
    )


@pytest.mark.parametrize(
    "direct",
    ["canv_offset", "canv_length", "canv_valueOffset", "canv_enumeratedValues"],
)
@pytest.mark.parametrize(
    "mapping", ["canv_payloadMapping", "canv_payloadMapping[].canv_offset"]
)
def test_direct_can_signals_and_payload_mapping_are_exclusive(direct, mapping):
    prefix = (
        "InterfaceTemplateForCAN.InteractionMetadata.properties.property_name.forms."
    )
    for left, right in [
        ("every", "every"),
        ("any", "every"),
        ("every", "any"),
        ("any", "any"),
    ]:
        profile = request_v2(
            guide(
                "02017@1.2.2",
                rule(prefix + direct, scope=left),
                rule(prefix + mapping, scope=right),
            )
        )
        if left == right == "any":
            validate_requirements(profile)
        else:
            with pytest.raises(StudioError, match="mutually exclusive"):
                validate_requirements(profile)


def test_direct_can_signals_can_be_required_together():
    prefix = (
        "InterfaceTemplateForCAN.InteractionMetadata.properties.property_name.forms."
    )
    validate_requirements(
        request_v2(
            guide(
                "02017@1.2.2",
                rule(prefix + "canv_offset"),
                rule(prefix + "canv_length"),
            )
        )
    )


def test_discriminator_and_required_calendar_names():
    prefix = "CapabilitySet.CapabilityContainer.CapabilityRelations.ConstraintSet.PropertyConstraintContainer."
    branch = rule(prefix + "BasicConstraint")
    tag = rule(prefix + "ConstraintType", "equals", "OCLConstraint")
    for pair in [(branch, tag), (tag, branch)]:
        with pytest.raises(StudioError, match="constraint type"):
            validate_requirements(request_v2(guide("02020@1.0.3", *pair)))
    validate_requirements(
        request_v2(guide("02020@1.0.3", branch, {**tag, "values": ["BasicConstraint"]}))
    )
    validate_requirements(
        request_v2(
            guide("02020@1.0.3", {**branch, "scope": "any"}, {**tag, "scope": "any"})
        )
    )
    field = "specificationExtensionVariables[].variableName"
    calendar = rule(field, "equals", "X_BREAK")
    with pytest.raises(StudioError, match="calendar"):
        validate_requirements(request_v2(guide("02067@1.0.2", calendar)))
    validate_requirements(
        request_v2(guide("02067@1.0.2", {**calendar, "scope": "any"}))
    )
    validate_requirements(
        request_v2(
            guide(
                "02067@1.0.2",
                rule(field, "oneOf", "X_BREAK", "X_PRODUCTION_DAY", "X_MAINTENANCE"),
            )
        )
    )


def test_buyer_cannot_require_unavailable_or_incompatible_original_definitions():
    with pytest.raises(StudioError, match="omitted"):
        validate_requirements(request_v2(guide("02026@1.0.3"), require=["definitions"]))
    with pytest.raises(StudioError, match="conflicting"):
        validate_requirements(
            request_v2(guide("02003"), guide("02036@1.0.1"), require=["definitions"])
        )
    with pytest.raises(StudioError, match="conflicting"):
        validate_requirements(
            request_v2(guide("02036@1.0.1"), require=["definitions", "technical"])
        )
    with pytest.raises(StudioError, match="conflicting"):
        validate_requirements(
            request_v2(guide("02035-2@1.0.2"), require=["definitions", "handover"])
        )
    validate_requirements(request_v2(guide("02036@1.0.1"), require=["definitions"]))
    validate_requirements(request_v2(guide("02026@1.0.3"), guide("02036@1.0.1")))


def test_required_nameplate_link_cannot_be_replaced_by_an_insecure_url():
    field = "UniqueProductIdentifier"
    with pytest.raises(StudioError, match="HTTPS"):
        validate_requirements(
            request_v2(
                guide("02006", rule(field, "equals", "http://example.test/")),
                require=["link"],
            )
        )
    validate_requirements(
        request_v2(
            guide(
                "02006",
                rule(field, "oneOf", "http://example.test/", "https://example.test/"),
            ),
            require=["link"],
        )
    )
