# Changelog

All notable changes to IDTA Submodel Editor will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.1.0-rc.5] - 2026-12-26

Private laboratory rehearsal. No public release or site approval.

### Added

- A [managed Supplier Studio profile](docs/reference/managed-studio.md) serves the file handoff over HTTPS with separate Keycloak roles, locked workspaces, private metrics and a restricted Kubernetes deployment. The local rehearsal uses temporary accounts and tests English and German receipt flows.
- A [private candidate bundle](docs/reference/studio-candidate.md) pairs the image, its inventory and provenance, source, notices and the offline verifier. A separate recipient verifies the signed manifest and compares the artifacts with approved source.
- The [Phase A matrix](docs/planning/11-phase-a.md) covers twelve synthetic handoffs and six adverse cases in both encodings. Buyers can run `idta-smt check-quantities` against independently agreed values and units.
- Supplier exchanges can give access until a fixed time. The supplier's connector then refuses offers, contracts, transfers and downloads. [Terms of access](docs/features/supplier-exchange.md#terms-of-access)
- A product with a type identifier can be passed on as a [Catena-X part type](docs/reference/catena-x-part-type.md). The review in Supplier Studio shows it, names the values of the asset and its elements that the model cannot hold, and saves the file. This is no claim of Catena-X compliance
- Supplier and buyer each run [their own exchange worker](docs/reference/exchange-worker.md) with its own settings, keys, records and connector. It goes on with open contracts after a restart of a connector that has a database. The buyer's inspection runs as a separate program
- Supplier exchanges can keep their records in PostgreSQL. A command saves and restores database and files. It can keep a series of backups for a timer and fails when the newest one is too old. `/metrics` shows whether steps wait. [Operating an exchange](docs/reference/exchange-operations.md)
- [Licensed ECLASS and IEC CDD releases](docs/features/semantic-lookup.md) can be searched, compared and cited in Supplier Studio and the Classic Editor. Only the identifier enters the product
- [Offline buyer inspection](docs/reference/offline-inspection.md) as a private Python wheel. `idta-smt inspect` uses the same original-order checks as Supplier Studio and ships the pinned guides and an outcome schema.
- [Signed releases](docs/reference/releasing.md) for the backend and frontend include source, checksums, SPDX inventories and build provenance. The recipient checks both images and the complete download against a trusted tag and commit.
- `VERSION` drives the runtime version, frontend, packaging and deployment examples. CI checks the copies on every pull request.
- Forms show the requirements of the template: enumerations as dropdowns, allowed ranges, patterns, required languages, either/or groups, value formats, definitions and specification notes
- Format standards named in the specification text (ISO 3166-1, ISO 639, ISO 4217, ISO 8601, IEC 61406, RFC 2046 …) are recognised and checked as warnings
- Notes, examples and page references from the specification PDF are added to the fields
- Template list shows IDTA number, newest release and every part of multi-part templates; a release can be selected by full version
- Specification PDF, JSON and AASX of a release can be opened from the editor
- `TEMPLATE_REPO_DIR` serves templates from a local checkout of the template repository for offline installations
- Fields that still hold example values from the template are marked and can be cleared at once
- Elements that may occur several times without being a list (cardinality `ZeroToMany`/`OneToMany`) can be added and removed in the form; each further occurrence is exported as a sibling with its own idShort (`Phone`, `Phone__01__`, ...)
- `readWarnings` on the UI schema and a notice above the form when part of a template cannot be read or a package holds more submodels than the form shows
- The IDTA catalogue in Supplier Studio shows, for each guided release, how many positions it has, how many of them a buyer request can require, which checks it can ask for and each position that cannot be required with the reason. A new **Buyer fields with limits** filter lists the releases with such a position, and **Save CSV** has five more columns at the end of each row
- Repeatable Supplier Studio benchmarks and read-back comparisons with fictional products (`backend/scripts/studio_benchmark.py`, `backend/scripts/studio_interop.py`, `npm run bench:studio`). Receiver probes are opt-in

### Fixed

- The Classic batch ZIP API now routes to the batch handler. Every submitted row must produce a named file. It reports failed rows, refuses ambiguous names and honours the PDF feature setting.

