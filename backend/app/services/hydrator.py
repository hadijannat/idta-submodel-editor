# Copyright (c) 2024-2025 Hadi Jannatabadi <h.jannatabadi@iat.rwth-aachen.de>
# SPDX-License-Identifier: MPL-2.0
"""
Hydrator Service for UI-to-AAS reconstitution.

Merges user-provided form values into complete AAS structures while
preserving all metadata (Qualifiers, EmbeddedDataSpecifications) that
the UI didn't render.
"""

import base64
import copy
import hashlib
import json
import logging
import re
import uuid
from collections.abc import MutableSet, Sequence
from decimal import Decimal
from importlib import import_module
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

from basyx.aas import model
from basyx.aas.adapter import aasx
from basyx.aas.adapter import json as aas_json

from app.config import get_settings
from app.services.classic_alternatives import (
    omit_cleared_list,
    original_choices,
    remove_unreferenced,
    select_instance_choices,
)
from app.services.classic_declarations import apply_declaration
from app.services.classic_files import (
    PackageFileError,
    check_package_files,
    local_parts,
    require_local_files,
)
from app.services.classic_json import check_json_output, check_json_package
from app.services.classic_mtp import apply_mtp_link, pending_mtp_link
from app.services.classic_mtp_package import MTP_PART
from app.services.classic_thumbnail import apply_thumbnail_review
from app.services.classic_uploads import add_attachments
from app.services.classic_value_codes import apply_value_id, disputed_values
from app.services.classic_xml import XmlExportError, check_xml_output
from app.services.instance_identity import apply_instance_identity
from app.services.instance_identity import requested as identity_requested
from app.services.list_items import list_sources
from app.services.occurrences import (
    additional_occurrences,
    is_repeatable,
    max_occurrences,
    occurrence_id_shorts,
)
from app.services.parser import ParserService
from app.services.pcf.activity_list import ensure_activity_list_in_submodel
from app.services.reference_fields import PRIMARY_SEMANTIC_REQUIRED
from app.services.submodel_elements import iterate_all_elements
from app.services.submodel_identity import (
    check_list_targets,
    first_shell,
    list_targets,
    primary_submodel,
    set_submodel_id,
)
from app.services.template_profiles import identify_template
from app.utils.aas_json_output import NormalizingAASXWriter, normalize_aas_json
from app.utils.aas_metadata_output import zero_metadata
from app.utils.aasx_reader import SafeAASXReader, specialize_text_list
from app.utils.aasx_writer import ConformantAASXWriter
from app.utils.concept_inventory import ConceptInventory
from app.utils.exact_numbers import exact_integer, exact_number

logger = logging.getLogger(__name__)

OutputKind = Literal["instance", "template"]


class _ExportAASXWriter(ConformantAASXWriter, NormalizingAASXWriter):
    """
    AASX writer for exported packages.

    Relationships preserve stored part names. The model omits empty JSON
    arrays and absent XML Blob values. Attached files remain byte-exact.
    """


# Qualifier types that instruct template authors and form tools: how often an
# element may occur, what a form shows for it, how its idShort may be chosen,
# which values are examples or defaults. They describe the template, not the
# asset, so they do not belong in a submodel instance. Compared
# case-insensitively; everything below "SMT/" counts as well.
_TEMPLATE_INSTRUCTION_QUALIFIER_TYPES = frozenset(
    name.lower()
    for name in (
        "Cardinality",
        "Multiplicity",
        "FormTitle",
        "FormInfo",
        "FormUrl",
        "FormTag",
        "FormChoices",
        "EditIdShort",
        "EditDescription",
        "PresetIdShort",
        "AllowedIdShort",
        "ExampleValue",
        "DefaultValue",
        "InitialValue",
        "Naming",
    )
)


def is_template_only_qualifier(qualifier: model.Qualifier) -> bool:
    """
    Whether a qualifier may only appear in a submodel template.

    That is the case for every qualifier of kind ``TemplateQualifier`` (AAS
    Part 1, constraints AASd-119 and AASd-129) and for the template-authoring
    qualifiers that some published templates carry without that kind.
    """
    if qualifier.kind == model.QualifierKind.TEMPLATE_QUALIFIER:
        return True
    qualifier_type = (qualifier.type or "").strip().lower()
    return (
        qualifier_type.startswith("smt/")
        or qualifier_type in _TEMPLATE_INSTRUCTION_QUALIFIER_TYPES
    )
_TIMEZONE_SUFFIX_RE = re.compile(r"(Z|[+-]\d{2}:\d{2})$")


def _strip_timezone_suffix(text: str) -> str:
    """Remove the optional XSD time zone suffix of a date or year."""
    return _TIMEZONE_SUFFIX_RE.sub("", text)


