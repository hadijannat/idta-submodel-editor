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

## Identify the product instance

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

For a JSON or AASX instance export, use a unique submodel ID for your product.
If you keep the template ID, the exporter generates a new instance ID and
updates the shell links and local references to the edited submodel. If
another object already owns the requested ID, choose a different one and
export again. Repair a missing or malformed shell link in the source package.

**Review the whole package before sharing.** The form shows one submodel.
Both JSON and AASX include the other loaded submodels and concept
descriptions, even those outside the shell links. The AASX can also contain
their referenced files. Use the original package to check any read warnings,
including shortened names. Run conformance checks for the buyer's AAS version.

When deploying this change, update the web app before or alongside the API.
An older open tab can miss the package notices. Save a copy of any edits,
refresh the tab, and reopen the source package before exporting.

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
offered target in both JSON-based and XML-based AASX. Fourteen patch cases
reopen in both encodings. Six patch cases require review on the pinned sources.
Three involve changed supplemental semantic references. One changes the order
rule for a list of markings. Both Technical Data profiles from 2.0 to 2.0.1
stop before export because reading those releases drops distinct concept text
under the same language code. All six major cases also require review.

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