- Spreadsheet imports retain source order after reloading the same catalogue. A browser check reopens a 100-row CSV and a mixed Excel sheet with an independently installed buyer package.

- Pinned the template handoff replay and brought the published result counts back into agreement with the generated records.
- Updated Pillow to the 13 series across supported builds and refreshed parse5 in the frontend test lock.
- The carbon footprint panel reads and writes the chosen footprint in the list. Before, its values for CO2, unit, quantity and publication date were missing in the form and in the export. It no longer applies a result when the list has no footprint
- The OPC UA import refuses NodeSet files with a document type declaration. Before, a file of 4 MB could make the backend use several hundred megabytes of memory. Excel worksheets with XML entities are refused for the same reason
- Smart Mapper says what to check when a file cannot be read. Before, the page showed only "Profile failed" and the server answered with an internal error that could contain a path of the server. Workbooks with a chart sheet can be read
- Smart Mapper accepts only profile ids that it created. Before, an id such as `../name` could point to a JSON file in another folder of the server
- The name of a local template can only open files in the local template folder. Before, a name such as `../name` could read an AASX file elsewhere on the server
- A template name can only reach files in the configured template repository. Before, a name with `../` could make the server ask GitHub for other repositories with its own access token
- On narrow screens the header of Supplier Studio fits again when the exchange is switched on
- The optional Kubernetes dataspace component keeps the existing editor selectors and Service prefixes, starts the registry and connector with their database roles, and runs its own queue, worker and scheduler. Render checks reject unknown hosts, wrong namespaces and incorrect ports.
- The oldest release of a template was loaded instead of the newest
- Magic Import shows the preview, reads single fields again and processes a file itself when the task queue cannot be reached. Before, all three failed for every template. An unknown template status is refused
- Reading a Magic Import field again follows `MAGIC_IMPORT_VALIDATION_MODE`, as the import does, and fields inside lists are no longer reported as unknown. Before, "Apply to Form" could stay disabled after it
- The PDF in Magic Import no longer turns upside down when the zoom changes while the page is still being drawn
- Magic Import reads complete values from PDF tables. Before, only tables drawn with plain lines were safe: in all others, a value could lose its end (`ACME G` instead of `ACME GmbH`) or be split between two columns. Where the columns are guessed from the text, words that belong together now stay in one cell. Documents that were already imported keep their old table data: import them again
- Suggestions from PDF tables with three or more columns include the values of all columns that have a heading, each with its own heading. Before, an empty heading moved all headings after it to the wrong column, and a title above the table was used instead of the headings
- Suggestions from PDF tables with two columns include the first row if it holds a value. Before, it was always taken for the headings and left out
- Reading a Magic Import field again keeps the template mismatch warning, the quality figures, the unmapped values and the token counts, and brings them up to date. Before, they were deleted
- Reading a Magic Import field again uses the confidence threshold saved on the settings page. Before, it used the server default, so a value could count as ready although the import would have asked for a review
- Saving one value on the LLM settings page no longer changes the others. Before, the first save switched the provider to OpenAI and reset the model, the confidence threshold and OCR, whatever the server was configured for. Files that were already saved keep their values: check the provider and the threshold once. Update the API and the worker together, because an older version reads a new file without a provider as OpenAI
- Saving an API key on the LLM settings page keeps the chosen model. Before, it was set back to the provider's default. A model chosen for a provider that is not active yet is saved with its key, no longer as the model of the active provider. The page also shows a model that is not in its list, where it used to show the first one of the list. Check the model once if a key was saved on this page before
- Anthropic works again as the AI provider of Magic Import. All Claude models on offer were retired, and the key check used one of them, so a correct key could not be saved. The settings page now offers Claude Sonnet 5.6, Opus 5.6 and Haiku 5.5, and settings that still name a Claude 3 or 3.5 model from the old lists use the current model of the same kind. The key check no longer sends a paid message and tells when the chosen model is not available. On OpenRouter, the Claude and Gemini models are current. Mixtral 8x7B is no longer served there: if it is configured, choose another model.
- A Magic Import in which every AI request failed ends with the error. Before, an import with many fields ended as done, without values. An answer from Anthropic or OpenRouter that was refused, cut off or broken off by an error now counts as failed.
- A Magic Import in which some AI requests failed says so and names the fields that could not be read. A button reads them again. Before, they looked like fields that are not in the document. The audit report counts them too. A value that is typed in while fields are read again is kept
- After the preview, Magic Import sends only the text passages that the preview shows. Before, a few words around each passage went along unseen, and reading a field again, or cancelling a running import, could send text from the whole PDF. So text that the user had removed or changed could still go to the AI service
- Cancelling a running Magic Import stops it at the next step and leaves no files on the server. Before, it ran to the end, and its result with text and values from the document stayed there for good. The daily cleanup now also removes such files from earlier imports
- A server that is configured for Anthropic, OpenRouter or a local AI without a model uses the default model of that provider. Before, it asked for the preset OpenAI model
- Only an admin can select the Magic Import provider outside development, as on the settings page
- Selecting the local AI never saves a cloud provider instead when the local AI cannot be reached
- A crash while the LLM settings are saved no longer leaves a damaged file, and a damaged file no longer replaces the server configuration with fixed values. A file that cannot be read is kept as `llm_settings.json.damaged-<number>` at the next save, because it may hold API keys. Delete the copy once the keys are entered again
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

