# API Endpoints Reference

Swagger UI is available at `/api/docs` and ReDoc at `/api/redoc` when backend `ENV != production`.

## Security Model

- If `OIDC_ENABLED=false`, API routes are effectively unauthenticated by default.
- In `ENV=production`, startup requires `OIDC_ENABLED=true` unless `ALLOW_INSECURE_PROD_AUTH=true` is explicitly set.
- If `OIDC_ENABLED=true`, bearer-token authentication is enforced on routes that depend on current-user validation.
- `PUT /api/settings/features` requires admin privileges when `ENV != development`.
- Expose `/health*` and `/metrics` only on private networks or behind gateway auth/allowlists.

## Supplier Studio

Studio uses JSON responses. Protect the entire `/api/studio/` path at the gateway in shared deployments. These routes have no current-user dependency. The [configuration notes](configuration.md#compose-profile-notes) describe the development defaults.

### Select a release

| Request | Response |
| --- | --- |
| `GET /api/studio/catalogue` | Snapshot commit and release lines under `entries`. Each release includes file hashes, inspection results and the classic and buyer ZIP checks. |
| `GET /api/studio/templates?guides=v6` | An object keyed by guide code. Five quick starts contain an `environment`. The other 72 entries include a `planSha256` for loading the plan on demand. |
| `GET /api/studio/guides/{code}` | Raw JSON for an installed plan. Verify the SHA-256 of the response bytes against `planSha256` before parsing. A quick start or unknown code returns 404. |

Use the returned code verbatim as one URL-encoded path segment. A single IDTA number can have several versions or two templates in one release. The source digest `sha256` and the plan digest `planSha256` identify different files. The [release index](studio-guides.md) links to the original files.

To inspect the catalogue, summary and plan separately, run these commands in a shell with curl. They save the responses in a new temporary directory and print the filenames. See the [Python example](https://github.com/hadijannat/idta-submodel-editor/blob/main/README.md#inspect-the-api) to check the plan against the client digest.

```sh
(
  set -eu
  studio=http://localhost:8000/api/studio
  work=$(mktemp -d "${TMPDIR:-/tmp}/studio.XXXXXXXX")
  curl -fsS "$studio/catalogue" -o "$work/catalogue.json"
  curl -fsS "$studio/templates?guides=v6" -o "$work/templates.json"
  curl -fsS "$studio/guides/02017%401.2.2" -o "$work/02017-1.2.2.json"
  printf '%s\n' "$work"/*.json
)
```

The `guides` value selects a client contract. The bundled snapshot returns 3 entries for `v1` (also the default), 5 for `v2`, 17 for `v3`, 35 for `v4`, 58 for `v5` and 77 for `v6`. A server that predates a requested contract may reject the version. Upgrade the backend before the UI and keep their installed resources together.

### Author a buyer request

[Design requirements](../features/supplier-studio.md#design-buyer-requirements) uses these endpoints without a JSON editor. The Studio client verifies the SHA-256 of each field response before offering its choices. Regenerate the client contract with the guide compiler when changing the catalogue. Keep the matching client and API together. A proxy that rewrites the response JSON can invalidate the digest.

Buyer schema v2 defines a versioned set of requirements. The guide contract above determines which templates the service can resolve. Each request carries the exact selection so an upgrade cannot silently redirect a rule to another release.

| Route | Contract |
| --- | --- |
| `GET /api/studio/requirements/schema` | Read the JSON Schema for a v2 request. It describes the file structure, allowed operators and operand counts. |
| `GET /api/studio/requirements/fields/{code}` | Use a code from `templates?guides=v6`. The response contains `guide`, `version`, `releaseHash`, `sourceSha256` and the ordered `fields` array. Works for quick starts and published plans. |
| `POST /api/studio/requirements/validate` | Send a complete request as `application/json`. The service validates its structure, guide identities and field rules. A successful response contains the checked request. The service stores nothing. |
| `POST /api/studio/requirements/issue` | The designer checks the same v2 request before download. This endpoint also refuses a required BaSyx 2.1 read of AAS 3.0 XML in AASX (422). Choose AASX with JSON or agree on AAS 3.1. Existing orders can still be opened and checked through `/requirements/validate`. Delivery still requires every check in the original order to pass. |

To try a bilingual requirement on Digital Nameplate, run this example with Python 3 and a local server.

```python
import json
from urllib.request import Request, urlopen

api = "http://localhost:8000/api/studio/requirements"
with urlopen(api + "/fields/02006", timeout=10) as response:
    fields = json.load(response)
guide = {key: fields[key] for key in ("guide", "version", "releaseHash")}
guide["rules"] = [{
    "field": "ManufacturerName", "operator": "languages", "values": ["de", "en"],
    "severity": "required", "scope": "every", "note": "Provide both translations."
}]
profile = {
    "schemaVersion": 2, "name": "Valve procurement", "version": "1.0",
    "template": "any", "target": "3.1", "format": "aasx-json",
    "languages": [], "require": ["reader"], "guides": [guide]
}
request = Request(api + "/validate", json.dumps(profile).encode(),
                  {"Content-Type": "application/json"})
with urlopen(request, timeout=10) as response:
    assert json.load(response) == profile
```

Copy the exact `field` string from the catalogue. It identifies the entire position, including anonymous rows such as `Markings[].MarkingFile` and named alternatives such as `AutomationMLAttributeAndInterfaceList[onOff].onOff`. The service treats the string as an opaque key. `releaseHash` covers the source and its guide identity, including the plan digest when applicable. It identifies the guide and provides no proof of buyer identity.

A field exposes its operators, source labels, semantic ID, AAS type, optional value type, unit, choices, bounds and repetition metadata. A missing minimum means the source does not declare one. A missing maximum gives no fixed upper bound. An empty operator list excludes a position from authoring. In 02021 the published text choices conflict with the numeric type of `MovingPart`.

| Operator | Required `values` |
| --- | --- |
| `present`, `https` | An empty array. Require populated content or an HTTPS address respectively. |
| `equals`, `oneOf` | One exact string or a set of exact choices. Preserve leading zeros, case and significant spaces. |
| `between` | Two numeric strings in ascending order, inclusive and in the field's own unit. |
| `languages` | Up to 12 language tags such as `en` or `de-DE`. Each translation needs text. |
| `mediaTypes` | Exact lowercase types such as `image/png`. File and attachment checks still apply. |

Each selected guide is required. Check each matching submodel independently. Within it, `every` requires the field in every applicable row, including a failure for a missing group or an empty list. With `any`, one complete occurrence suffices in that submodel. Required alternatives can occupy different branches only under a repeated parent when both rules use `any`. A second submodel cannot supply missing values in the first.

Use `required` for blocking conditions and `recommended` for advice. Keep the buyer's note within 280 characters. The top-level `languages`, `template` and `require` retain the v1 package and Digital Nameplate conventions. A request can select up to 77 distinct guides and 256 field rules, one per field per guide, within 64 KiB of UTF-8 JSON. Use AASX for the independent reader or embedded files.

The authoring checks catch conflicting CAN mapping methods, mismatched constraint types, excluded required calendar variables and selections that cannot preserve the requested original definitions. They do not prove that a complete product satisfying every requirement exists.

A request check alone does not test a product. Supply the checked request as `buyer` when you [review a product](#review-and-deliver). The authoring endpoints return 404 for an unknown catalogue key, 413 for an oversized body, 415 for another media type, 422 for invalid requirements and 503 for damaged guide resources.

### Open a file

Send one `multipart/form-data` field named `file` to `POST /api/studio/open`. Choose the `purpose` query parameter explicitly when opening a source or a transfer package.

| Purpose | Input and result |
| --- | --- |
| `open` (default) | Inspect AASX, JSON or XML and return the environment, file parts and source information. |
| `source` | Read CSV, XLSX or PDF source data. For CSV, set `separator` to `comma`, `semicolon` or `tab` when needed. |
| `attachment` | Check the filename and media, then return a file part. |
| `request` | Validate a buyer request in JSON. |
| `draft` | Restore a Studio JSON backup. |
| `delivery` | Check a buyer ZIP and its receipt. Let the recipient decide whether to reuse the enclosed request. |
| `plant` | Inspect an AutomationML `.aml` project for the element picker. Projects over 2,000 eligible elements require manual references. |

Clients that display all v2 rules must add `buyerSchema=2` when opening a request, draft or delivery. Omitting this parameter keeps v1 behaviour and returns 422 if the file contains a v2 request. Both versions use the same 64 KiB limit for a standalone request. A restored draft carries no previous approval.

The browser's **Find by local file** comparison stays on the device. Calling `/open` sends the file to the configured backend.

### Map a finished product to a Catena-X part type

`POST /api/studio/part-type` accepts one multipart file field `file`, an AASX up to 20 MiB or a JSON or XML file. The model itself may have up to 6 MiB. The query parameter `target` is `3.1` or `3.0` and applies to JSON. `language` picks the language of the name if the product states several. The answer holds the digest of the file, the `payload` of the released model or null, the reason for every unresolved value and every value left out. See [Catena-X part type](catena-x-part-type.md). Nothing is stored or sent on.

### Inspect a received delivery

`POST /api/studio/inspect` accepts exactly two multipart file fields. The buyer supplies `original`, a v1 or v2 JSON request up to 64 KiB, separately from `file`, a single product up to 20 MiB or a single-product Studio buyer ZIP up to 22 MiB. The server upload limit and the existing archive, model and attachment limits still apply. The service stores no draft or selection.

Run this example from the repository root with the [five-rule pump ZIP](../features/supplier-studio.md#fulfil-a-versioned-field-checklist) saved as `delivery.zip`.

```sh
curl --fail-with-body --silent --show-error \
  -F original=@docs/features/pump-v2.request.json \
  -F file=@delivery.zip \
  http://localhost:8000/api/studio/inspect
```

A successful HTTP request returns `studioInspection: 1` with a separate Boolean `passed` decision. Require `passed` to be true and inspect any advice. A rejected upload has no decision. Malformed multipart data can return 400, an oversized upload 413, an unsupported request media type 415 and unreadable content or inconsistent ZIP metadata 422. A missing guide release can return 503.

| Evidence | Meaning |
| --- | --- |
| `original`, `input` | SHA-256 and size of each submitted file. The browser verifies both and adds `originalSource` to its downloaded report. It uses `file` for a separate upload and `saved` for a saved request. The API and CLI omit this browser-only field. |
| `buyer`, `buyerSha256` | Validated original terms and SHA-256 of their compact server representation. |
| `requestMatch`, `enclosed` | `matched`, `different`, `missing` or `bare`. Missing or changed terms in a ZIP block the delivery. A bare product has no envelope. |
| `format`, `target`, `targetBasis` | Actual encoding and AAS version. The version comes from `xml-namespace`, `delivery-report` or `buyer-request`. |
| `sha256`, `size`, `parts` | Received product bytes and attachment metadata. An enclosed product has a separate digest from the ZIP. |
| `requirements`, `issues`, `omittedIssues`, `reader` | Ordered v2 guide and rule outcomes, prioritized findings, omitted count and independent AASX read-back. Errors precede warnings, with buyer findings first within each severity. At most 150 detailed findings plus a reader result are returned. |

The service checks the product against the buyer's original terms. It uses no sender verdict as proof and never re-exports the product. A successful response is unsigned. See [the inspection workflow](../features/supplier-studio.md#inspect-a-delivery-against-your-order) for scope and retention.

### Inspect a delivery against separately agreed quantities

`POST /api/studio/inspect-quantities` accepts exactly three multipart files.
Use the retained request JSON in `original` (64 KiB), the single-product
buyer ZIP containing AASX in `file` (22 MiB), and an independent
[quantity agreement](offline-inspection.md#additional-check-for-agreed-quantities)
in `agreement` (64 KiB). In managed Studio the `inspect` role is required.
Keep the request bytes unchanged. The agreement identifies the file by hash.

```bash
curl -F original=@order.request.json -F file=@order.buyer.zip \
  -F agreement=@order.quantities.json \
  http://localhost:8000/api/studio/inspect-quantities
```

A completed HTTP 200 response has `studioQuantityInspection: 1`. Require the
**top-level** `passed` to be true. Its `inspection` is the ordinary report.
Its `quantity` is the offline verifier's `quantityCheck: 1` result. The ordinary
report can pass while a unit is wrong. The combined decision must then fail.
The two reports share a timestamp and the exact request, input and product
hashes. The quantity result also includes the agreement hash.

A missing or incompatible reader, a failed ordinary inspection or a
different enclosed request prevents the quantity comparison. The quantity
result then records `inspection-or-reader-failed`. Item failures use zero-based
indexes in the agreement. An asset mismatch applies to the whole agreement.
Treat refusals, unavailable services, missing fields and unknown versions
as unresolved. Never fall back to the ordinary check for an order that
requires the agreement.

### Review and deliver

Send `application/json` to `POST /api/studio/review`. Use the `kind` query parameter to select the operation. Supply up to 5,000 other catalogue identifiers in `otherIds` to check for collisions.

| Kind | Request and result |
| --- | --- |
| `product` (default) | Send an `environment` with its `files`, optional `buyer`, `target` and `format`. Check `ready`, `issues` and `reader` in the report. A ready report includes base64 `data` and `sha256` for the product. |
| `delivery` | Resubmit the product with `expectedSha256` from the ready report. For v2 include `expectedBuyerSha256` from that same report. Studio repeats review and rejects a changed file or request. The result includes base64 ZIP `data`, its `sha256` and the product's `fileSha256`. |
| `batch` | Send 1–100 products in `rows`. Check individual `products` and the successful `count`. The ZIP in `data` includes a manifest. A busy service can return 429 with `Retry-After`. |

A buyer request sets the target and format when supplied. Otherwise choose `3.0` or `3.1` (default) and `aasx-json` (default), `aasx-xml`, `json` or `xml`. HTTP success alone does not establish readiness. See [how to read the checks](../features/supplier-studio.md#how-to-read-the-checks).

Keep the original request body with the report in the trial's restricted
record. A single-product report with `ready: false` includes
`reviewInputSha256`, the SHA-256 digest of the submitted HTTP body, including
whitespace. This identifies the exact attempted review. A malformed request
can fail before a review report exists.

To reproduce a delivery, preserve the order of keys in the reviewed model.
Sorting a JSON object can leave the values unchanged while changing the bytes
of the JSON inside the AASX. For a ready report, retain the exact delivered
file and verify its `sha256`. Compare the buyer request separately with
`buyerSha256` when present. Keep the original result and record a new review
if the file changes.

#### Evaluate a v2 request

A product review applies the package terms and field rules alongside the usual model, template, identity, attachment, round-trip and independent reader checks. Every selected guide needs a matching submodel. Studio resolves fields in their declared groups and checks the value type and semantic target before comparing values. For a populated group with a field plan, at least one declared member must have content. A manufacturing variable in 02066 needs its `currentValue`. A fixed key, a comment or an unrelated custom field cannot supply that measurement.

The report includes `buyerSha256`, the SHA-256 of the compact UTF-8 request written to the delivery ZIP. After the model can be read, `requirements` lists each `guide`, its number of `matches` and the results in rule order.

| Rule result | Interpretation |
| --- | --- |
| `field`, `passed` | The catalogue key and the outcome across all matching submodels. A missing guide fails its rules even with zero checks. |
| `checked`, `satisfied`, `missing` | Occurrences inspected, occurrences passing and absent positions. A missing path contributes one failed check. The totals combine submodels. Read `passed` for the decision within each submodel. |
| `path` | First failing location on an unmet rule. An empty string is possible for a missing guide. |

An unmet recommendation leaves a warning. A missing guide or failed required rule blocks delivery. Always read `ready` before using a product. Batch reviews keep separate results and include only ready files. They can reuse up to eight identical validated requests for the duration of a single submission.

Opening a delivery verifies the product and the enclosed v2 request against their recorded digests. The ZIP and its receipt are unsigned. A sender could replace the request and recompute the receipt. Keep the request you issued and submit the reopened `environment` and `files` with that original request for a fresh inspection. The service discards any rule verdict supplied by the sender.

## Health and Observability

| Endpoint | Description |
|---|---|
| `GET /health` | Basic health check |
| `GET /health/liveness` | Liveness probe |
| `GET /health/readiness` | Readiness probe |
| `GET /health/startup` | Startup probe |
| `GET /metrics` | Prometheus metrics |

Security note: these endpoints should be treated as operational surfaces, not public internet endpoints.

## Public Settings

| Endpoint | Description |
|---|---|
| `GET /api/settings` | Public frontend settings (`mnestix_enabled`, `dataspace_enabled`, `magic_import_enabled`, etc.) |

## Templates

| Endpoint | Description |
|---|---|
| `GET /api/templates` | List templates (`status=published|deprecated|all`) |
| `GET /api/templates/{template_name}` | Get template metadata |
| `GET /api/templates/{template_name}/versions` | List releases of a template, newest first |
| `GET /api/templates/{template_name}/documents/{kind}` | Download a document of a release (`kind=specification\|json\|aasx`, optional `version`) |
| `POST /api/templates/refresh` | Refresh template cache |
| `DELETE /api/templates/{template_name}/cache` | Clear cached template payload |

## Editor

| Endpoint | Description |
|---|---|
| `GET /api/editor/templates/{template_name}/schema` | Get UI schema for template |
| `GET /api/editor/templates/{template_name}/schema?version={version}` | Get schema for explicit version (optional query parameter) |
| `GET /api/editor/templates/{template_name}/specification-notes` | Requirements read from the specification PDF, keyed by idShort path |
| `POST /api/editor/hydrate/{template_name}` | Hydrate to AASX |
| `POST /api/editor/hydrate/{template_name}/json` | Hydrate to JSON |
| `POST /api/editor/upload` | Upload and parse AASX |
| `POST /api/editor/validate/{template_name}` | Validate submitted form data |
| `GET /api/editor/templates/local` | List locally uploaded templates |
| `POST /api/editor/templates/local` | Upload local template |
| `DELETE /api/editor/templates/local/{template_name}` | Delete local template |

### Submit the reviewed revision

Classic returns the SHA-256 digest of the actual AASX as
`templateSha256` in the schema. Pass the same lowercase 64-character
digest alongside `elements` and `metadata` in the form. It binds the
submission to the reviewed bytes even when another AASX uses the same
version label. A mismatch returns HTTP 422. Save the draft separately,
reload the intended release and review the differences before trying again.
An older client may omit the field. Its request has no general revision
check. Specific decisions and file inspections still require their own
source digest.

Editing a field or adding, removing or replacing an attachment invalidates
earlier validation. Classic only displays
the result for the most recent request on the current draft. A validation
service error leaves the fields available for correction. Save the draft
and retry after checking the cause. The editor also checks the draft after
the response body arrives. If the draft changed during download, review
the current values and export again.

### Operation declarations

Classic shows the input, output and combined input/output variables of
an `Operation`. Keep these declarations out of edits. Submitting
`inputVariables`, `outputVariables`, `inoutputVariables` or
`inOutputVariables`, even as empty arrays, fails form validation. Export
preserves the original variables. Saving a form never invokes an operation.

### Compatibility during an upgrade

A successful Classic JSON form request carries `Classic-Form-Version: 1`.
This covers form validation, conformance checks on a form, single and
batch exports, and hydration. This number identifies how a service reads
form edits, independently of the AAS version. A compatible response
does not certify field values or receiver acceptance.

Check the header on each successful response before consuming its body.
A load balancer can direct validation and export to different servers.
Keep the header intact through proxies and expose it to allowed browser
origins. Never add it at a proxy to a response from an earlier
service. If the header is missing or unknown, keep the edited form, check
the deployed versions and retry. For unsuccessful requests, use the HTTP
status and validation details, which do not require this header.

### Migrate earlier forms

Omitting an optional list can retain rows from the template. Validation
checks the required fields of those rows as they will appear after export.
To clear an optional list, send `{"items": []}`. Keep the selected source
row when editing or reordering. Classic honours explicit removals and
reports missing data without inventing supplier values.

In a repeated field, the main entry counts as the first occurrence.
For `[2..*]`, send that entry plus at least one entry in `occurrences`.
For a list, check both its own cardinality and its item template. A
populated orientation list with `[3]` on its item needs three `items`.
A shorter non-empty array produces `min_items`. Four rows produce
`max_items`.

An explicit empty array and an omitted field have different effects. A
new instance omits a cleared `[0..1]` list when its single row prototype
explicitly requires one or more members. For example, an empty orientation
cannot represent three vectors. A reference to the removed list or its
children, or a change to its semantic identifiers, requires review.
If the prototype permits zero rows or declares no minimum, the empty
container stays. Editing a template or an existing instance also keeps
the container. Omit the field from the request to retain its source rows.

Omit a field's `semanticId` to preserve the existing reference. When
`supplementalSemanticIds` is populated, clearing the primary ID with
`null`, an empty string or whitespace produces `required_semantic_id` at
the field's `semanticId` path. See
[AASd-118](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/common.html).

An eligible coded string property exposes `valueIdPairs`, a list of
`{value, valueId}` entries from its embedded dictionary. These options
require a one-to-one mapping and an existing identifier in that list.
For a change such as `PcnType` in `02036@1.0.1`, send the new text in
`value` and its matching `valueId` together. The server checks the
dictionary in the source package. Matching is exact and case sensitive.
An omitted ID retains the original reference. An explicit `null` or
empty ID removes it. A conflicting pair produces `value_id_mismatch`
at the property's `valueId` path. A replacement uses the global reference
from the dictionary. An unchanged pair keeps its original reference type.
Where one source label has two conflicting identifiers, the field
includes `sourceValueIdConflict: true`. Classic flags an attempt to reuse
the disputed ID with a different value as `disputed_value_id`, including
when the request omits the ID on a copied row. To keep an edited label,
send `valueId: null` for an explicit removal or supply a different ID
verified by the publisher. A different ID is an operator assertion. The
service cannot verify its meaning from the disputed list.

This check covers the available dictionary evidence for
[AASd-007](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/submodel-elements.html).
Other source warnings can still require publisher review.

A semantic ID change on one field preserves its position among the siblings.
Send updates to relationship annotations in their original order. Keep
earlier entries with their unchanged values when editing a later position.
Reordering the annotations would direct an answer to another field.
More entries than the source contains produce a `max_items` error on
the relationship's `annotations` field.

Read the schema warnings before export. Where a submodel element description
has multiple notes for the same language, Classic keeps the text on separate
lines in source order. The combined entry must fit the 1,023-character limit.
Ambiguous case variants and oversized groups hold the export. This rule
does not merge property values or concept definitions.

## Export

| Endpoint | Description |
|---|---|
| `POST /api/export/{template_name}` | Export template data (`aasx`, `aasx-json-3.1`, `aasx-xml`, `json`, `json-3.1` or `pdf`) |
| `GET /api/export/{template_name}/preview` | Template preview |
| `POST /api/export/batch` | Batch export ZIP |

### Choose the encoding inside AASX

Classic defaults to an AASX containing JSON. For an independent check before
download, select **JSON (AAS 3.1)** or **XML (AAS 3.1)** under **Model inside
AASX**. With either selection, **Export JSON** also checks the standalone
model against AAS 3.1. The default profile keeps the existing export behaviour.

| Export `format` | Download | Form verification |
|---|---|---|
| `aasx` | JSON in AASX | AAS 3.0 test engine |
| `aasx-json-3.1` | Checked JSON in AASX | AAS 3.1 SDK and BaSyx package reader |
| `aasx-xml` | Checked XML in AASX | AAS 3.1 SDK and BaSyx package reader |
| `json` | Standalone JSON | AAS 3.0 test engine |
| `json-3.1` | Checked standalone JSON | AAS 3.1 SDK |

The explicit formats request a check on the actual output bytes. The SDK
reads the entire environment, compares its round trip with the writer and
checks model constraints. A checked AASX also has to match a separate JSON
rendering of the hydrated store. A strict BaSyx read through the package
relationships checks identifiers, file paths, content types and hashes.
The comparison applies the [default instance kind](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/common.html)
when omitted. A failed model check returns HTTP 422 with no download.
An external file URL remains a reference. This process never fetches its contents.

Use the same value as `format_name` in `POST /api/conformance/check/form`.
This endpoint rebuilds the model. Check the returned `passed` flag even on
HTTP 200. The upload endpoint `/check` uses the AAS 3.0 engine.

Classic shows the original diagnostics from `aas-test-engines` 1.0.3.
If that tool cannot read the 3.1 namespace, confirm the receiver's AAS
version and use the matching reader. For a missing content type or
relationship endpoint, verify the intended file or the two targets.
For an invalid identifier or an incompatible contact field, consult the
publisher before editing names, translations or codes. Guidance leaves
the reported result unchanged.

Preserve the downloaded bytes for a separate buyer comparison of the agreed
business values and the records returned by a receiving system.

### Attach files in Classic

For a File element choose **Attach a file**. Classic keeps the selected file in
memory. When a selection changes an existing path, URL or media type, review
the current and proposed references. Choose **Use new reference** to attach the
file. **Keep current reference** or Escape leaves the form unchanged. Review
again if the form, revision or other selected files change. This step does
not convert the bytes or verify the file contents.

A field can reuse a compatible, missing path that belongs to it alone. For
shared paths, stored parts, changed file formats or changed media types,
Classic proposes a new internal path for that field. JPEG suffixes `.jpg`
and `.jpeg` are equivalent. Selecting a replacement leaves the original
source unchanged. Removing a selection keeps the edited path for correction
or reselection. The local filename stays in the browser.

Use **Check current references** to see what the form still needs. Supplying
a missing file by its package path applies to **all** references to that
path, including other submodels and thumbnails. A reported `referenceCount`
counts distinct uses of that exact path. Resolve conflicting declarations
and check the whole delivery before sharing.
The sidebar reports missing files and content type mismatches found in the
original package, including related submodels and thumbnails. Only supply files
you are authorised to send. Correct a conflicting type or unsupported path in
the form or the source. Use **Verify** after edits.

A Module Type Package and a Process Equipment Assembly template can share a
missing `MTPFile`. If Classic offers **Shared MTP file**, review the assembly ID and
confirm that both fields should use the same content. Check the other references
separately. There are two delivery options.

- **Embedded package**. Choose **Use an embedded MTP for both submodels**,
  then **Check current references** and select the approved `.mtp`. Classic
  accepts one root `Manifest.aml` or `manifest.aml` in a single-file ZIP
  using stored or deflated data. The ZIP and expanded manifest must each
  fit the 8 MiB limit. Use an ordinary single-volume archive without extra
  fields, comments, data descriptors or extra entries. The service checks
  the container and the AutomationML document and retains the original
  package bytes. Device behaviour needs a separate review. For a different
  MTP layout, obtain an approved complete AASX from the publisher.
- **Link by agreement**. If the receiver accepts a link in place of the
  embedded file, enter a plain HTTPS address ending in `.mtp` in `MTPFile`.
  Keep `application/mtp` and choose **Use this link in both submodels**.
  The service includes the address in the model without requesting its
  contents. A linked file does not fulfil an embedded delivery requirement.

Both options use `metadata.sharedMtpLink`. Send exactly `templateSha256`
from the schema, `companionId` from `sharedMtpFile` and `href` matching
`elements.MTPFile.value`. For embedded delivery use
`/aasx/mtp/package.mtp` in both places and submit an attachment under that
path with type `application/mtp` for AASX. Standalone JSON only carries
the reference. For a link, use a simple DNS hostname and path without
credentials, parameters or fragments. The service rechecks the original
pair and the submitted change. Remove a stale decision before reviewing
again. Omitting it leaves the assembly reference unchanged.

Drafts and revisions retain paths only. Reselect files after a reload, reset,
revision switch or recovery. Classic reads the selected bytes for AASX verification
and download. It never includes these bytes in form autosave, standalone JSON or
PDF. Use HTTPS or localhost for the browser digest. Keep original files separately.

For API use, submit an optional `attachments` array alongside `elements` and
`metadata`, inside each `form_data` for batches or conformance. Supply these
four fields for each selected part.

| Field | Contract |
|---|---|
| `path` | Exact package reference, for example `/aasx/files/spec.pdf`. Use a unique absolute path with simple ASCII components. |
| `contentType` | A media type matching the file suffix, bytes and AAS reference. |
| `sha256` | Lowercase hexadecimal SHA-256 of the original bytes. |
| `dataBase64` | Standard padded base64 without a data URL prefix or whitespace. |

Classic accepts new PNG, JPEG, PDF, UTF-8 TXT, CSV, JSON, XML and AutomationML
files. The reviewed MTP part above is the only supported new archive
attachment. The XML checks reject document type declarations. Format checks do not
establish the safety or business meaning of a document. Apply the site's file
review and scanning policy before sharing or opening it. Each selected file is
non-empty and at most 8 MiB. The total is at most 20 MiB and 256 files per
package. The complete JSON request, including all batch rows and base64 expansion,
is limited to the lower of `MAX_UPLOAD_SIZE_MB` and 50 MiB.

Both package encodings reject missing local parts, mismatched media types and
unreferenced uploads. For packages with local files the reader checks identifiers,
file paths, declared types and SHA-256 after writing. The default instance export
uses the strict reader. The JSON template round trip uses the template reader
to preserve unfilled entity placeholders and checks the same file bytes.
The server rejects explicit attachments on model-only downloads. A standalone
JSON file may still reference another file that must be supplied separately.

### Review conflicting concept definitions

When different concept descriptions use the same ID, the initial form has
no preferred definition for that ID. On the configuration step, compare the
differing attributes or open a full definition. Choose the definition agreed
with the buyer for every affected ID. Server validation and export use those
exact choices. Stop if none of the definitions fits the buyer's request.
Clear the choices and review again after changing the template.

For a complete read, a conflict group can include `valueListUses`. Each
match names the parent `conceptId` and its `definitionSha256`. Both
`specification` within the parent and `positions` within its value list
start at 1. Only a single matching global key in an external reference
without a referred semantic ID is listed. Inspect the package for other
kinds of reference. These positions provide context for the reviewer.
Omit them from selections and receipts.

For API clients, the schema's `conceptChoices` holds an array of groups.
Map each group's `key` to an option's `sha256` in
`metadata.conceptSelections`. Only choose an option after comparing its
`definition` with the approved version. The key hashes the UTF-8 identifier.
The option hashes its parsed, compact, key-sorted UTF-8 JSON. Both use SHA-256.
Neither hash authenticates the source. Store the source file digest separately.
Missing, unknown and stale choices fail the check. Identical repetitions are
reported and included once.

After selecting the definitions, choose **Save concept receipt** and keep the
JSON file beside the original template and the final download. Save a fresh
receipt after changing a selection. The receipt contains a format version, the
source AASX digest and the selected ID and definition digests. It omits field
values and definition text. Keep it private with the source.

From `backend`, compare a local Classic download with the original published
package and the saved choices. Use the same pinned catalogue as the editor.

```sh
python -m scripts.review_classic_choices \
  --source original.aasx --receipt concept-receipt.json --export delivery.aasx
```

The command also accepts a standalone JSON download. It exits with status 1
on a mismatch or unreadable input. It follows the package relationships for
AASX files, checks the model against AAS 3.1 and compares every delivered
definition to the exact option in the source. It leaves the original files
unchanged. The comparison records each source occurrence in order.

* **delivered** marks the first occurrence of a definition in the download.
* **unselected** marks another definition of the same ID. It remains in the source.
* **repeat** marks an identical occurrence that the original file repeats.

The counts must sum to the original inventory. A successful comparison covers
the concept inventory only. Verify the complete delivery independently and
retain the buyer's decision separately. The receipt is unsigned and grants
no acceptance or release authority. The unmodified-source audit continues to
record every omitted occurrence.

If a concept and another object use the same identifier, assign the other
object a fresh instance ID. The original concept is then restored. Rewriting
a template with that conflict unresolved would discard an object and is blocked.

### Review an empty Property list without a value type

AASd-109 requires a value type for Property lists. If the declaration is
missing and the list has no rows, Classic can propose `xs:string`. The form
lists the affected names and counts under **Check missing list types**.
Approve only when every affected list should hold text. For an API request
send the current schema's `templateSha256` in `metadata.acceptTextListsFor`.
A changed package needs a new review. When any list needs another type,
correct the source instead. Existing values never receive this repair.

If the reader lost elements or shortened an overlong name, the schema reports
`incompleteSource`. The remaining fields can still be inspected. Validation
and export stop until the original is repaired. AAS 3.1 display names retain
up to 128 characters per language.

### Keep list rows linked to the template

A list can have different fields on each row. When moving a row, keep its
`sourceItem` value with its edits. This is the zero-based row in the original
template. Provide `"new"` for a fresh copy of the first row. If a form omits
the marker, the server uses the row position for compatibility with earlier
drafts. It rejects duplicate or out-of-range markers and fields from a different
row. Changing or removing a target of an unchanged local model link also stops
the download. Review the reference and update its position in the same edit.

In an empty list that declares only `SubmodelElement` or `DataElement`, the
first new row creates a list of `Property` with `xs:string` values. Keeping
that list empty retains its original declaration. Other concrete types in an
existing list retain their own definitions. Unsupported rows stop export.

### Recover a Classic draft

On a trusted browser, Classic saves edited form values every 30 seconds or
when you choose **Save draft now**. After reopening the same template, choose
**Restore saved draft** and reselect any files before verifying. The saved
record remains available after restoration. **Delete saved copy** removes the
stored copy and leaves the current form alone. Existing work awaiting a
decision pauses automatic saves for that release.

The recovery check compares template name, version and source SHA-256. A changed
or unknown source blocks automatic restoration. **Download saved values** saves
the recorded fields for local review. This is a draft record, separate from a
deliverable AASX. A conflicting save in a second tab remains in that tab and
shows a warning. Browsers supporting Web Locks serialize draft changes across
tabs. Other browsers compare revisions before writing and can still race. Use
one editing tab when Web Locks are unavailable.

Browser storage is local to the origin and browser profile. Other people with
access to the same profile can read drafts. Use an approved profile for private
data. Drafts expire after seven days and are removed when next opened. Storage
errors are visible. Keep a separate approved backup before clearing site data
or switching devices. Studio has its own draft and backup format.

### Classic batch export

Send a JSON array of 1–100 entries to `POST /api/export/batch`. Each entry
needs a `template_name` and the same `form_data` as a single export. The
optional `format` defaults to `aasx`. Choose any of the [model formats](#choose-the-encoding-inside-aasx)
or `pdf` when the PDF service is enabled. A failed checked row stops the whole batch. Query parameters `status` and `version` apply
to the entire batch. The name `batch` is reserved for this route.

Supply a unique portable `filename` including the selected extension or
accept the default `<template_name>_<zero-based index>.<extension>`. Both
AASX encodings use `.aasx`. Names
must be single components of at most 255 UTF-8 bytes. The check compares
Unicode-normalised names without regard to case.

The response is one ZIP in request order. The combined member size before
compression may not exceed 50 MiB. A failed export stops the batch and
returns a JSON error instead of a partial archive. Processing errors identify
the one-based `detail.row`. Request schema errors use FastAPI's zero-based
array locations. Supplier Studio has a [separate review endpoint](#supplier-studio)
that can deliver successful rows alongside a manifest of exceptions.

### Assign the shell, asset and submodel together

When the template schema returns `instanceIdentity: true`, Classic proposes
three separate IDs. Replace these with approved values on the identity step.
The client keeps the IDs for a draft and proposes new ones on a full reset.
Check each ID before publishing an instance. A deterministic example is
shown below. The same metadata applies to the single and batch routes.

```json
{
  "metadata": {
    "aasId": "urn:example:shell:42",
    "globalAssetId": "urn:example:asset:42",
    "submodelId": "urn:example:nameplate:42",
    "assetKind": "Instance"
  }
}
```

The optional group becomes mandatory as a whole when any shell or asset
field is supplied. Choose `Instance`, `Type`, `Role` or `NotApplicable`.
Use a version of the [AAS metamodel](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/core.html)
and a receiver that support the chosen value. A role asset requires AAS 3.1.
Use printable identifiers of at most 2,048 characters without outer spaces.
The editor checks that all three IDs are distinct and do not reuse an
existing object or global asset ID from the source. It cannot establish
global uniqueness outside that package.

The selected submodel must have one unambiguous owning shell. A single
submodel in a package without a shell can receive a new one. Local model
links follow the new identities. Semantic identifiers, external references,
template provenance, other shells and attachments remain in the package.
If the template has additional specific asset identifiers, check them first.
Set `metadata.confirmSpecificAssetIds` to the boolean `true` only if they
apply to the new asset. A conflicting specific ID requires a corrected
source. A confirmation does not rewrite it.

Older clients sending just a submodel ID keep the original shell and asset.
Review these legacy exports before use. Explicit instance assignment is
unavailable in template export mode. The preceding rules apply to the
Classic routes and do not change signed Supplier Studio requests.

### Edit a model reference

For a multi-key reference, `referenceTargets` in the element schema shows
the prefix and the kind of its last key. The keys `value`, `first` and
`second` identify the reference field. The form only edits the last key.
A path into a list needs a zero-based position as text, such as `"0"`.
This follows [AASd-128](https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/spec-metamodel/referencing.html).
A named element instead takes its idShort. A file fragment uses its own
syntax. Validation reads the shape from the source template. A submitted
hint cannot change the path or its type. Verify that the target still
exists after reordering rows or removing elements. Syntactic validation
cannot resolve a reference into an external environment.

### What an export contains

Exports, hydration, dataspace publication and mapper output all produce a
submodel **instance** of the template:

- `kind` is `Instance`.
- Qualifiers that only make sense in a template are removed: every qualifier
  of kind `TemplateQualifier`, everything below `SMT/`, and the form and
  cardinality instructions some templates carry without that kind
  (`Cardinality`, `Multiplicity`, `FormTitle`, `FormInfo`, `FormUrl`,
  `FormTag`, `FormChoices`, `EditIdShort`, `EditDescription`,
  `PresetIdShort`, `AllowedIdShort`, `ExampleValue`, `DefaultValue`,
  `InitialValue`, `Naming`). Other qualifiers, such as `unit`, stay.
- The submodel gets an identifier of its own. The editor proposes a
  `urn:uuid:` identifier that can be replaced; a request that still carries
  the template's identifier gets a new `urn:uuid:` on every call, so send
  your own `metadata.submodelId` when the identifier has to be stable.
- `administration.templateId` names the template, unless the request sets it.

With `EXPORT_SUBMODEL_KIND=template`, a template retains its kind,
qualifiers and identifier unless you request a rename. For a schema
with `kind` set to `Template` and `instanceIdentity` explicitly false,
the browser proposes the source submodel ID and keeps the original
`administration.templateId` if present. A template without a parent
starts with this field blank. Review identifiers saved by earlier clients
before exporting. An explicit `metadata.submodelId` can name a copy.
Use the instance configuration for shell and asset ID assignments.

A new identifier needs 1 to 2,048 printable characters without outer
spaces. Classic rejects an ambiguous rename if another object already
uses that ID with leading or trailing spaces. It preserves the exact
spelling of retained source IDs. An empty submodel field in the older
submodel-only form leaves the source ID in place before mode conversion.

Only the edited submodel is converted to an instance. Both JSON and AASX
include the full set of loaded submodels and concept descriptions. AASX
also packages referenced supplementary files. A rename updates shell
links and local model references in reference elements, relationships and
events and in `Extension.refersTo` throughout the package. External and
semantic references retain their targets. A conflicting ID or a broken
shell link returns HTTP 400 on export. A PDF uses the edited submodel and
the first shell linked to it, even when a new ID changes the sort order.

Inspect the schema's `readWarnings` for source data the reader could not
preserve. [Template Operations](../features/template-ops.md#identify-the-product-instance)
explains which submodel is edited and what to check before sharing.

## Conformance

| Endpoint | Description | Auth |
|---|---|---|
| `POST /api/conformance/check` | Run AAS conformance check on uploaded AASX/JSON artifacts | Bearer token when OIDC is enabled |
| `POST /api/conformance/check/form` | Build export from template form payload and run conformance in one call | Bearer token when OIDC is enabled |

## Template Operations

| Endpoint | Description |
|---|---|
| `POST /api/template-ops/import` | Import AASX as local template |
| `POST /api/template-ops/diff` | Structural diff between template versions |
| `POST /api/template-ops/migrate` | Migration plan generation |
| `POST /api/template-ops/validate` | Validate template data against schema constraints |
| `POST /api/template-ops/schema-digest` | Compute schema digest |
| `POST /api/template-ops/migrate-recipe` | Migrate Smart Mapper recipe |
| `POST /api/template-ops/migrate-form` | [Preview a saved draft and check the exported result](../features/template-ops.md#api-contract) |
| `POST /api/template-ops/check-mismatch` | Detect version/schema mismatch |

## Tools Registry

| Endpoint | Description | Auth |
|---|---|---|
| `GET /api/tools` | List tools with metadata | No per-route auth dependency; protect at gateway/network level |
| `GET /api/tools/health` | Overall tool health | No per-route auth dependency; protect at gateway/network level |
| `GET /api/tools/manifest` | Tool manifest used by frontend (includes `schema_version`, `disabled_reason`) | No per-route auth dependency; protect at gateway/network level |
| `GET /api/tools/{tool_id}` | Tool capability report | No per-route auth dependency; protect at gateway/network level |
| `GET /api/tools/{tool_id}/health` | Tool-specific health | No per-route auth dependency; protect at gateway/network level |
| `GET /api/tools/{tool_id}/capabilities` | Tool capabilities details | No per-route auth dependency; protect at gateway/network level |

## Settings Management

| Endpoint | Description | Auth |
|---|---|---|
| `GET /api/settings/llm` | Get active provider/model configuration (keys masked) | Bearer token when OIDC is enabled |
| `PUT /api/settings/llm` | Update provider/model/threshold/OCR settings | Bearer token when OIDC is enabled |
| `POST /api/settings/llm/validate` | Validate provider credentials without saving | Bearer token when OIDC is enabled |
| `GET /api/settings/llm/models/{provider}` | List provider models | Bearer token when OIDC is enabled |
| `DELETE /api/settings/llm/api-key/{provider}` | Remove stored API key | Bearer token when OIDC is enabled |
| `GET /api/settings/features` | Read runtime feature flags | Bearer token when OIDC is enabled |
| `PUT /api/settings/features` | Update runtime feature flags | Admin required when `ENV != development` (and OIDC enabled) |

## Semantic Lookup

| Endpoint | Description |
|---|---|
| `GET /api/semantic/providers` | List semantic providers |
| `GET /api/semantic/search` | Search dictionaries |
| `GET /api/semantic/resolve` | Resolve semantic ID/IRI |
| `POST /api/semantic/apply-preview` | Preview semantic application to fields |
| `POST /api/semantic/batch-resolve` | Resolve multiple semantic IDs |

## Smart Mapper

| Endpoint | Description |
|---|---|
| `POST /api/mapper/profile` | Profile CSV/XLSX columns |
| `POST /api/mapper/auto-suggest` | Suggest field mappings |
| `POST /api/mapper/run` | Execute mapping |
| `GET /api/mapper/recipes` | List recipes |
| `POST /api/mapper/recipes` | Save recipe |
| `GET /api/mapper/recipes/{name}` | Get recipe |
| `DELETE /api/mapper/recipes/{name}` | Delete recipe |

## Magic Import

| Endpoint | Description |
|---|---|
| `POST /api/magic-import/jobs/preview` | Preview snippets/token estimate before extraction |
| `POST /api/magic-import/jobs` | Create extraction job |
| `GET /api/magic-import/jobs` | List jobs |
| `GET /api/magic-import/jobs/{job_id}` | Job status |
| `GET /api/magic-import/jobs/{job_id}/result` | Extraction result |
| `POST /api/magic-import/jobs/{job_id}/reextract` | Re-run extraction |
| `GET /api/magic-import/jobs/{job_id}/pdf` | Download uploaded PDF |
| `DELETE /api/magic-import/jobs/{job_id}` | Delete job and artifacts |
| `GET /api/magic-import/jobs/{job_id}/quality-metrics` | Quality metrics |
| `GET /api/magic-import/jobs/{job_id}/audit-report` | Download JSON/PDF audit report |
| `GET /api/magic-import/jobs/{job_id}/audit-report/preview` | Audit report preview |
| `POST /api/magic-import/jobs/{job_id}/corrections` | Submit manual correction outcomes |
| `GET /api/magic-import/analytics/correction-rates` | Aggregated correction analytics |
| `GET /api/magic-import/provider-status` | Quick provider status |
| `GET /api/magic-import/providers/info` | Provider capability details |
| `POST /api/magic-import/providers/select` | Select active provider for everyone (admin only outside development) |
| `POST /api/magic-import/health` | Trigger health check |

## Template Knowledge

| Endpoint | Description |
|---|---|
| `GET /api/knowledge/status` | Index status |
| `GET /api/knowledge/templates` | List indexed templates |
| `GET /api/knowledge/templates/{idta_number}` | Template metadata |
| `GET /api/knowledge/templates/{idta_number}/fields` | Field list for template |
| `POST /api/knowledge/search/semantic` | Semantic similarity search |
| `POST /api/knowledge/recommend` | Semantic recommendation |
| `GET /api/knowledge/fields/by-semantic-id/{semantic_id}` | Fields by semantic ID |
| `GET /api/knowledge/keywords/{idta_number}/{path}` | Keyword extraction for field path |

## PCF

| Endpoint | Description |
|---|---|
| `POST /api/pcf/calculate` | Calculate emissions |
| `POST /api/pcf/validate` | Validate PCF payload |
| `GET /api/pcf/health` | PCF module health |
| `GET /api/pcf/factors/search` | Search emission factors |
| `GET /api/pcf/factors/{factor_id}` | Get factor details |

## DPP Builder

| Endpoint | Description |
|---|---|
| `POST /api/dpp/packages` | Create package |
| `GET /api/dpp/packages` | List packages |
| `GET /api/dpp/packages/{package_id}` | Get package |
| `PUT /api/dpp/packages/{package_id}` | Update package metadata |
| `DELETE /api/dpp/packages/{package_id}` | Delete package |
| `POST /api/dpp/packages/{package_id}/submodels` | Add submodel |
| `DELETE /api/dpp/packages/{package_id}/submodels/{template_name}` | Remove submodel |
| `POST /api/dpp/packages/{package_id}/validate` | Validate package compliance |
| `POST /api/dpp/packages/{package_id}/export` | Export package |
| `GET /api/dpp/suggested-submodels` | Suggested submodels |
| `GET /api/dpp/compliance-levels` | Compliance level definitions |

## SAMM Converter

| Endpoint | Description |
|---|---|
| `POST /api/samm/import` | Import SAMM payload |
| `POST /api/samm/import/file` | Import SAMM file |
| `POST /api/samm/export` | Export SAMM payload |
| `POST /api/samm/export/download` | Download Turtle file |
| `GET /api/samm/type-mappings` | Type mapping reference |
| `GET /api/samm/supported-formats` | Supported import/export formats |

## OPC UA Bridge

| Endpoint | Description |
|---|---|
| `POST /api/opcua/import` | Import NodeSet payload |
| `POST /api/opcua/import/file` | Import NodeSet file |
| `POST /api/opcua/export` | Export NodeSet payload |
| `POST /api/opcua/export/download` | Download NodeSet file |
| `POST /api/opcua/export/direct` | Direct export from UI schema |
| `GET /api/opcua/type-mappings` | Type mapping reference |
| `GET /api/opcua/supported-types` | Supported NodeSet types |

## Dataspace

These routes exist whether or not dataspace is enabled. While it is off, each answers `503` with the code `FEATURE_DISABLED` before it reads the request. The [stored switch](../features/dataspace-publishing.md#quick-start-local) decides on every request.

### Connections

| Endpoint | Description | Auth |
|---|---|---|
| `POST /api/dataspace/connections` | Create connection | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/connections` | List connections | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/connections/{connection_id}` | Connection details/status | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/connections/{connection_id}/self-description` | Connector self-description | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `DELETE /api/dataspace/connections/{connection_id}` | Disconnect | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `POST /api/dataspace/connections/{connection_id}/reconnect` | Reconnect | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |

### Publications

| Endpoint | Description | Auth |
|---|---|---|
| `POST /api/dataspace/publications` | Publish submodel | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/publications` | List publications | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/publications/{publication_id}` | Publication details | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `PUT /api/dataspace/publications/{publication_id}` | Update publication | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `DELETE /api/dataspace/publications/{publication_id}` | Unpublish | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |

### Policies

| Endpoint | Description | Auth |
|---|---|---|
| `GET /api/dataspace/policies/templates` | Policy templates | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `POST /api/dataspace/policies/preview` | Preview ODRL | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `POST /api/dataspace/policies` | Create policy | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/policies/{policy_id}` | Get policy | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `PUT /api/dataspace/policies/{policy_id}` | Update policy | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `DELETE /api/dataspace/policies/{policy_id}` | Delete policy | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |

### Catalog, Negotiation, Transfers, Audit

| Endpoint | Description | Auth |
|---|---|---|
| `GET /api/dataspace/health` | Dataspace health summary | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/environments` | Available environments | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/edc-modes` | Available EDC modes | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `POST /api/dataspace/catalog/search` | Search catalog | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/catalog/{connection_id}/providers` | List known providers for a connection | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `POST /api/dataspace/catalog/{connection_id}/providers` | Add a known provider for a connection | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `POST /api/dataspace/catalog/negotiate` | Direct negotiation request | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/catalog/negotiations/{negotiation_id}` | Negotiation status | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `POST /api/dataspace/transfers` | Start transfer | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/transfers` | List transfers | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/transfers/{transfer_id}` | Transfer status | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/transfers/{transfer_id}/edr` | Transfer EDR details | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `POST /api/dataspace/transfers/{transfer_id}/terminate` | Terminate transfer | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/audit` | List audit entries | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
| `GET /api/dataspace/audit/{entry_id}` | Get audit entry | Bearer token when OIDC is enabled; ownership checks apply to resource-scoped operations |
