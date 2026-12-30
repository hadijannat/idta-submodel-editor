# Template Operations

Manage template versions, compare schemas, and migrate data when templates change.

## Choose the release for a delivery

Check the number and patch in the buyer's request. In **Configure Instance**,
compare **Release in use** with that request before entering product data.
For example, Handover Documentation 2.0.3 and 2.0.4 are different releases.

If the version list omits the active patch, the picker keeps that patch marked
**in use**. If the list fails or takes longer than 30 seconds, choose
**Retry version list**. You can keep editing the current form while you wait.
Selecting a different release loads its schema. Save a copy of your work
before switching.

![Handover Documentation 2.0.3 stays selected when the catalogue only lists 2.0.4.](template-version.png)

## Resolve a source-dependent Classic export

Match the exact version and source digest before reusing a decision.
The [Classic export matrix](../reference/conformance.md) tests required and
expanded forms against the [pinned IDTA catalogue](https://github.com/admin-shell-io/submodel-templates/tree/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd).
A different repository or patch can have different files, IDs and rules.

### Check the referenced files

Choose **Check current references** after editing. A reference can belong to
a different submodel or to a thumbnail. Ask for the authorised content and
confirm whether the buyer requires a self-contained package. Follow the
[attachment review](../reference/api-endpoints.md#attach-files-in-classic)
before replacing any path or changing its declared file type.

| Release | What needs a decision |
| --- | --- |
| `02001@1.0.3` | The module requires an embedded MTP. Check whether the assembly uses the same package. Obtain the approved `.mtp` and the seven documentation files. A linked alternative needs a separate agreement. |
| `02005@1.1.2` | Review all seven simulation references. Recheck the attachment list after replacing the model, parameters or supporting files. |
| `02009@1.0.2` | Obtain the intended version of `Opc.Ua.Di.NodeSet2.xml` from the supplier. Check that the NodeSet matches the product. |
| `02012@1.0.2` | The drawing has an SVG path and a PDF declaration. Confirm the intended format and the companion XML. Renaming a file does not convert it. |
| `02027@1.0.2` | Request the missing PAC4200 JPEG. A result for `02027@2.0.1` does not apply to this earlier release. |
| `02029-1@1.0.2` | The package declares PNG for an existing JPEG thumbnail. Review the image and confirm a type correction only if the stored bytes are the intended image. |
| `02035-4@1.0.2` | Obtain the intended Technical Data cover PNG or a corrected source package. |

Studio checks the whole package before a buyer handoff. Its current limit is
128 supplementary parts. In the full synthetic case for `02062@1.0`,
Classic included 250 files and Studio stopped both AASX formats. The
required-only sample carried no files. Count the parts in your own package
and agree the delivery scope with the buyer before exporting. Keep every
required file and its reference together.

### Review a simulation handoff

For `02005@1.1.2`, keep the provider’s exact model file or an agreed link
to it. The example uses a CSV path and `text/plain` for `QualityMetricFile`.
The field notes and the [quality table](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Provision%20of%20Simulation%20Models/1/1/IDTA%2002005_Template_ProvisionOfSimulationModel.pdf#page=29)
describe an AutomationML evaluation. Ask the provider for the correct
document and media type. Changing the extension cannot convert the data.

The `InitStateMethod` example combines two suggestions.
[Table 26](https://github.com/admin-shell-io/submodel-templates/blob/e629f8ecfa05253b0e3b3e9aa1e2307404855bdd/published/Provision%20of%20Simulation%20Models/1/1/IDTA%2002005_Template_ProvisionOfSimulationModel.pdf#page=32)
distinguishes a model with no states from a model initialized through a user
interface. Enter the actual method. Check whether each initialization,
parameter and documentation file is needed before clearing its path.
The editor keeps the source suggestion and reports both discrepancies
when it finds them in a version 1.1 template.

### Review a saved example

The example can contain data even when a saved form omits a field.
Reopen retained list items before exporting. In `02036@1.0.1`, for example,
the recommended item may retain four technical data sections and a
conformity declaration. Complete the required value in each retained section.
In `02048@1.0.1`, each retained pre-alert needs a duration. Remove a row only
when it is unnecessary and the list allows removal.

In Handover Documentation (`02004@2.0.4`), a list of document references
can be optional even though a present list needs at least one entry.
See [Table 14](https://industrialdigitaltwin.org/en/wp-content/uploads/sites/2/2025/07/IDTA-02004-2-0_Submodel_Handover-Documentation.pdf#page=16).
If you clear the last row, a new instance leaves out the list. Check for
links to the list or its entries first. If you skip the field, its
example rows can remain. Review the saved language and its identifier
separately before delivery.

In `02020@1.0.3`, check each composition separately. Add a second
`CapabilityComposedOf` link if an older draft has only one. Supply both
ends of every link and confirm that each target is the intended capability.
In `02026@1.0.3`, check the coordinate system both on the geometry and in
its bounding box. A populated orientation list needs three vectors. Verify
the direction and order with the model supplier. The editor cannot infer
them from one example row.

If the steel specification in `02032@1.0.1` is used, choose one product
shape. Clear other shapes before exporting. An instance includes the chosen
shape. An unfilled alternative with an edited reference or an incoming model
link requires review before it can be dropped.

### Resolve the meaning of a shared identifier

One selected definition will apply to all uses of its ID. Compare the field
paths in the form and check the full source for additional uses. When the
same option occurs more than once in an IEC value list, the form can offer
one menu item. Check each source entry shown under the definition. Count
entries from 1. Compare the parent definition's SHA-256 if two value lists
have the same concept ID. Ask the publisher for separate identifiers if
different fields need different meanings.
Keep the [review receipt](../reference/api-endpoints.md#review-conflicting-concept-definitions)
with the source and delivery. Keep the buyer's approval separately.

| Release | What to compare |
| --- | --- |
| `02048@1.0.1` | The remaining-life condition and the definition named `ConditionName` share an ID. Check the distinct semantic ID on the child property. |
| `02049@1.0.2` | Entries 14 and 18 of 21 in `GPS_Type` use the same ID for `Concentricity`. The German text differs between the two available definitions. Confirm which meaning fits both entries. |
| `02050@1.0.1` | Ten disputed IDs affect 21 fields. Compare the allowed codes, data types and requirements at order, line item and partial delivery level. Account for 19 identical repeats separately. |
| `02060@1.0.2` | Check the hyperparameter collection and its example property. Review the additional ID shared by a concept and the source submodel. One other concept ID ends in a space. Keep the published spelling and choose a distinct ID for a copy. |

### Ask for a corrected source

For `02026@1.0.3` and `02045@1.0.2`, the single-letter coordinate names
occur both on properties and in concept descriptions. AAS 3.1 applies
[AASd-002](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/common.html).
Agree on the target version with the receiver. For 3.1, request names and
references that meet the rule and test the receiving application. The 3D model
in `02026` also needs its cover PNG.

For `02035-5@1.0.2`, confirm the state-of-charge unit or unit ID and the
empty symbol with the publisher. For `02035-6@1.0.2`, request a nonempty
preferred name and a resolution for the shared shell and concept ID.
Also review each battery material and hazardous substance location.
Where a choice applies, use either a component name or a component ID.
The example can contain both. Choose the correct one for the product.
Do not infer missing data from a previous version.

In the older drive template `02021@1.0`, four measures lack both a unit
and a unit ID. Review `MassInertiaRatio`, `OperatingDaysPerYear`,
`FrictionCoefficient` and `Efficiency` with the publisher. A symbol alone
does not satisfy [AASc-3a-009](https://industrialdigitaltwin.io/aas-specifications/IDTA-01003-a/v3.1.1/changelog.html).
If a later release is acceptable, check each definition and type before
migrating. Do not copy a unit across releases based on an identifier alone.

After a replacement, reopen the exact source, review the saved choices and
[check the requested format](../reference/api-endpoints.md#choose-the-encoding-inside-aasx).
Verify the downloaded bytes with the intended receiver. A local comparison
alone cannot confirm that the buyer accepts the result.

### Inspect a Time Series operation

The optional Time Series Data 1.1.3 packages with operations declare eight
variables across `DeriveSegment`, `ReadSegments` and `ReadRecords`. Open the
operation and check the variable names, directions and declared types.
Classic preserves the source declarations. It cannot run an operation or
edit its variables. An expanded example still reports this limitation.

### Review source references

A model can reopen while a reference still points to the wrong type or uses
a different spelling. Review these source warnings separately from format
validation. They leave the source keys and values unchanged.

- In `02036@1.0.1`, two value IDs name a Submodel where the local objects
  with those IDs are ConceptDescriptions. Confirm the intended key types.
  The same check applies to a submodel's semantic ID in `02006@4.0`.
- Check each affected relationship against its own collection. In
  `02075@1.0.2`, three final keys start with lowercase letters while the
  property names start with uppercase letters. Confirm each target with
  the publisher. Keep the parent path and zero-based list index intact.
- In `02004@2.0.4` and `02035-2@1.0.2`, the property example and the
  embedded dictionary both say `en` but use different value identifiers.
  Check the note below the property and ask for an authoritative pair.
  This check compares only identical text with an unambiguous single-key
  reference. It makes no assumptions about external dictionaries.

See the [AAS reference model](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/referencing.html)
for key types. The editor does not fetch remote targets to perform these checks.

### Change a code and its value ID together

In `02036@1.0.1`, changing the notification type from `PCN` to `PDN`
leaves the previous value ID in the draft until you decide what to do.
Choose **Use template value ID** to attach the dictionary entry for
`PDN`. Check the milestone classification independently. If your trading
partner allows a value without an ID, choose **Remove value ID**. Save
the draft, reopen it and validate before export.

The editor offers a replacement only for an exact match in a single,
unambiguous source list. It keeps existing identifiers on unchanged
fields, including the references that need publisher review. When the
concept has changed or the displayed value is absent from the list,
confirm the correct meaning with the publisher.

In the handover documentation templates `02004@2.0.4` and
`02035-2@1.0.2`, the property and its embedded list give two different
identifiers for `en`. The original pair stays available for inspection.
If you change the language, remove the old value ID when the receiving
profile permits that. Returning to the original text lets you choose
**Restore source value ID**. The editor cannot determine a replacement
from the conflicting list. Confirm the intended code with the publisher
before delivery.

## Identify the product instance

Record the catalogue status, template name, version and package SHA-256
together. For example, the published IEC 81346 extension and the deprecated
base template both have a release labelled `02011@1.0`. Use the source
folder and the checksum to distinguish those two packages.

For a package with several submodels, check the name shown in the form before
editing. The classic editor uses the first shell's links to choose a submodel.
Among linked submodels, it prefers identifiers containing
`SubmodelTemplate` (case insensitive). It breaks ties by sorting identifiers
alphabetically. Without a matching link it applies the same preference across
the package. A malformed shell link produces a warning. You can still inspect
the readable model, but you must repair the link before exporting.

The PDF shows the edited submodel even if you change its identifier.
Supplier values appear as plain text. The renderer does not fetch files or web
resources, so keep any custom report layout self-contained.
It includes asset details from the first shell that links to that model.
When no shell links to it, those details are omitted.

If the server is set to export templates, **Configure Template** opens with
the original submodel ID. A template with no parent starts with an empty
template ID. For an approved copy, supply a new unique submodel ID and
review its shell links. Reopening a draft retains your saved identifiers.
Check them before exporting. A full reset restores the source defaults.

New browser saves and migration copies record the export mode when the
server declares it. If the server switches modes, reopen the saved copy
in its original mode. You can still download the saved form values for
review. A legacy draft with shell or asset fields needs instance mode.
Keep the original file and its attachments with the draft.
Changing the ID leaves any disagreement about the meaning unresolved.
On a revision switch, only a verified file selection transfers. Check the
paths and the content after each switch. Reopening the same template
again can require selecting the files again.

For a JSON or AASX instance export, **Configure Instance** proposes
different IDs for the shell, asset and submodel. Use distinct IDs from
your own namespace. Reusing the template's submodel ID with explicit
shell or asset fields blocks export. Review any specific asset IDs that
the product will inherit.

Older API clients can omit all shell and asset fields. On that path,
the exporter assigns a new ID if the submodel still has its original ID.
The shell links and local model references follow the edited submodel.
Repair ambiguous or malformed ownership links before exporting.

**Review the whole package before sharing.** The form shows one submodel.
Both JSON and AASX include the other loaded submodels and concept
descriptions, even those outside the shell links. The AASX can also contain
their referenced files. Use the original package to check any read warnings,
including shortened names. Run conformance checks for the buyer's AAS version.

### Upgrade a running editor

1. Ask authors to save their drafts and retain the original source and
   attachment files. Finish outstanding downloads and close old tabs.
2. Update the API and web app together. Keep the two versions paired on
   every server during deployment and rollback. An earlier API can return
   a successful download while silently keeping the original event settings.
3. Refresh the browser and reopen the intended source release. Check the
   saved values before you export. If the editor cannot confirm that the
   service understands the form, keep the draft. Check the web app, API
   and proxy configuration before retrying.
4. Review earlier submissions that now return HTTP 422. Supply missing
   answers for retained rows or intentionally clear optional rows. Review
   repeated links, orientation vectors, coded values and competing shapes
   with the author. Work from a copy and keep the original answers.

A refresh cannot repair earlier downloads. Compare the direction, state,
topic and intervals of notification events to the saved answers. Also check
the selected steel shape and any long descriptions before delivery.

## Overview

Template Operations provides tools for:

- **Version Comparison** — Structural diff between template versions with breaking change detection
- **Recipe Migration** — Auto-migrate Smart Mapper recipes when templates change
- **Form Data Migration** — Migrate in-progress form data to new template versions
- **Local Template Import** — Import custom AASX files as local templates

---

## Version Comparison

Compare two template versions to identify structural differences:

```
Template A (v2.0.0)          Template B (v2.1.0)
├── ManufacturerName         ├── ManufacturerName
├── ProductDesignation       ├── ProductDesignation
└── SerialNumber             ├── SerialNumber
                             └── BatchNumber (NEW)
```

### Diff Categories

| Category | Description |
|----------|-------------|
| `added` | New elements in the target version |
| `removed` | Elements no longer present |
| `modified` | Elements with changed type, cardinality, or semanticId |
| `renamed` | Elements with same semanticId but different path |

### API Usage

```bash
curl -X POST /api/template-ops/diff \
  -H "Content-Type: application/json" \
  -d '{
    "source_template": "DigitalNameplate",
    "source_version": "2.0.0",
    "target_template": "DigitalNameplate",
    "target_version": "2.1.0"
  }'
```

---

## Recipe matching algorithm

Smart Mapper recipes use three matching phases.

### Phase 1: Exact Path Match

Elements with identical JSON paths (e.g., `Nameplate.ManufacturerName`) are matched directly.

### Phase 2: Semantic ID Match

Elements with the same `semanticId` are matched regardless of path changes. This handles renamed or reorganized elements.

### Phase 3: Fuzzy Matching

For remaining unmatched elements, the system applies:

- Path similarity (Levenshtein distance)
- Label/idShort similarity
- Type compatibility scoring

Each fuzzy match includes a confidence score (0.0-1.0).

---

## Recipe Migration

When a Smart Mapper recipe references a template that has been updated, migrate the recipe to the new schema:

```bash
curl -X POST /api/template-ops/migrate-recipe \
  -H "Content-Type: application/json" \
  -d '{
    "recipe_name": "my-csv-mapping",
    "target_template": "DigitalNameplate",
    "target_version": "2.1.0"
  }'
```

### Migration Report

```json
{
  "migrated_mappings": 15,
  "exact_matches": 12,
  "semantic_matches": 2,
  "fuzzy_matches": 1,
  "unmapped": 0,
  "warnings": [
    {
      "original_path": "Nameplate.OldField",
      "matched_path": "Nameplate.NewField",
      "confidence": 0.85,
      "reason": "fuzzy_match"
    }
  ]
}
```

---

## Form Data Migration

Choose **Template Operations → Migrate Artifacts → Current Form Data** in
the classic editor. Select another release of the same guide and run
**Compute Migration**. Each named child stays under its parent. Each list
row keeps its position, including nested rows, ranges and empty collections.
The recipe matching algorithm above applies only to recipes.

**Matched paths** measures how many submitted nodes have a compatible
destination. Even a complete match can still fail export. Before offering
**Apply Migration**, the server validates the candidate, writes an AASX,
reopens it, compares submitted values and checks the contents and media types
of the original supplementary files. External web links are checked as
references only. The server never downloads the linked documents for this check.

Choose **Download migration report** to keep a list of the paths, release
fingerprints and reasons for manual review. This report omits field values.
A changed unit, meaning, type or parent, an ambiguous path, an unsupported
repeat or a failed export keeps the original open. Resolve those differences
in a separate draft. Check the buyer's acceptance rules separately.

When you confirm a verified preview, the editor checks the selected release
and the current draft again. It saves both revisions in this browser before
switching the release and its form together. An inherited Template ID changes
to the destination ID shown in the preview. A custom ID requires review.
The instance ID stays with your product. **Saved migration drafts** lets
you restore a revision, including after reload. Restoring saves the draft
you are leaving. These copies contain product data. Remove them when they
are no longer needed, especially on shared computers. A storage error or a
different package at the selected version blocks the switch.

### Files and review history

When you choose **Compute Migration**, the browser sends the selected files
to the editor service so it can check their paths, media types and exact bytes
against the exported package. Proceed only when the service is approved for
those files. The browser checks the selection again before switching. In the
same open form, the selected files follow a verified switch or matching rollback.
If you replace a file, compute a new preview.

Saved revisions keep the form, package fingerprints, matched path count and
selected file paths, types and SHA-256 digests. The download includes digests
and field paths. Both exclude the selected file contents and local filenames.
A digest may still identify a known document. Treat these records as private.
Keep the original files separately and reattach them after reopening the browser.
The local review history records an editor action. It cannot establish the
identity or authority of the reviewer.

### Record a held migration

A change of numeric major version requires a separate draft, even when the
submitted paths all match. For a deprecated catalogue entry, the form wizard
can offer a published line with the same exact name, IDTA number and part
when the entries are unambiguous. That comparison is for review only.

1. Choose **Compute Migration**. If the source fingerprint has changed, reload
   the intended source and check the draft before starting another review.
2. On a held preview, read every group and expand its additional findings.
   Choose whether to keep the affected paths on the current release, re-enter
   them in a separate draft or ask the template owner. Refer the group to its
   owner if individual paths need different decisions.
3. Enter a decision reference such as a ticket ID. Keep the reviewer, reasoning
   and approval in the site's restricted change register. Leave names and
   product data out of the reference. Choose **Download decision** and keep
   the unedited file with **Download migration report**.
4. To check a saved record, open the same draft with the same attachments,
   compute the same comparison and choose **Check a saved decision**. Compare
   the reference and the listed actions with the change register.

Both actions repeat the preview on the editor service with the draft and
selected files. The browser checks that the current selection and both
releases still match. The reference and decisions stay on the device.
The record is limited to 2 MiB. It includes field paths, release and file
fingerprints and a checksum. The checksum detects accidental edits. Someone
can produce a different record with a new checksum. Confirm authority and
authenticity separately. The decision never enables **Apply Migration** or
alters the draft. Re-enter approved changes in a new draft and validate the
new product against the buyer's order before release.

### API contract

Send the source schema's `templateSha256` as `source_sha256` to
`POST /api/template-ops/migrate-form` along with `form_data`, the source
and target template names, explicit versions and publication statuses.
The response includes `value_migrations`, `migration_coverage`, `warnings`,
`target_verified`, `can_apply` and the SHA-256 values of both packages.
A blocked request has a null `migrated_form_data`. A partial candidate may
be available as `preview_form_data` for inspection. This also protects
older clients that omit the fingerprint. An unreadable release or malformed
draft produces a structured 422 error.

Include the same optional `attachments` array as for AASX export at the
top level of the request. Putting it inside `form_data` is refused. Each
entry includes `path`, `contentType`, `sha256` and `dataBase64`. A successful
preview echoes only `path`, `contentType` and `sha256` in
`verified_attachments`. The client checks this list against the selected
files again before it activates the target.

For a held preview with explicit versions and a matching source fingerprint,
`review.sha256` binds both packages, the request, actual selected file data,
paths and findings. Each entry in `review.groups` associates its reason and
affected paths with zero-based indexes in `warnings`. The groups cover all
warnings and all unmapped paths. `review.selected_file_sha256s` lists the
submitted hashes. Only `verified_attachments` on an applicable preview can
authorize carrying files across a switch.

### Reproduce the migration audit

Use a local copy of the IDTA submodel templates at the commit in
`backend/app/services/studio/resources/idta-catalogue.json`. From the project
root, run the following command with the backend test dependencies installed.

```bash
PYTHONPATH=backend python backend/scripts/audit_draft_migrations.py \
  /path/to/submodel-templates --report /tmp/draft-migrations.json
```

The audit checks source hashes, tests required and populated drafts for
each consecutive pair and repeats the battery and passport cases with
multiple rows. It fails on an unreported path, a changed mapped value or
an unsafe Apply decision. A review result is a recorded limitation.

For an additional instance and attachment check, run this from the same
checkout and mirror.

```bash
PYTHONPATH=backend python -m scripts.audit_instance_migrations \
  /path/to/submodel-templates --report /tmp/instance-migrations.json
```

This separate matrix covers ten published patch pairs and three major
transitions across Technical Data, Digital Nameplate and Carbon Footprint.
It submits required and expanded synthetic forms with explicit shell, asset
and submodel identifiers. It checks files where present and reopens every
offered target in both JSON-based and XML-based AASX. Thirteen patch cases
reopen in both encodings. Seven patch cases require review on the pinned sources.
Three involve changed supplemental semantic references. Both Digital Nameplate
profiles now carry the retained `Markings` row, including its required file.
Version 3.0.3 changes the ordering rule from the 3.0.2 default. Review the
markings before switching versions. Both Technical Data profiles from 2.0 to
2.0.1 stop before export because the reader loses distinct concept text under
the same language code. All six major cases also require review.

A notice that the reader kept every line of a repeated description stays
visible in the editor. It allows migration checks to continue. A lost line,
an unreadable attachment or another unresolved warning still stops the switch.

The check fails if a required scenario disappears, an expected source hold
changes or a previously verified target becomes unavailable.

---

## Version Mismatch Detection

Check if saved form data or recipes are compatible with the current template version:

```bash
curl -X POST /api/template-ops/check-mismatch \
  -H "Content-Type: application/json" \
  -d '{
    "template_name": "DigitalNameplate",
    "schema_digest": "abc123..."
  }'
```

---

## Local Template Import

Import custom AASX templates for local use:

```bash
curl -X POST /api/template-ops/import \
  -F "file=@custom-template.aasx" \
  -F "name=MyCustomTemplate"
```

Imported templates are stored in `LOCAL_TEMPLATES_DIR` (default: `./templates/local`).

---

## Configuration

| Variable | Description | Default |
|----------|-------------|---------|
| `LOCAL_TEMPLATES_ENABLED` | Enable local templates | true |
| `LOCAL_TEMPLATES_DIR` | Directory for local AASX files | ./templates/local |

---

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/template-ops/diff` | Compare two template versions |
| POST | `/api/template-ops/import` | Import AASX as local template |
| POST | `/api/template-ops/migrate-recipe` | Migrate Smart Mapper recipe |
| POST | `/api/template-ops/migrate-form` | Migrate form data |
| POST | `/api/template-ops/check-mismatch` | Check version mismatch |
| POST | `/api/template-ops/schema-digest` | Compute schema digest |

---

## See Also

- [Smart Mapper](smart-mapper.md) — Uses recipes that can be migrated
- [Configuration Reference](../reference/configuration.md)