- Integers beyond 2^53 were rounded in the browser and written back changed when a template or product was saved, even when the value was not edited. `9007199254740993` became `9007199254740992`, and the largest `xs:unsignedLong` could not be saved at all. Such values now keep every digit
- Validation did not check that an `xs:long`, `xs:unsignedLong`, `xs:short`, `xs:byte`, `xs:unsignedShort` or `xs:unsignedByte` value is a whole number, or a number at all, and held the two 64-bit types to no limits. Every integer type is now checked as a whole number and against the limits of its type
- A short value such as `1e2000000` in an integer field kept the server busy for most of a minute. An integer or `xs:decimal` value is now refused before it is converted when it has more than 4300 digits before the decimal point (zeros in front are not counted) or 4300 places after it, more than 4302 characters, or an exponent beyond 400 or of more than six digits
- An `SMT/AllowedRange` qualifier with a few thousand spaces between a bracket and a number kept the server busy for seconds while a template was read. Reading it now takes time in proportion to its length, and a qualifier of more than 8664 characters is not read and bounds nothing
- A Range of an integer type or of `xs:decimal` whose ends differed only beyond 2^53 passed the order check when the minimum was the larger one
- The form marked every integer beyond ±9007199254740991 as too big, including valid `xs:long` and `xs:unsignedLong` values. It now accepts them and reports the limit of the value type instead, for a Property and for each end of a Range

### Changed
- `allowedRange.min` and `allowedRange.max` in the UI schema are strings of decimal digits instead of JSON numbers, and integers beyond ±9007199254740991 are sent as strings. See [exact numbers](docs/features/template-requirements.md#exact-numbers)
- An `SMT/AllowedRange` limit is read as an exact number or left out, for every value type. A limit written as `inf`, with underscores, in digits of other scripts, with an exponent beyond 400 or of more than six digits, or with more than 4300 digits or places bounds nothing. The server read these through a float before, as infinity or zero where they were too large or too small, and held values to that. A limit written in hexadecimal beyond 2^53 is rounded to a double for a value that is not of an integer type or `xs:decimal`, like a limit written in decimal
- `NaN` and `Infinity` are refused as `xs:decimal` values
- Integer and `xs:decimal` values are read in the digits 0 to 9 only. `1_000` and digits of other scripts, which the server accepted, are refused, as the browser already did
- Future versions of the editor’s own code use [MPL 2.0](LICENSE.txt). Previously distributed MIT copies retain their [original terms](LICENSES/MIT.txt). See the [distribution guide](docs/reference/licensing.md).
- `EXPORT_SUBMODEL_KIND=template` restores the previous export (the template with values filled in)
- The editor proposes a `urn:uuid:` identifier for each new instance instead of pre-filling the template's identifier
- Validation requires a global asset ID for self-managed entities
- Importing `app.services` no longer loads the template fetcher, the parser and the hydrator. `TemplateFetcherService`, `ParserService` and `HydratorService` are still available from it and load on first use. Supplier Studio no longer loads the classic editor's API client in the browser or its GitHub client in the service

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