class HydratorService:
    """
    Service for hydrating AAS templates with form data.

    The hydration process:
    1. Load the original template AASX
    2. Walk the element tree and merge form values
    3. Preserve all metadata not rendered in the UI
    4. Turn the filled template into a submodel instance
    5. Return complete, valid AASX output

    Step 4 is skipped when the output kind is ``"template"``; the result is
    then the template itself with values filled in.
    """

    _code_source: model.DictObjectStore | None = None
    _cleared_lists: list[model.SubmodelElement] | None = None
    _disputed_codes: dict[tuple[str, str], set[str]] | None = None

    def hydrate_submodel(
        self,
        template_aasx_bytes: bytes,
        form_data: dict[str, Any],
        output_kind: OutputKind | None = None,
        *,
        write_json: bool = True,
        verify_json: bool = False,
    ) -> bytes:
        """
        Hydrate a submodel template with form data.

        Args:
            template_aasx_bytes: Original template AASX as bytes
            form_data: Form data with structure matching UI schema
            output_kind: ``"instance"`` or ``"template"``; defaults to the
                ``EXPORT_SUBMODEL_KIND`` setting
            write_json: Select JSON (default) or checked AAS 3.1 XML inside AASX.
            verify_json: Require independent AAS 3.1 JSON and package read-back.

        Returns:
            Hydrated AASX file as bytes
        """
        object_store, file_store = self.hydrate_to_stores(
            template_aasx_bytes, form_data, output_kind
        )
        return self.serialize_stores_to_aasx(
            object_store,
            file_store,
            write_json=write_json,
            verify_json=verify_json,
            template=(output_kind or getattr(get_settings(), "export_submodel_kind", "instance"))
            == "template",
        )

    def hydrate_to_stores(
        self,
        template_aasx_bytes: bytes,
        form_data: dict[str, Any],
        output_kind: OutputKind | None = None,
    ) -> tuple[
        model.DictObjectStore[model.Identifiable],
        aasx.DictSupplementaryFileContainer,
    ]:
        """Hydrate a template once and return the in-memory AAS stores."""
        objects, files, _ = self.hydrate_package(template_aasx_bytes, form_data, output_kind)
        return objects, files

    def hydrate_package(
        self,
        template_aasx_bytes: bytes,
        form_data: dict[str, Any],
        output_kind: OutputKind | None = None,
    ) -> tuple[
        model.DictObjectStore[model.Identifiable],
        aasx.DictSupplementaryFileContainer,
        model.Submodel,
    ]:
        """Keep the edited model available even if its new ID changes selection order."""
        object_store: model.DictObjectStore[model.Identifiable] = model.DictObjectStore()
        file_store = aasx.DictSupplementaryFileContainer()

        # Load the template
        with SafeAASXReader(BytesIO(template_aasx_bytes)) as reader:
            reader.read_into(object_store, file_store)
            if reader.incomplete:
                raise ValueError(
                    "The source contains unreadable elements, shortened names or "
                    "changed concept descriptions. "
                    "Repair the source before exporting."
                )
            if reader.text_proposals and (form_data.get("metadata") or {}).get(
                "acceptTextListsFor"
            ) != hashlib.sha256(template_aasx_bytes).hexdigest():
                raise ValueError(
                    "Review the proposed text type for the empty Property lists in this source."
                )
            inventory = ConceptInventory(reader.original_concepts, object_store)

        apply_thumbnail_review(
            object_store,
            file_store,
            template_aasx_bytes,
            (form_data.get("metadata") or {}).get("acceptThumbnailTypeFor"),
        )

        # Find the submodel
        aas_obj = first_shell(object_store)
        submodel = primary_submodel(object_store, aas_obj)
        if not submodel:
            raise ValueError("No Submodel found in template")

        logger.info(f"Hydrating submodel: {submodel.id_short}")
        template_submodel_id = submodel.id

        self._apply_pcf_trace(submodel, file_store, form_data.get("metadata"))
        ensure_activity_list_in_submodel(submodel, form_data)

        # Hydrate the submodel elements
        elements_data = form_data.get("elements", {})
        original_targets = list_targets(object_store, submodel)
        pending = pending_mtp_link(
            object_store, file_store, submodel, template_aasx_bytes, form_data
        )
        settings = get_settings()
        if output_kind is None:
            output_kind = getattr(settings, "export_submodel_kind", "instance")
        creating = output_kind != "template" and submodel.kind == model.ModellingKind.TEMPLATE
        choices = original_choices(submodel) if creating else {}
        # A service may be shared by concurrent requests. Keep this document's
        # dictionary on a private copy for all nested rows and occurrences.
        editor = copy.copy(self)
        editor._code_source = object_store
        editor._cleared_lists = [] if creating else None
        editor._disputed_codes = disputed_values(
            object_store, iterate_all_elements(submodel.submodel_element)
        )
        editor._hydrate_elements(submodel.submodel_element, elements_data)
        apply_mtp_link(pending)
        select_instance_choices(object_store, submodel, choices)
        check_list_targets(original_targets, object_store, submodel)

        metadata = form_data.get("metadata")
        if metadata and identity_requested(metadata):
            if output_kind == "template":
                raise ValueError("Explicit instance identities require instance export mode.")
            apply_instance_identity(object_store, submodel, metadata)

        # Apply the rename last so echoed form values cannot put a reference
        # back on the template ID after it was rewritten.
        self._apply_metadata_with_reference_updates(
            object_store,
            submodel,
            form_data.get("metadata"),
        )

        if output_kind != "template":
            self._finalize_instance(object_store, submodel, template_submodel_id)
            # Finish list reordering and reference renames before checking
            # incoming links, including links from other submodels.
            if editor._cleared_lists:
                remove_unreferenced(
                    object_store, editor._cleared_lists, "a cleared optional list"
                )

        inventory.apply(
            object_store, (metadata or {}).get("conceptSelections"), exporting=True
        )
        # Source definitions always take precedence over a local catalogue.
        if settings.semantic_embed_concept_descriptions:
            self._embed_concept_descriptions(object_store, submodel)

        if form_data.get("attachments"):
            add_attachments(
                object_store, file_store, form_data["attachments"],
                reviewed_mtp=pending is not None and pending[1] == MTP_PART,
            )

        return object_store, file_store, submodel

    def _finalize_instance(
        self,
        object_store: model.DictObjectStore[model.Identifiable],
        submodel: model.Submodel,
        template_submodel_id: str,
    ) -> None:
        """
        Turn the filled template into a submodel instance.

        - ``kind`` becomes ``Instance``.
        - Qualifiers that only make sense in a template are removed; an
          instance must not carry ``TemplateQualifier`` qualifiers.
        - The instance gets an identifier of its own when the form still
          carries the template's: two identifiables must not share an ID.
        - ``administration.templateId`` records which template guided the
          instance, unless the form already set it.
        """
        if template_submodel_id and submodel.id == template_submodel_id:
            set_submodel_id(object_store, submodel, f"urn:uuid:{uuid.uuid4()}")
            logger.info("Assigned new instance ID %s", submodel.id)

        submodel.kind = model.ModellingKind.INSTANCE
        self._strip_template_qualifiers(submodel)
        for element in iterate_all_elements(submodel.submodel_element):
            self._strip_template_qualifiers(element)

        if template_submodel_id:
            if submodel.administration is None:
                submodel.administration = model.AdministrativeInformation(
                    template_id=template_submodel_id
                )
            elif not submodel.administration.template_id:
                submodel.administration.template_id = template_submodel_id

    @staticmethod
    def _strip_template_qualifiers(qualifiable: Any) -> None:
        qualifiers = getattr(qualifiable, "qualifier", None)
        if not qualifiers:
            return
        for qualifier in list(qualifiers):
            if is_template_only_qualifier(qualifier):
                qualifiers.remove(qualifier)

    def serialize_stores_to_aasx(
        self,
        object_store: model.DictObjectStore[model.Identifiable],
        file_store: aasx.DictSupplementaryFileContainer,
        *,
        write_json: bool = True,
        template: bool = False,
        verify_json: bool = False,
    ) -> bytes:
        """Serialize hydrated stores to AASX bytes."""
        if verify_json and not write_json:
            raise ValueError("Select one model encoding.")
        require_local_files(object_store, file_store)
        # write_aas follows shell links and can drop other submodels and
        # concept descriptions. Serialize the same complete store as JSON.
        output = BytesIO()
        try:
            with _ExportAASXWriter(output, metadata=zero_metadata(object_store)) as writer:
                writer.write_all_aas_objects(
                    "/aasx/data.json" if write_json else "/aasx/data.xml",
                    object_store,
                    file_store,
                    write_json=write_json,
                )
        except (KeyError, ValueError, UnicodeError) as exc:
            if write_json:
                raise
            raise XmlExportError(
                "The XML writer could not preserve this model. Check local files and text values."
            ) from exc
        result = output.getvalue()
        if not write_json:
            check_xml_output(
                result, self.serialize_stores_to_json(object_store), object_store, file_store
            )
        elif verify_json:
            check_json_package(
                result, self.serialize_stores_to_json(object_store), object_store, file_store
            )
        elif local_parts(object_store):
            check_package_files(result, object_store, file_store, template=template)
        return result

    def serialize_stores_to_json(
        self,
        object_store: model.DictObjectStore[model.Identifiable],
    ) -> str:
        """Serialize hydrated stores to JSON."""
        output = BytesIO()
        aas_json.write_aas_json_file(output, object_store)
        return normalize_aas_json(output.getvalue().decode("utf-8"), zero_metadata(object_store))

    def hydrate_to_json(
        self,
        template_aasx_bytes: bytes,
        form_data: dict[str, Any],
        output_kind: OutputKind | None = None,
        *,
        verify_json: bool = False,
    ) -> str:
        """
        Hydrate a submodel and return as JSON.

        Args:
            template_aasx_bytes: Original template AASX as bytes
            form_data: Form data with structure matching UI schema
            output_kind: ``"instance"`` or ``"template"``; defaults to the
                ``EXPORT_SUBMODEL_KIND`` setting

        Returns:
            Hydrated submodel as JSON string
        """
        if form_data.get("attachments"):
            raise PackageFileError("Use AASX to include attachments.")
        object_store, _ = self.hydrate_to_stores(
            template_aasx_bytes, form_data, output_kind
        )
        text = self.serialize_stores_to_json(object_store)
        if verify_json:
            check_json_output(text)
        return text

    def _apply_metadata_with_reference_updates(
        self,
        object_store: model.DictObjectStore[model.Identifiable],
        submodel: model.Submodel,
        metadata: dict[str, Any] | None,
    ) -> None:
        """Apply metadata and keep AAS/submodel references consistent."""

        def normalize_text(value: Any) -> str | None:
            return (value.strip() or None) if isinstance(value, str) else None

        requested_id = normalize_text(metadata.get("submodelId")) if metadata else None
        set_submodel_id(object_store, submodel, requested_id)
        if not metadata:
            return

        id_short = normalize_text(metadata.get("idShort"))
        if id_short:
            submodel.id_short = id_short

        admin_data = metadata.get("administration")
        if isinstance(admin_data, dict):
            version = normalize_text(admin_data.get("version"))
            revision = normalize_text(admin_data.get("revision"))
            template_id = normalize_text(admin_data.get("templateId"))

            def is_numeric_token(value: str | None) -> bool:
                if value is None:
                    return False
                return value.isdigit() and 1 <= len(value) <= 4

            if version and not is_numeric_token(version):
                logger.warning("Skipping invalid administration version: %s", version)
                version = None
            if revision and not is_numeric_token(revision):
                logger.warning("Skipping invalid administration revision: %s", revision)
                revision = None

            if not any([version, revision, template_id]):
                return

            if submodel.administration is None:
                submodel.administration = model.AdministrativeInformation(
                    version=version,
                    revision=revision,
                    template_id=template_id,
                )
            else:
                if version is not None:
                    submodel.administration.version = version
                if revision is not None:
                    submodel.administration.revision = revision
                if template_id is not None:
                    submodel.administration.template_id = template_id

    def _apply_pcf_trace(
        self,
        submodel: model.Submodel,
        file_store: aasx.DictSupplementaryFileContainer,
        metadata: dict[str, Any] | None,
    ) -> None:
        if not metadata or not isinstance(metadata, dict):
            return

        pcf_trace = metadata.get("pcf")
        if not isinstance(pcf_trace, dict):
            return

        # Remove prior trace qualifiers to keep output clean
        for qualifier_type in ("PCFCalculationTrace", "PCFCalculationTraceFile"):
            try:
                submodel.remove_qualifier_by_type(qualifier_type)
            except Exception:
                pass

        trace_compact = json.dumps(pcf_trace, separators=(",", ":"), ensure_ascii=True)
        submodel.add_qualifier(
            model.Qualifier(
                type_="PCFCalculationTrace",
                value_type=str,
                value=trace_compact,
            )
        )

        trace_pretty = json.dumps(pcf_trace, indent=2, ensure_ascii=True)
        filename = "pcf-calculation.json"
        file_store.add_file(filename, BytesIO(trace_pretty.encode("utf-8")), "application/json")
        submodel.add_qualifier(
            model.Qualifier(
                type_="PCFCalculationTraceFile",
                value_type=str,
                value=filename,
            )
        )

    def _hydrate_elements(
        self,
        elements,
        form_values: dict[str, Any],
    ) -> None:
        """
        Recursively hydrate SubmodelElements with form values.

        Modifies elements in-place while preserving metadata.
        """
        if elements is None:
            return

        if isinstance(elements, dict):
            iterable = list(elements.values())
        else:
            iterable = list(elements)

        taken = {element.id_short for element in iterable if element.id_short}
        ordered: list[model.SubmodelElement] = []
        added = False

        for element in iterable:
            ordered.append(element)
            id_short = element.id_short
            if id_short not in form_values:
                continue

            value_data = form_values[id_short]
            occurrences = self._occurrences_to_add(element, value_data)
            # Copy the untouched template element before values go into it,
            # and blank it: like a new list item, a further occurrence never
            # inherits the template's example values.
            pristine = None
            if occurrences:
                pristine = self._clone_element(element)

            if self._cleared_lists is not None and omit_cleared_list(element, value_data):
                previous = element.semantic_id, element.semantic_id_list_element
                self._hydrate_single_element(element, value_data)
                if previous != (element.semantic_id, element.semantic_id_list_element):
                    raise ValueError(
                        f"Review the changed identifiers before clearing list {id_short}."
                    )
                self._cleared_lists.append(element)
            else:
                self._hydrate_single_element(element, value_data)

            if pristine is None:
                continue
            names = occurrence_id_shorts(id_short, len(occurrences), taken)
            for name, occurrence_data in zip(names, occurrences):
                occurrence = self._clone_element(pristine)
                occurrence.id_short = name
                taken.add(name)
                self._fill_new_copy(occurrence, occurrence_data)
                ordered.append(occurrence)
                added = True

        if added or isinstance(elements, MutableSet):
            self._restore_order(elements, ordered)

    @staticmethod
    def _restore_order(elements: MutableSet, ordered: Sequence) -> None:
        # Assigning a semantic ID detaches and re-adds a member in BaSyx.
        # Keep the original positions and put new occurrences next to their source.
        if len(elements) == len(ordered) and all(
            current is expected for current, expected in zip(elements, ordered)
        ):
            return
        elements.clear()
        for element in ordered:
            elements.add(element)

    def _occurrences_to_add(
        self,
        element: model.SubmodelElement,
        value_data: Any,
    ) -> list[dict[str, Any]]:
        """
        The further occurrences to create for ``element``.

        Raises ``ValueError`` when the form asks for more occurrences than the
        template allows; a silently shortened export would lose user data.
        """
        occurrences = [
            occurrence
            for occurrence in additional_occurrences(value_data)
            if isinstance(occurrence, dict)
        ]
        if not occurrences:
            return []

        cardinality = ParserService()._extract_cardinality(element)
        if not is_repeatable(type(element).__name__, cardinality):
            raise ValueError(f"Element {element.id_short} may occur only once")
        limit = max_occurrences(cardinality)
        if limit is not None and 1 + len(occurrences) > limit:
            raise ValueError(
                f"Element {element.id_short} may occur at most {limit} time(s), "
                f"got {1 + len(occurrences)}"
            )
        return occurrences

    def _hydrate_single_element(
        self,
        element: model.SubmodelElement,
        value_data: dict[str, Any],
    ) -> None:
        """
        Hydrate a single element with its form data.

        Handles each element type appropriately.
        """
        apply_declaration(element, value_data)
        if isinstance(element, model.Property) and self._code_source is not None:
            value_data = apply_value_id(
                self._code_source, element, value_data, self._disputed_codes or {}
            )
        self._apply_semantic_fields(element, value_data)

        if isinstance(element, model.Property):
            self._hydrate_property(element, value_data)

        elif isinstance(element, model.MultiLanguageProperty):
            self._hydrate_multilang(element, value_data)

        elif isinstance(element, model.SubmodelElementCollection):
            self._hydrate_collection(element, value_data)

        elif isinstance(element, model.SubmodelElementList):
            self._hydrate_list(element, value_data)

        elif isinstance(element, model.File):
            self._hydrate_file(element, value_data)

        elif isinstance(element, model.Blob):
            self._hydrate_blob(element, value_data)

        elif isinstance(element, model.Range):
            self._hydrate_range(element, value_data)

        elif isinstance(element, model.ReferenceElement):
            self._hydrate_reference(element, value_data)

        elif isinstance(element, model.Entity):
            self._hydrate_entity(element, value_data)

        elif isinstance(element, model.AnnotatedRelationshipElement):
            self._hydrate_annotated_relationship(element, value_data)

        elif isinstance(element, model.RelationshipElement):
            self._hydrate_relationship(element, value_data)

    def _apply_semantic_fields(
        self,
        element: model.SubmodelElement,
        value_data: dict[str, Any],
    ) -> None:
        """Apply semanticId/valueId updates when present in form data."""
        if not isinstance(value_data, dict):
            return

        def normalize(value: Any) -> str | None:
            if value is None:
                return None
            if isinstance(value, str):
                if value.strip() == "":
                    return None
                # Keep non-empty whitespace intact for parse -> form -> hydrate round trips.
                return value
            return str(value)

        if "semanticId" in value_data:
            semantic_id = normalize(value_data.get("semanticId"))
            if semantic_id is None:
                if getattr(element, "supplemental_semantic_id", None):
                    raise ValueError(PRIMARY_SEMANTIC_REQUIRED)
                if element.semantic_id is not None:
                    element.semantic_id = None
            else:
                updated = self._build_reference(semantic_id, element.semantic_id)
                if updated != element.semantic_id:
                    element.semantic_id = updated

        if "valueId" in value_data and hasattr(element, "value_id"):
            value_id = normalize(value_data.get("valueId"))
            if value_id is None:
                element.value_id = None
            else:
                element.value_id = self._build_reference(
                    value_id, getattr(element, "value_id", None)
                )

        if "semanticIdListElement" in value_data and hasattr(
            element, "semantic_id_list_element"
        ):
            list_semantic_id = normalize(value_data.get("semanticIdListElement"))
            existing = getattr(element, "semantic_id_list_element", None)
            if list_semantic_id is None:
                new_reference = None
            else:
                new_reference = self._build_reference(
                    list_semantic_id, existing
                )
            try:
                element.semantic_id_list_element = new_reference
            except AttributeError:
                # BaSyx exposes this field as read-only in current releases.
                setattr(element, "_semantic_id_list_element", new_reference)

    def _hydrate_property(
        self,
        element: model.Property,
        value_data: dict[str, Any],
    ) -> None:
        """Hydrate a Property element."""
        if "value" in value_data:
            submitted_value = value_data["value"]
            if self._values_equivalent_for_hydration(element.value, submitted_value):
                return
            try:
                element.value = self._coerce_value(submitted_value, element.value_type)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Invalid value for property {element.id_short}: {submitted_value!r}"
                ) from exc

    def _values_equivalent_for_hydration(self, existing: Any, submitted: Any) -> bool:
        """Return true when JSON-shaped form data represents the current value."""
        if existing is None:
            return submitted in (None, "")
        if submitted is None:
            return False
        if hasattr(existing, "year") and str(submitted) == str(existing.year):
            return True
        if hasattr(existing, "isoformat") and str(submitted) == existing.isoformat():
            return True
        return str(existing) == str(submitted)

    def _hydrate_multilang(
        self,
        element: model.MultiLanguageProperty,
        value_data: dict[str, Any],
    ) -> None:
        """Hydrate a MultiLanguageProperty element."""
        if "value" in value_data and isinstance(value_data["value"], dict):
            # Filter out empty values
            filtered_values = {
                k: v
                for k, v in value_data["value"].items()
                if v is not None and str(v).strip()
            }
            if filtered_values:
                element.value = model.MultiLanguageTextType(filtered_values)
            else:
                element.value = None

    def _hydrate_collection(
        self,
        element: model.SubmodelElementCollection,
        value_data: dict[str, Any],
    ) -> None:
        """Hydrate a SubmodelElementCollection element."""
        if "elements" in value_data:
            self._hydrate_elements(element.value, value_data["elements"])

    def _hydrate_list(
        self,
        element: model.SubmodelElementList,
        value_data: dict[str, Any],
    ) -> None:
        """
        Hydrate a SubmodelElementList element.

        Handles dynamic add/remove of list items.
        """
        if "items" not in value_data:
            return

        items_data = value_data["items"]
        if not isinstance(items_data, list):
            return

        existing_items = list(element.value)
        sources = list_sources(items_data, len(existing_items))
        if items_data and not existing_items:
            specialize_text_list(element)

        # Clear and rebuild the list
        element.value.clear()

        # New items are cloned from the first item of the template. The clone
        # source is taken while the item is detached from the list (a copy of
        # an attached item would drag its parent along and could not be
        # re-added), and its values are blanked so that a new item never
        # inherits the template's example values.
        template_item: model.SubmodelElement | None = None
        if existing_items and None in sources:
            template_item = self._clone_element(existing_items[0])
            self._ensure_list_item_id_short(template_item)

        for idx, (item_data, source) in enumerate(zip(items_data, sources)):
            if source is not None:
                item = existing_items[source]
                self._hydrate_single_element(item, item_data)
                self._ensure_list_item_id_short(item)
                element.value.add(item)
            else:
                # Clone template for new item or create from list type
                new_item: model.SubmodelElement | None
                if template_item is not None:
                    new_item = self._clone_element(template_item)
                    self._ensure_list_item_id_short(new_item)
                else:
                    new_item = self._create_list_item(element, idx)

                if new_item is None:
                    raise ValueError(
                        f"Cannot construct row {idx + 1} of list {element.id_short}."
                    )

                if template_item is None:
                    self._hydrate_single_element(new_item, item_data)
                else:
                    self._fill_new_copy(new_item, item_data)
                self._ensure_list_item_id_short(new_item)
                element.value.add(new_item)

    def _create_list_item(
        self,
        list_element: model.SubmodelElementList,
        idx: int,
    ) -> model.SubmodelElement | None:
        """
        Create a list item when the template list is empty.

        Falls back to minimal constructors based on the list element type.
        """
        element_type = list_element.type_value_list_element
        if element_type is None:
            return None

        value_type = list_element.value_type_list_element or model.datatypes.String

        try:
            if issubclass(element_type, model.Property):
                return element_type(id_short=None, value_type=value_type)

            if issubclass(element_type, model.Range):
                return element_type(id_short=None, value_type=value_type)

            if issubclass(element_type, model.MultiLanguageProperty):
                return element_type(id_short=None, value=None)

            if issubclass(element_type, model.SubmodelElementCollection):
                return element_type(id_short=None, value=())

            if issubclass(element_type, model.SubmodelElementList):
                return element_type(
                    id_short=None,
                    type_value_list_element=model.Property,
                    value_type_list_element=model.datatypes.String,
                    value=(),
                )

            if issubclass(element_type, model.File):
                return element_type(
                    id_short=None,
                    content_type="application/octet-stream",
                    value=None,
                )

            if issubclass(element_type, model.Blob):
                return element_type(
                    id_short=None,
                    content_type="application/octet-stream",
                    value=None,
                )

            if issubclass(element_type, model.ReferenceElement):
                return element_type(id_short=None, value=None)

            if issubclass(element_type, model.Entity):
                return element_type(
                    id_short=None,
                    entity_type=model.EntityType.CO_MANAGED_ENTITY,
                    statement=(),
                )

            if issubclass(element_type, model.AnnotatedRelationshipElement):
                placeholder = self._external_reference("urn:placeholder")
                return element_type(
                    id_short=None,
                    first=placeholder,
                    second=placeholder,
                    annotation=(),
                )

            if issubclass(element_type, model.RelationshipElement):
                placeholder = self._external_reference("urn:placeholder")
                return element_type(
                    id_short=None,
                    first=placeholder,
                    second=placeholder,
                )
        except Exception:
            return None

        return None

    def _hydrate_file(
        self,
        element: model.File,
        value_data: dict[str, Any],
    ) -> None:
        """Hydrate a File element."""
        if "value" in value_data:
            value = value_data["value"]
            element.value = None if value in (None, "") else str(value)
        if "contentType" in value_data:
            content_type = value_data["contentType"]
            if content_type not in (None, ""):
                element.content_type = str(content_type)

    def _hydrate_blob(
        self,
        element: model.Blob,
        value_data: dict[str, Any],
    ) -> None:
        """Hydrate a Blob element."""
        if "value" in value_data:
            raw_value = value_data["value"]
            if raw_value in (None, ""):
                element.value = None
            elif isinstance(raw_value, bytes):
                element.value = raw_value
            else:
                raw_text = str(raw_value)
                value_encoding = str(value_data.get("valueEncoding") or "").lower()
                if value_encoding == "base64" or raw_text.startswith("base64:"):
                    encoded = (
                        raw_text.split(":", 1)[1]
                        if raw_text.startswith("base64:")
                        else raw_text
                    )
                    try:
                        element.value = base64.b64decode(encoded, validate=True)
                    except Exception:
                        # Keep the payload representable even if an invalid base64
                        # marker is submitted.
                        element.value = raw_text.encode("utf-8")
                else:
                    element.value = raw_text.encode("utf-8")
        if "contentType" in value_data:
            element.content_type = value_data["contentType"]

    def _hydrate_range(
        self,
        element: model.Range,
        value_data: dict[str, Any],
    ) -> None:
        """Hydrate a Range element."""
        if "min" in value_data:
            element.min = self._coerce_value(value_data["min"], element.value_type)
        if "max" in value_data:
            element.max = self._coerce_value(value_data["max"], element.value_type)

    def _hydrate_reference(
        self,
        element: model.ReferenceElement,
        value_data: dict[str, Any],
    ) -> None:
        """Hydrate a ReferenceElement."""
        if "value" in value_data:
            ref_value = value_data["value"]
            if ref_value:
                element.value = self._build_reference(ref_value, element.value)
            else:
                element.value = None

    def _hydrate_entity(
        self,
        element: model.Entity,
        value_data: dict[str, Any],
    ) -> None:
        """Hydrate an Entity element."""
        if "globalAssetId" in value_data:
            global_asset_id = value_data["globalAssetId"]
            if global_asset_id is not None and str(global_asset_id).strip():
                element.global_asset_id = str(global_asset_id)
        if "statements" in value_data:
            self._hydrate_elements(element.statement, value_data["statements"])

    def _hydrate_relationship(
        self,
        element: model.RelationshipElement,
        value_data: dict[str, Any],
    ) -> None:
        """Hydrate a RelationshipElement."""
        if "first" in value_data:
            if value_data["first"]:
                element.first = self._build_reference(value_data["first"], element.first)
            else:
                setattr(element, "first", None)
        if "second" in value_data:
            if value_data["second"]:
                element.second = self._build_reference(value_data["second"], element.second)
            else:
                setattr(element, "second", None)

    def _hydrate_annotated_relationship(
        self,
        element: model.AnnotatedRelationshipElement,
        value_data: dict[str, Any],
    ) -> None:
        """Hydrate an AnnotatedRelationshipElement."""
        updates = value_data.get("annotations")
        if updates is not None and (
            not isinstance(updates, list) or len(updates) > len(element.annotation)
        ):
            raise ValueError("Check the annotation positions against the source relationship.")
        self._hydrate_relationship(element, value_data)
        if updates:
            # Resolve positions once, before an edit can move a sibling.
            annotations = list(element.annotation)
            for annotation, data in zip(annotations, updates):
                self._hydrate_single_element(annotation, data)
            self._restore_order(element.annotation, annotations)

    def _coerce_value(self, value: Any, value_type) -> Any:
        """
        Coerce a value to the appropriate Python type based on XSD type.

        Args:
            value: The value to coerce
            value_type: The XSD value type

        Returns:
            Coerced value
        """
        if value is None or value == "":
            return None

        # Match on the XSD name of the type. The repr of the Python class is
        # misleading: the duration type lives in the "dateutil" package, which
        # would be taken for a date.
        if isinstance(value_type, type):
            type_str = model.datatypes.XSD_TYPE_NAMES.get(
                value_type, str(value_type)
            ).lower()
        else:
            type_str = str(value_type).lower() if value_type else "xs:string"

        numeric = ("int", "long", "short", "byte", "decimal", "float", "double")
        if isinstance(value, str) and not value.strip() and any(t in type_str for t in numeric):
            # Validation takes a number of spaces for a blank. So does this.
            return None

        if any(token in type_str for token in ("int", "long", "short", "byte")):
            # Read exactly and within a length limit. A float rounds integers
            # above 2**53 (xs:long, xs:unsignedLong) and accepts "Infinity";
            # an unbounded "1e2000000" expands to two million digits.
            integer = int(value) if isinstance(value, bool) else exact_integer(value)
            if integer is None:
                raise ValueError(f"{value!r} is not an integer")
            if isinstance(value_type, type) and value_type is not int:
                # Bounded integer types (xs:unsignedByte ...) check their range.
                return value_type(integer)
            return integer
        if "decimal" in type_str:
            if isinstance(value, Decimal):
                return value
            number = exact_number(value)
            if number is None:
                raise ValueError(f"{value!r} is not a decimal")
            return number
        if any(t in type_str for t in ["float", "double"]):
            return float(value)
        if "bool" in type_str:
            if isinstance(value, bool):
                return value
            normalized = str(value).strip().lower()
            if normalized in ("true", "1", "yes"):
                return True
            if normalized in ("false", "0", "no"):
                return False
            raise ValueError(f"{value!r} is not a boolean")
        if "datetime" in type_str:
            from datetime import datetime

            if isinstance(value, datetime):
                return value
            return datetime.fromisoformat(str(value))
        if type_str.endswith("date"):
            from datetime import date

            if isinstance(value, date):
                return value
            # xs:date allows a time zone suffix ("2024-05-06Z"), which
            # validation accepts and date.fromisoformat does not.
            return date.fromisoformat(_strip_timezone_suffix(str(value).strip()))
        if type_str.endswith(":time") or type_str in ("time", "<class 'datetime.time'>"):
            from datetime import time

            if isinstance(value, time):
                return value
            return time.fromisoformat(str(value))
        if "gyear" in type_str and "gyearmonth" not in type_str:
            if isinstance(value, model.datatypes.GYear):
                return value
            return model.datatypes.GYear(
                int(_strip_timezone_suffix(str(value).strip()))
            )

        # Remaining XSD types (duration, gYearMonth, anyURI, binary types ...)
        # are parsed from their lexical form.
        if isinstance(value, str) and isinstance(value_type, type) and value_type is not str:
            try:
                return model.datatypes.from_xsd(value.strip(), value_type)
            except Exception as exc:  # noqa: BLE001 - reported as invalid value
                raise ValueError(
                    f"{value!r} is not a valid "
                    f"{model.datatypes.XSD_TYPE_NAMES.get(value_type, 'value')}"
                ) from exc

        return str(value)

    def _external_reference(self, value: str) -> model.ExternalReference:
        """Create an ExternalReference from a string value."""
        return model.ExternalReference(
            key=(model.Key(model.KeyTypes.GLOBAL_REFERENCE, value),),
        )

    def _build_reference(
        self,
        value: str,
        existing: model.Reference | None,
    ) -> model.Reference:
        """Create a reference, preserving type when possible."""
        if isinstance(existing, model.ModelReference):
            keys = list(existing.key or ())
            if not keys:
                return self._external_reference(value)
            keys[-1] = model.Key(keys[-1].type, value)
            existing_type = (
                getattr(existing, "type_", None)
                or getattr(existing, "type", None)
                or model.Referable
            )
            return model.ModelReference(
                key=tuple(keys),
                type_=existing_type,
                referred_semantic_id=getattr(existing, "referred_semantic_id", None),
            )
        if isinstance(existing, model.ExternalReference):
            keys = list(existing.key or ())
            if not keys:
                return self._external_reference(value)
            keys[-1] = model.Key(keys[-1].type, value)
            return model.ExternalReference(
                key=tuple(keys),
                referred_semantic_id=existing.referred_semantic_id,
            )
        return self._external_reference(value)

    def _ensure_list_item_id_short(self, item: model.SubmodelElement) -> None:
        """Ensure list items comply with AASd-120 (no idShort)."""
        if hasattr(item, "id_short") and item.id_short is not None:
            item.id_short = None

    def _embed_concept_descriptions(
        self,
        object_store: model.DictObjectStore,
        submodel: model.Submodel,
    ) -> None:
        """Ensure ConceptDescriptions exist for external semantic references."""
        def ensure_for(item: model.Submodel | model.SubmodelElement) -> None:
            ref = item.semantic_id
            if not isinstance(ref, model.ExternalReference) or not ref.key:
                return
            semantic_id = ref.key[0].value
            if semantic_id in object_store:
                if isinstance(object_store.get_item(semantic_id), model.ConceptDescription):
                    return
                raise ValueError(
                    "A semantic identifier is already used by another object. "
                    "Choose a different product ID or correct the semantic reference."
                )
            concept = model.ConceptDescription(id_=semantic_id)
            if item.id_short:
                concept.id_short = item.id_short
                concept.display_name = model.MultiLanguageNameType({"en": item.id_short})
            object_store.add(concept)

        ensure_for(submodel)
        for element in iterate_all_elements(submodel.submodel_element):
            ensure_for(element)

    def _clone_element(self, element: model.SubmodelElement) -> model.SubmodelElement:
        """
        Create a deep copy of a SubmodelElement, detached from any parent.
        """
        parent = getattr(element, "parent", None)
        if parent is None:
            return copy.deepcopy(element)
        # Copy without the parent: deep-copying an attached element would
        # duplicate the whole containing submodel and keep the copy bound to it.
        element.parent = None
        try:
            return copy.deepcopy(element)
        finally:
            element.parent = parent

    def _fill_new_copy(self, element: model.SubmodelElement, data: dict[str, Any]) -> None:
        """Reuse the template key paths on repeated items, never their unedited values.

        The original reference object is only a shape for _build_reference.
        That method always creates a new object for a submitted value, even
        when the last key is unchanged. Omitted values remain empty.
        """
        reference_shapes = [
            (child, child.value)
            for child in iterate_all_elements([element])
            if isinstance(child, model.ReferenceElement) and child.value is not None
        ]
        self._clear_values(element)
        for child, shape in reference_shapes:
            child.value = shape
        self._hydrate_single_element(element, data)
        for child, shape in reference_shapes:
            if child.value is shape:
                child.value = None

    def _clear_values(self, element: model.SubmodelElement) -> None:
        """Remove the values of an element and of everything nested in it."""
        if isinstance(element, (model.Property, model.MultiLanguageProperty)):
            element.value = None
        elif isinstance(element, model.Range):
            element.min = None
            element.max = None
        elif isinstance(element, (model.File, model.Blob, model.ReferenceElement)):
            element.value = None
        elif isinstance(
            element, (model.SubmodelElementCollection, model.SubmodelElementList)
        ):
            for child in list(element.value):
                self._clear_values(child)
        elif isinstance(element, model.Entity):
            for child in list(element.statement):
                self._clear_values(child)


