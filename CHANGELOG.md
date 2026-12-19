# Changelog

All notable changes to IDTA Submodel Editor will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Forms show the requirements of the template: enumerations as dropdowns, allowed ranges, patterns, required languages, either/or groups, value formats, definitions and specification notes
- Format standards named in the specification text (ISO 3166-1, ISO 639, ISO 4217, ISO 8601, IEC 61406, RFC 2046 …) are recognised and checked as warnings
- Notes, examples and page references from the specification PDF are added to the fields
- Template list shows IDTA number, newest release and every part of multi-part templates; a release can be selected by full version
- Specification PDF, JSON and AASX of a release can be opened from the editor
- `TEMPLATE_REPO_DIR` serves templates from a local checkout of the template repository for offline installations
- Fields that still hold example values from the template are marked and can be cleared at once
- Elements that may occur several times without being a list (cardinality `ZeroToMany`/`OneToMany`) can be added and removed in the form; each further occurrence is exported as a sibling with its own idShort (`Phone`, `Phone__01__`, ...)
- `readWarnings` on the UI schema and a notice above the form when part of a template cannot be read or a package holds more submodels than the form shows

### Fixed
- The oldest release of a template was loaded instead of the newest
- Only the first part of multi-part templates could be opened
- Value types were emitted as Python class names, so date, number and boolean fields were rendered as text inputs
- `SMT/SMT/Cardinality` qualifiers were ignored, making optional elements mandatory
- Lists declared `[0..1]` or `[1]` could hold only one item
- Export failed after adding an item to a list of collections
- `xs:duration` values could not be exported
- Packages declaring internal parts as external relationship targets could not be opened
- List items were named after SDK placeholders that changed on every request
- Exports were still templates: `kind=Template`, every template qualifier and the template's own identifier. They are now submodel instances with `kind=Instance`, no template-only qualifiers, an identifier of their own and `administration.templateId` naming the template
- Elements that only break rules for finished submodels were dropped while reading a template, without notice: self-managed entities whose asset ID is still to be entered (the Bills of Material IEC 81346 extension loaded as an empty form), lists of an abstract element type and elements with a repeated qualifier type (Capability Description)
- Exported JSON contained `"specificAssetIds": []` for entities, which the AAS JSON schema forbids, so exports of templates with entities failed the metamodel check
- Exported AASX packages referenced supplementary files with upper-case letters in their names by a lower-cased name, so conformance checks reported a relationship with a non-existing target

### Changed
- Future versions of the editor’s own code use [MPL 2.0](LICENSE.txt). Previously distributed MIT copies retain their [original terms](LICENSES/MIT.txt). See the [distribution guide](docs/reference/licensing.md).
- `EXPORT_SUBMODEL_KIND=template` restores the previous export (the template with values filled in)
- The editor proposes a `urn:uuid:` identifier for each new instance instead of pre-filling the template's identifier
- Validation requires a global asset ID for self-managed entities
- The Kubernetes overlays no longer put `dev-` or `prod-` before resource names, so the addresses in the manifests name the Services of every render. The namespaces keep the deployments apart. A deployment made earlier from an overlay keeps its prefixed resources until they are deleted
- The dataspace component of the Kubernetes manifests starts completely: Postgres creates the users of the DTR and the EDC with the passwords of `dataspace-secrets`, the EDC images are named as on Docker Hub, Mnestix runs `2.1.1`, and the DTR, the EDC and Mnestix get the settings they need to start, as in Docker Compose. A Postgres volume initialised earlier keeps its passwords
- The dataspace component of the Kubernetes manifests starts Redis and a Celery worker and gives the backend the queue, `DATASPACE_ENABLED`, the Vault token and the EDC API key, so the editor in the cluster uses the component. It also starts Celery beat, so the health check of all dataspace connections runs every five minutes and expired Magic Import jobs are removed once a day. Without the component the manifests have no queue, no worker and no beat
- `REDIS_URL` is removed from the Kubernetes ConfigMap and backend deployment: the manifests contain no Redis, and the backend does not use the setting

## [1.0.0] - 2025-01-27

### Added
- **Universal Template Editing**: Metamodel-driven editor for any IDTA submodel template
- **Core Pipeline**: Fetcher → Parser → Hydrator → Validation architecture
- **Semantic Lookup**: ECLASS/IEC CDD dictionary search with offline indices
- **Smart Mapper**: CSV/XLSX bulk import with semantic-aware auto-mapping
- **PCF Calculator**: Carbon Footprint calculation with IDTA 02023 validation
- **Passport Mode**: Digital Product Passport visualization
- **Magic Import**: PDF-to-AAS extraction with LLM providers (OpenAI/Anthropic/Ollama)
- **Dataspace Connector**: Manufacturing-X / Catena-X integration
- **Tool Registry**: Plugin interface with auto-discovery and lifecycle management
- **Export Formats**: AASX packages, JSON files, PDF reports
- **Docker Compose**: One-command deployment with optional profiles

### Infrastructure
- FastAPI backend with Eclipse BaSyx SDK 2.0.0
- React 18 frontend with TypeScript
- Kubernetes manifests with Kustomize overlays
- Comprehensive test suite with conformance validation

[1.0.0]: https://github.com/hadijannat/idta-submodel-editor/releases/tag/v1.0.0