class PDFExportService:
    """
    Service for exporting submodel data to PDF.

    Uses WeasyPrint to render Jinja2 templates to PDF.
    """

    def __init__(self, template_dir: str | None = None):
        self.template_dir = template_dir or str(Path(__file__).resolve().parents[1] / "templates")

    def generate_pdf(
        self,
        submodel_data: dict[str, Any],
        template_name: str = "pdf_report.html",
        conformance_data: dict[str, Any] | None = None,
    ) -> bytes:
        """
        Generate PDF from submodel data.

        Args:
            submodel_data: Parsed submodel UI schema
            template_name: Jinja2 template file name
            conformance_data: Optional conformance summary for PDF header

        Returns:
            PDF file as bytes
        """
        try:
            import inspect

            from jinja2 import Environment, FileSystemLoader

            weasyprint: Any = import_module("weasyprint")
            pydyf: Any = import_module("pydyf")
            HTML = weasyprint.HTML
            weasy_pdf = weasyprint.pdf
        except ImportError:
            raise ImportError(
                "PDF export requires weasyprint and jinja2. "
                "Install with: pip install weasyprint jinja2"
            )

        # WeasyPrint expects pydyf.PDF to accept (version, identifier).
        # Some pydyf versions expose a no-arg __init__, so add a thin shim.
        if not inspect.signature(pydyf.PDF).parameters:
            class _CompatPDF(pydyf.PDF):
                def __init__(self, *args, **kwargs):
                    super().__init__()
                    version = args[0] if len(args) > 0 else None
                    if version is None:
                        version = b"1.7"
                    elif isinstance(version, str):
                        version = version.encode()
                    self.version = version
                    self.identifier = args[1] if len(args) > 1 else None

            weasy_pdf.pydyf.PDF = _CompatPDF

        # Supplier fields are text. The report layout needs no external resources.
        env = Environment(loader=FileSystemLoader(self.template_dir), autoescape=True)
        template = env.get_template(template_name)
        html_content = template.render(
            submodel=submodel_data,
            elements=submodel_data.get("elements", []),
            conformance=conformance_data,
        )

        html = HTML(string=html_content, url_fetcher=weasyprint.URLFetcher(allowed_protocols=()))
        return html.write_pdf()

    def generate_pdf_from_form(
        self,
        template_aasx_bytes: bytes,
        form_data: dict[str, Any],
        template_name: str = "pdf_report.html",
        include_conformance: bool = True,
        errors: list | None = None,
        warnings: list | None = None,
        display_template_name: str | None = None,
    ) -> bytes:
        """
        Generate PDF from form data.

        Hydrates the template and then generates PDF.

        Args:
            template_aasx_bytes: Original template AASX bytes
            form_data: Form data from user
            template_name: Jinja2 template file name
            include_conformance: Whether to include conformance summary
            errors: Pre-computed validation errors
            warnings: Pre-computed validation warnings
            display_template_name: Template name to display in PDF header
        """
        objects, files, edited = HydratorService().hydrate_package(template_aasx_bytes, form_data)
        parsed = ParserService().schema_for_submodel(objects, files, edited)
        if profile := identify_template(template_aasx_bytes):
            parsed["validationProfile"] = profile

        # Generate conformance summary if requested
        conformance_data = None
        if include_conformance:
            from app.services.pdf_conformance import generate_conformance_summary

            summary = generate_conformance_summary(
                schema=parsed,
                form_data=form_data,
                errors=errors,
                warnings=warnings,
                template_name=display_template_name,
            )
            conformance_data = summary.to_dict()

        return self.generate_pdf(parsed, template_name, conformance_data)
