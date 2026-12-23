# Semantic Dictionary Indexing

This project supports offline semantic dictionary lookup using a local SQLite
FTS index. You can build indexes from CSV or JSON exports and point the server
at the resulting database.

## Build an index

```bash
python backend/scripts/semantic_import.py \
  --input /path/to/eclass_export.json \
  --output /data/semantic/eclass.sqlite
```

Supported input fields (CSV header or JSON keys):
- `canonicalId` (required)
- `canonicalIri`
- `kind` (property|class|unit|value)
- `preferredName` (JSON map or string)
- `definition` (JSON map or string)
- `datatypeHint`
- `unitHint`
- `synonyms` (JSON list or comma-separated string)

## Configure the server

Set the environment variables to point at the index files:

```bash
SEMANTIC_ENABLED=true
SEMANTIC_PREFER_IRI=true
SEMANTIC_ECLASS_OFFLINE_ENABLED=true
SEMANTIC_IEC_CDD_OFFLINE_ENABLED=true
ECLASS_INDEX_PATH=/data/semantic/eclass.sqlite
IEC_CDD_INDEX_PATH=/data/semantic/iec_cdd.sqlite
```

### Direct files

Point `ECLASS_INDEX_PATH` or `IEC_CDD_INDEX_PATH` directly at a JSON or CSV file. No import step is needed.

- Files are read as UTF-8, and a leading BOM is accepted
- `preferredName` and `definition` accept a language map such as `{"en": "...", "de": "..."}` or a plain string, which is treated as English
- `synonyms` accept a JSON list or a comma-separated string
- `canonicalId` is required and must be unique

The importer writes a temporary file and then replaces the target atomically. On POSIX, a new index is created with mode `0600`. An existing index keeps its owner and mode without execute bits. Symlinks and non-regular targets are refused.

### Provider status

A missing or unreadable index affects only that provider and reports a reason in `/api/semantic/providers`. Other providers keep working.

The fictional demo provider loads only when `ENV=development` and `SEMANTIC_DEMO_ENABLED=true`. It is labeled as demo and excluded from aggregate search and resolve.

## Online provider (optional)

Enable the ECLASS webservice provider by setting:

```bash
SEMANTIC_ECLASS_ONLINE_ENABLED=true
ECLASS_API_BASE=https://your-eclass-gateway.example.com
ECLASS_SEARCH_URL=/search
ECLASS_RESOLVE_URL=/resolve
ECLASS_CERT_PATH=/run/secrets/eclass_cert.pem
ECLASS_KEY_PATH=/run/secrets/eclass_key.pem
```

The online provider expects JSON responses that already map to the normalized
fields (`canonicalId`, `preferredName`, `definition`, etc.). If you use a custom
gateway, ensure it returns that shape or extend the provider mapping.

## Notes

- Do not commit licensed ECLASS/IEC CDD exports to the repo.
- Keep the SQLite index on persistent storage for production deployments.

## Project dictionary lookup

The project dictionary route answers semantic lookups against ConceptDescriptions that the caller supplies. The index is built for each request from that input alone. It reads no files, keeps no global state and makes no calls to external dictionaries or other services. When `semantic_enabled` is off, both routes return 404.

### Endpoints

- `POST /api/semantic/project/lookup` accepts a strict JSON body with `conceptDescriptions` (up to 5000 entries, 8 MiB body) and the lookup fields.
- `POST /api/semantic/project/file` accepts a raw AASX, XML or JSON model (32 MiB body). Query parameters are `fmt` (`aasx`, `xml` or `json`) and `target` (`3.1` by default, or `3.0`). Each query parameter may appear only once.

The lookup fields are `identifier` (1–2048 chars), `query` (1–256 chars), `kind`, `lang` (BCP 47 style, default `en`), `limit` (1–100, default 30), `offset` (0–100000), `elementType` and `valueType`. Unknown fields are rejected. JSON with duplicate keys or non-finite numbers is rejected. Errors are generic and never echo the input. Responses carry `no-store` caching headers.

### Matching and provenance

`identifier` matches a `canonicalId` exactly, without trimming or normalization. A match also returns a preview with `semanticId`, `elementType`, `valueType`, warnings and notes. If the concept has no dataType, `valueType` stays as the caller sent it. The preview provenance names provider `project` and source kind `embedded`, plus the concept ID and its digest. `verified` is always `false`, so the result reflects only what the project embeds and is not confirmed against ECLASS or IEC CDD.

### Summary digest

Every response includes a summary with the concept count, the count per dictionary and a SHA-256 `digest`. The digest covers the sorted list of (canonicalId, conceptDigest) pairs as compact JSON. Input order does not change it. It is a content fingerprint for comparison and is not a signature or proof of origin.

### Test evidence

109 semantic tests pass on Python 3.11 and on Python 3.14. The P-402 five-guide AASX gives 130 concepts in both its JSON and XML variants (54 ECLASS, 32 IEC CDD, 44 other) with identical digests. These are two distinct exact IDs. `0173-1#02-AAO677#004` is an ECLASS ID used by `Property` elements typed `xs:string`. `0112//2///61360_7#CBA031#001` is an IEC CDD ID used by `MultiLanguageProperty` elements. Each is cited as an `ExternalReference` with one `GlobalReference` key.

## SEM4a operator CLI

`backend/scripts/semantic_release.py` is an admin-only local tool. It publishes vetted dictionary files into a private release store. It never fetches data, and its output is not an authoritative ECLASS or IEC CDD source.

### Store directory

`--root` must be an absolute path to an existing directory with mode exactly `0700` and owned by the invoking POSIX user. It must not be the repository, sit inside it or contain it. Invalid roots are refused. Errors report only the exception type, never paths, licence text or data.

### Source format

Sources are pre-approved local `.json` or `.csv` regular files of at most 256 MiB, with no symlinks. Core keys are `canonicalId`, `canonicalIri`, `kind`, `preferredName`, `definition`, `datatypeHint`, `unitHint` and `synonyms`. Optional keys are `deprecated`, `allowedValues`, `propertyIds`, `unitId` and `replacementId`. Unknown keys are rejected. In CSV, empty optional cells are skipped, `deprecated` is `true` or `false`, and list fields hold JSON text. For JSON, use an array or an object containing only an `entries` array.

Accepted identifiers are a narrow subset.

- `eclass` accepts `0173-1#NN-AAA999#999` or `urn:demo:eclass:*`
- `iec_cdd` accepts `0112//2///N(_N)*#AAA999#999` or `urn:demo:iec_cdd:*`

Only classes take `propertyIds`, and these must be unique property entries. Only properties take `allowedValues`, with a required `value` and optional `id` and `label`. A `replacementId` requires `deprecated` and must point to a non-deprecated entry of the same kind.

### Stage, activate and roll back fictional data

From the repository root with the backend environment activated, use the following local example. It registers two versions of the same fictional fixture and retains the private directory for inspection.

```sh
# Run from the repo root inside an activated venv. Uses only local files and no network or keys.
set -eu
S="$PWD/backend/scripts/semantic_release.py"
R=$(realpath "$(mktemp -d)")   # fresh private store outside the repo
chmod 700 "$R"
cat > "$R/demo.csv" <<'CSV'
canonicalId,canonicalIri,kind,preferredName,definition,datatypeHint,unitHint,synonyms,deprecated,replacementId
urn:demo:eclass:p-old,urn:demo:eclass:p-old,property,Demo width,Fictional,real,mm,[],true,urn:demo:eclass:p-new
urn:demo:eclass:p-new,urn:demo:eclass:p-new,property,Demo width v2,Fictional,real,mm,[],,
CSV
SHA=$(python3 -c 'import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$R/demo.csv")
dictionary_release() { python3 "$S" "$@" --root "$R" --org demo-org --provider eclass; }
stage_dictionary() {
  dictionary_release publish --source "$R/demo.csv" --sha256 "$SHA" --version "$1" \
    --licence DEMO-ONLY --rights internal-use \
    --expires-at 2030-01-01T00:00:00+00:00 |
  python3 -c 'import json,sys;print(json.load(sys.stdin)["release_id"])'
}
ID1=$(stage_dictionary demo-1)              # same test source, distinct version tags
ID2=$(stage_dictionary demo-2)
dictionary_release activate --release-id "$ID1"
dictionary_release activate --release-id "$ID2"
dictionary_release rollback                   # back to demo-1
dictionary_release status
dictionary_release list
echo "Store kept at $R (nothing deleted)"
```

### Status and expiry

`status` reports `ready` only when the active release verifies and is unexpired. Otherwise it reports `missing`, `expired` or `invalid` and returns no data. Expired or tampered releases cannot be activated or rolled back to.

### Retention and deletion limits

The raw source copy is deleted after parsing. Only the SQLite index and `release.json` are retained. The CLI has no delete or prune command. Operators remove old release directories manually under their licence terms. Removing the active release makes `status` fail closed as `missing`, and backups or copies elsewhere are out of scope.

## Private release lookup

Private lookup serves one organisation's validated dictionary release over authenticated routes. It is offline. It writes only the choice of the active release and the record of who chose it. Choosing needs a permission of its own. The data is never fetched from ECLASS or IEC CDD, and results are not an authoritative dictionary source.

### Settings

Configure the following settings. The routes return 404 if any enable flag is off or the root is unset.

```bash
SEMANTIC_ENABLED=true
SEMANTIC_RELEASES_ENABLED=true
SEMANTIC_RELEASE_ROOT=/srv/semantic-releases
OIDC_ENABLED=true
OIDC_ISSUER_URL=https://idp.example.com
OIDC_CLIENT_ID=<public client of the editors>
OIDC_AUDIENCE=semantic-api
```

The screens offer a sign-in only if issuer, client and audience are set. The identity provider needs a public client with PKCE and the redirect address `<address of the editors>/studio-assets/signed-in.html`.

`SEMANTIC_RELEASE_ROOT` must be absolute. A relative root returns 503. Releases are published with the SEM4a operator CLI. They are activated with it or in the [lookup screens](../features/semantic-lookup.md#releases-and-mappings).

### Token claims and permissions

The bearer token must pass issuer, audience and signature checks against the configured OIDC JWKS. It must also carry these claims.

- `sub` as a non-empty string
- `org` as a valid organisation ID, which alone selects the store scope
- `exp` as an integer in the future
- `permissions` as a list of strings that includes `semantic:private:read`

Adding `semantic:private:history` lets the caller list older unexpired releases and pin one by `releaseId`. Bad or missing tokens return 401. Claim failures return 403. Query parameters, `X-Org` headers and `org` body fields never change the scope.

### Endpoints

- `GET /api/semantic/private/releases` lists the active release per provider, plus `history` with the history permission.
- `POST /api/semantic/private/lookup` accepts `application/json` up to 16 KiB.
- `GET /api/semantic/private/login` tells the screens whether private dictionaries are set up and where to sign in. It needs no token and returns no secret.
- `POST /api/semantic/private/releases/active` makes another imported release the active one, also an earlier one. It needs `semantic:private:release`.

A switch names what was active when the person decided, or `null` if nothing was. It returns 409 if another release has been activated since, or if the chosen one is expired or damaged. The account and the reason are recorded. If the record itself (`active.json` or `.changes.jsonl`) is damaged, every switch is refused until an operator has repaired it.

A lookup returns 404 if the release works but does not have the identifier. It returns 409 if the release cannot be used.

```json
{"provider": "eclass", "releaseId": "<releaseId>", "expected": "<active releaseId>", "reason": "New contract"}
```

Resolve against the active release.

```json
{"op": "resolve", "provider": "eclass", "identifier": "0173-1#02-AAO677#004"}
```

Search a pinned older release, which needs the history permission.

```json
{"op": "search", "provider": "iec_cdd", "query": "length", "lang": "de-DE", "limit": 20, "releaseId": "<releaseId>"}
```

List the live properties of a class, or the classes that use a property.

```json
{"op": "suggest", "provider": "eclass", "identifier": "urn:demo:eclass:C1", "limit": 10, "offset": 0}
```

### Constraints

- `op` is `search`, `resolve`, `preview` or `suggest`. `provider` is `eclass` or `iec_cdd`.
- `search` needs `query` (1–256 chars). Other ops need an exact, whitespace-trimmed `identifier` (1–2048 chars).
- `lang` matches `xx` or `xx-XX`. `limit` is 1–100 and `offset` is 0–10000.
- Unknown fields, duplicate keys and non-object bodies return 422.
- Deprecated classes and properties are left out of suggestions. IDs from the other provider are not found.
- Errors are generic and never echo input, claims or paths. Every response carries `Cache-Control: no-store, private` and `Vary: Authorization`.
- Results report `releaseId`, `version`, both SHA-256 digests, `expiresAt`, `status` and `internalUseOnly: true` with `embeddable: false`.

### Public and private lookup

Public and project routes use separate providers and never consult the private release store. Private routes read only the active or pinned release of the token's organisation. That data is licensed for internal use and must not be embedded in exported models.

## Check a model against its concepts

The check compares the elements of a model with the concepts they cite. It is advisory: it changes nothing and blocks nothing by itself.

| Route | Answers from | Needs |
|---|---|---|
| `POST /api/semantic/project/validate` | The ConceptDescriptions in the model itself | Nothing. It works offline and reads no release |
| `POST /api/semantic/private/validate` | The active releases of the token's organisation, approved mappings, then the model itself | `semantic:private:read`. A release that is not active also needs `semantic:private:history` |

Both take `{"environment": {...}}` with at most 8 MiB, 5,000 ConceptDescriptions and 500,000 value list entries. A list counts once for each value type it is compared with. A reference has at most 256 keys, and no key value, identifier or language tag is longer than 4,096 characters. More is refused with 422. The private route also takes `"releases": {"eclass": "<releaseId>"}` to choose an older release.

### Findings and unknowns

A finding (`SEM-…`) is something the check could decide. An unknown (`UNK-…`) is something it could not decide, and is never reported as an error.

| Code | Meaning |
|---|---|
| `SEM-DEPRECATED` | The release has withdrawn the concept. `replaced` says if it names a successor |
| `SEM-TYPE-INCOMPATIBLE`, `SEM-ELEMENT-KIND` | The value type or the kind of element cannot hold what the concept describes |
| `SEM-VALUE-NOT-ALLOWED`, `SEM-VALUEID-MISMATCH` | The value is not in the closed list, or its identifier names another value |
| `SEM-DATA-TYPE-MISMATCH`, `SEM-UNIT-MISMATCH` | The definition in the model contradicts the release |
| `SEM-CONCEPT-CONFLICT`, `SEM-CONCEPT-AMBIGUOUS`, `SEM-CONCEPT-DUPLICATE` | The model defines one identifier more than once |
| `SEM-LANG-…`, `SEM-RANGE-…`, `SEM-LIST-…` | Languages, bounds and list entries do not fit together |
| `UNK-NOT-IN-RELEASE` | Only the model itself defines the concept |
| `UNK-LIST-NOT-IN-RELEASE`, `UNK-UNIT-NOT-IN-RELEASE` | The release has the concept, but not the value list or the unit identifier the model states |
| `UNK-CONCEPT-NOT-FOUND` | Nothing defines the concept |
| `UNK-NO-VALUE-ID` | Nothing confirms the `valueId` of an element |

- Identifiers are matched exactly. Two spellings of one IRDI are two identifiers.
- An entry of a list without a `semanticId` is checked against the concept in `semanticIdListElement`. Whether the concept is known, unambiguous and in a release is reported once, at the list. The rest is reported at each entry.
- A concept that a list, collection or file cites for itself cannot be compared with a single value. If it has a number, date, time or boolean type, or a value list, that stays open.
- A unit that the model states only as text is unknown, because text identifies no unit.
- A value of more than 4,096 characters is not read as a number, date or address. What depends on it stays unknown.
- Qualifiers, extensions and asset identifiers are checked as well. Their path ends in `@qualifiers[0]`, for example.
- A release may list a code where the author wrote its text. So only the identifier of a value can prove that it is not allowed, and only if a release has that identifier exactly as written. Another spelling is unknown, not wrong. The same holds for units.
- What the release leaves open is checked against the model's own definition. Such a finding has no `releaseId`, and the open point stays among the unknowns.
- `STRING` and `STRING_TRANSLATABLE` do not contradict each other. A plain property for translatable text gives `SEM-ELEMENT-KIND` as information, because the IEC 61360 template allows it (AASc-3a-004).
- Each list in a report has at most 5,000 entries and about 4 MB. `stats.omitted` counts the others, and such a report is never `verified`.
- Data types of a release are used when they are among the published words, such as `Real (measure)`. Any other word leaves the type open.
- A report has no names, definitions, units or allowed values from a release. It says which release answered, with both digests.
- `verified` is true only if a release answered every reference and nothing stayed unknown. It says nothing about elements without a reference, or about whether a value such as `abc` is a valid number. The AAS check in the export covers the latter. Findings can still be present. Models with concepts of their own, such as most IDTA templates, are therefore not `verified`.

## Reviewed mappings between dictionaries

A mapping says that a concept in one dictionary corresponds to a concept in a release. People decide that. The software never derives it from names, spelling or `isCaseOf`.

Set `semantic_mapping_root` to an existing private directory (mode `0700`) in addition to the release settings. Without it these routes return 404 and the check works without mappings.

| Route | Permission besides `semantic:private:read` |
|---|---|
| `GET /api/semantic/private/mappings` | None |
| `GET /api/semantic/private/mappings/{id}/history` | None |
| `POST /api/semantic/private/mappings` | `semantic:private:mapping:propose` |
| `POST /api/semantic/private/mappings/{id}/decision` | `semantic:private:mapping:review` |

```json
{"from": "0112//2///61360_7#ZZZ001#001", "to": "0112/2///61360_7#ZZZ001#001", "relation": "exact",
 "fromRelease": null, "toRelease": {"provider": "iec_cdd", "releaseId": "<releaseId>"},
 "justification": "Same entry, other spelling of the prefix"}
```

### Rules

- Two people have to approve, and neither may be the one who proposed.
- A decision is `approved`, `rejected` or `revoked` and needs a reason. A closed mapping stays closed. Propose it again to start over without the old approvals.
- Both ends must exist in the active releases the mapping names, when it is proposed and at each approval. Rejecting and revoking need no release.
- A mapping has a direction and is bound to its releases. After a new release is activated it is no longer used until it has been reviewed for that release.
- Only `exact` mappings lend facts to a check. The finding then carries the `mappingId`.
- A mapping never changes the model. The element keeps the identifier it has.
- If approved mappings lead to different concepts, none is used.
- A mapping hides nothing. If the project defines the concept itself, its own data type and value list are still checked, and what they leave open is reported. If its unit is not the one of the mapped concept, the unit is reported as unknown.
- If an approved mapping fits a concept that no element cites, the report lists it as unused with the reason `not cited`.
- If a release answers for the concept itself, no mapping is needed. The report then lists the mapping as unused with the reason `answered directly`.
- An organisation can have 1,000 undecided proposals. Decide some to make room.

The report lists the mappings it `used`, those it did not use with the reason, and links the model itself `stated` through `isCaseOf`. Stated links are only a reason to propose a mapping.

### Storage and limits

- Events are append-only and chained by hash per organisation. The chain is checked at each access. It finds accidental damage and single changes, and the organisation's mappings and private checks then answer 503 until the file is restored.
- The chain has no secret key. Someone who can write the file can compute a new chain, and an old backup is a valid chain too. `head` in the list of mappings is the hash of the newest event. Compare it with a copy kept elsewhere.
- If the file lacks one of its tables or triggers, it is refused for every organisation.
- Names come from the `sub` claim. That two accounts belong to two people has to be ensured by the identity provider.
- All tests use fictional releases. No licensed release has been checked.

## Import ECLASS GET responses

The SEM5a adapter turns captured ECLASS JSON v1 single GET responses into a private release. It covers a narrow verified subset of the published schemas and makes no claim of full conformance. The reference schemas are [ECLASS_Download_JSON 1.4.2](https://app.swaggerhub.com/apis-docs/ECLASS_Standard/ECLASS_Download_JSON/1.4.2) and the shared domain [ECLASS_JSON 1.0.9](https://api.swaggerhub.com/domains/ECLASS_Standard/ECLASS_JSON/1.0.9). The units endpoint links domain version 1.0.7, which was confirmed identical to 1.0.9 for the fields used here. Confirm rights to use and store the selected content under the [ECLASS licence terms](https://eclass.eu/en/eclass-standard/licenses).

### Verified scope

The supported endpoints are `properties`, `applicationClasses`, `units`, `values` and `valueLists`. Every identifier must be an ECLASS IRDI of the form `0173-1#NN-AAA999#999`. Each body `release` must equal the envelope `release` and the CLI `--version`. Unknown fields, malformed language maps, duplicate IRDIs and dangling class property links abort the import.

### Capture the envelope

Operators fetch responses with their own authorized ECLASS access, outside this project. This tool makes no network calls. Wrap the raw bodies in a file ending in `.eclass.json` with exactly the keys `format` (`eclass-json-get/1`), `release` and `responses`. Each response item holds exactly `endpoint`, `irdi` and `body`. Publish it with provider `eclass`.

### Synthetic example

```sh
# Fictional IRDIs. Local files with no network or keys.
set -eu
S="$PWD/backend/scripts/semantic_release.py"
R=$(realpath "$(mktemp -d)"); chmod 700 "$R"
cat > "$R/demo.eclass.json" <<'JSON'
{"format":"eclass-json-get/1","release":"16.0","responses":[
{"endpoint":"properties","irdi":"0173-1#02-ZZZ991#001","body":{"irdi":"0173-1#02-ZZZ991#001","release":"16.0","preferredName":{"en":"FictionLength"},"propertyType":"non-dependent","propertyDataType":"Real (measure)","unit":{"irdi":"0173-1#05-ZZZ993#001"}}},
{"endpoint":"units","irdi":"0173-1#05-ZZZ993#001","body":{"irdi":"0173-1#05-ZZZ993#001","release":"16.0","preferredName":{"en":"FictionUnit"}}}]}
JSON
SHA=$(python3 -c 'import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$R/demo.eclass.json")
python3 "$S" publish --root "$R" --org demo-org --provider eclass \
  --source "$R/demo.eclass.json" --sha256 "$SHA" --version 16.0 \
  --licence DEMO-ONLY --rights internal-use --expires-at 2030-01-01T00:00:00+00:00
```

### Provenance

The index records `adapter` as `eclass_get` together with the source SHA-256 and a loss summary. Lookups return `sourceFormat`, `projectionLoss`, `sourceSha256`, `indexSha256` and `internalUseOnly`. The raw envelope is parsed in memory and never written to the store.

### Subtype restrictions

- `classType`, if present, must be `application class (basic)` or `application class (advanced)`
- Non-empty `propertyValueConstraints` are rejected
- `unit` and `quantity` require a measure datatype, `currency` requires a currency datatype and `referencedClass` requires `Reference`
- `isLevelType` is limited to numeric, date and time datatypes
- `allowedValues` are built when `suggestedValueList` is `false`, the list is `CODED` or `EXPLICIT`, and datatype and unit match
- Value lists feed `allowedValues` and never become entries

### Diagnostic loss

Fields outside the projection are counted per endpoint as `<endpoint>.<field>.omitted`. Deprecated links, missing targets, open or mismatched lists, empty lists and unreferenced value lists are reported when encountered in supported projections. Counts appear in `projectionLoss` so operators can judge what the index leaves out.

## IEC CDD identifier spelling

The importer now accepts the IEC TC3 example form `0112/2///61360_7#CAA000#001` ([IEC CDD](https://tc3.iec.ch/tc-activity/common-data-dictionary-cdd/)), which it previously rejected. It also preserves the existing project spelling with two slashes, e.g. `0112//2///61360_7#CBA031#001`, as written.

Both spellings keep their version suffix. When they share a code, they remain two independent identities throughout import and resolution. The logic is in `backend/app/services/semantic/normalize.py` and `prepare.py`.

Live validation against licensed CDD data is still pending.

## IEC CDD class and property exports

The `iec_cdd` provider reads a `.cdd.zip` operator archive. It is meant for authorized internal use only. An admin must hold the licence and must verify the source SHA-256 before publishing. This project has no IEC endorsement.

The dialect is narrow. Its layout follows the [AASX Package Explorer CDD parser](https://github.com/eclipse-aaspe/package-explorer/blob/87120be6012545ae44d1ba9ab45123471902d00f/src/AasxDictionaryImport/Cdd/Parser.cs), used as a layout reference only. Formula handling follows the cached-value limitation documented in the [xlrd documentation](https://xlrd.readthedocs.io/en/latest/).

### Exact minimal layout

The archive holds exactly three flat members.

- `release.json` holds `{"format": "iec-cdd-tstm/1", "release": "<version>"}` and the release must equal `--version`
- `export_class_TSTM-<slug>.xls` is a BIFF8 workbook with one visible worksheet
- `export_property_TSTM-<slug>.xls` uses the same slug

Each sheet needs exactly one `#PROPERTY_ID` header row. The row must contain the code column, the version column `MDC_P002_1` and at least one `MDC_P004_1.<lang>` name column. Header names are case-sensitive and must be unique.

### Field mapping

| Header | Sheet | Output |
| --- | --- | --- |
| `MDC_P001_5` | class | code part of `canonicalId` |
| `MDC_P001_6` | property | code part of `canonicalId` |
| `MDC_P002_1` | both | version part of `canonicalId`, zero-padded to three digits |
| `MDC_P004_1.<lang>` | both | `preferredName` |
| `MDC_P005.<lang>` | both | `definition` |
| `MDC_P010` | class | superclass reference |
| `MDC_P014`, `MDC_P090` | class | property references, merged into `propertyIds` |
| `MDC_P022` | property | `datatypeHint` |
| `MDC_P023` | property | `unitHint` |
| `MDC_P041` | property | `unitId` when it is an IRDI |

Relationships are limited to the superclass link and class-to-property links. References use the placeholder forms `<CODE>` or `<CODE>#<VER>`. Lists are comma-separated and may be wrapped in `( )` or `{ }`, for example `(<CODE>#<VER>, <CODE>)`. References resolve only within the same archive. A bare `<CODE>` must match exactly one version. A class may have at most 512 references, and a superclass chain may be at most 64 levels deep. Cyclic references, duplicates on the same row, unresolved or ambiguous references reject the archive.

### Critical limitations and loss

- Formula cells, dates, booleans, error cells and extra sheets reject the whole archive
- Superclass links are flattened into effective `propertyIds`
- Datatypes and units become plain hints
- Comment rows, unused columns and unit codes that are not IRDIs are dropped and counted in the loss report
- Error messages name the failed check and do not quote cell values

### Repeatable CLI example

Run from the repo root with Python 3 on macOS or Linux. The store root is a fresh private temporary directory.

    export PYTHONPATH=backend
    ROOT=$(python -c "import tempfile,os; print(os.path.realpath(tempfile.mkdtemp()))")
    SRC=backend/tests/fixtures/cdd/fiction.cdd.zip
    SHA=$(python -c "import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" "$SRC")
    RID=$(python backend/scripts/semantic_release.py publish --root "$ROOT" \
      --org demo-org --provider iec_cdd --source "$SRC" --sha256 "$SHA" \
      --rights internal-use --expires-at 2030-01-01T00:00:00+00:00 \
      --version lab-1 --licence DEMO-ONLY \
      | python -c "import json,sys; print(json.load(sys.stdin)['release_id'])")
    python backend/scripts/semantic_release.py activate --root "$ROOT" \
      --org demo-org --provider iec_cdd --release-id "$RID"
    python backend/scripts/semantic_release.py status --root "$ROOT" \
      --org demo-org --provider iec_cdd

The synthetic fixture yields two classes and two properties. A later archive containing a formula failed to publish, and the previous active release stayed in service.

## Optional online source controls

SEM6a adds configuration and budget state only. It makes no HTTP requests. It is separate from the legacy process-wide ECLASS provider.

Example `online.json` for ECLASS. The org and licence are fictional and illustrative.

    {
      "provider": "eclass",
      "org": "northwind",
      "enabled": true,
      "release": "0173-1#11-ECLASS15.0#001",
      "host": "www.eclass-cdp.com",
      "licence": "NW-ECL-2026-0042",
      "rights": "internal-use",
      "rights_until": 1893456000,
      "daily_limit": 200,
      "minute_limit": 10,
      "cache_seconds": 3600,
      "allow_cache": true,
      "timeout_seconds": 10
    }

Parsing is strict. Unknown keys, duplicate keys and type coercion are rejected. ECLASS requires host `www.eclass-cdp.com` and an explicit release IRDI. For IEC CDD the operator manages the hostname. Supply an authorised fully qualified domain name. IP literals, `localhost` labels and reserved TLDs are rejected. IEC releases must be explicit tokens. Any release containing `LATEST` is refused for both providers. `allow_cache` must equal `cache_seconds > 0`.

On-disk layout is `<root>/<org>/<provider>/` with `online.json`, `client.pem`, `client-key.pem`, optional `ca.pem` (IEC only), `online.sqlite3` and `.online.lock`. The root must be absolute and canonical. Directories are mode 0700 and owned by the current user. Configuration and certificate files must be regular, owner-only, single-link and size-capped. POSIX is required.

Cache expiry is the earlier of `now + cache_seconds` and `rights_until`. Records from a different config fingerprint, expired records and future-dated records are deleted on the next lookup reservation. Each body is checked against its SHA-256 digest on read. The cache holds at most 512 entries of 256 KiB each. An operator must run the store’s purge function when revoking rights. It removes cached records. Budget counters persist after a purge.

Concurrency uses an exclusive `flock` plus `BEGIN IMMEDIATE`. Threads and processes on one host share a single budget.

Budgets count per org and provider in UTC day and UTC minute buckets. Reservations fail if the clock moves to an earlier budget period. Scope is a single host. Separate machines keep separate counters.

The fingerprint covers `sem6a-online-v1`, the config bytes, the client certificate and the CA. Any change invalidates the cache. Limits are local safety caps and do not reflect provider billing. Operators remain responsible for costs.

Rights are `internal-use` only until `rights_until`. Expired rights block lookups and caching. Status reports counts only and never identifiers.

## Single-property HTTPS adapters

These adapters extend the existing per-organisation `online.json` config docs. An uncached call issues one GET on port 443 for one property at one pinned release.

| Provider | Path |
|---|---|
| `eclass` at `www.eclass-cdp.com` | `/jsonapi/v1/properties/{irdi}?release={release}` |
| `iec_cdd` at the configured gateway | `/v1/iec-cdd/properties/{irdi}?release={release}` |

Identifier and release are percent-encoded with `quote(safe="")`. For example, `0173-1#02-AAA123#001` becomes `0173-1%2302-AAA123%23001`, and `0112/2///61987#ABA123#001` becomes `0112%2F2%2F%2F%2F61987%23ABA123%23001`. Releases containing `LATEST` are refused.

Request headers are `Accept: application/json`, `Accept-Encoding: identity` and `Connection: close`. A response is accepted only with HTTP/1.1 200 and exactly one `Content-Type` of `application/json`, with optional `charset=utf-8`. `Content-Encoding` and `Content-Range` are refused. Framing must be exactly one `Content-Length` or `chunked`. The body is at most 262144 bytes and must be a strict JSON object with no duplicate keys and no NaN.

See the [ECLASS JSON interface](https://app.swaggerhub.com/apis-docs/ECLASS_Standard/ECLASS_Download_JSON/1.4.2) and the [ECLASS Webservice](https://eclass.eu/en/eclass-standard/eclass-webservice).

### mTLS

TLS 1.2 or later is required, with hostname verification and a client certificate and key. Encrypted keys fail without a prompt. ECLASS uses system trust only and refuses a custom CA. IEC CDD targets a site-managed gateway that can use a private CA.

### IEC CDD wire format

Fictional example `{"format":"studio-iec-cdd-property/1","release":"R1","property":{"canonicalId":"0112/2///61987#ABA123#001","kind":"property","preferredName":{"en":"FictionWidth"}}}`.

The top-level keys must be exactly `format`, `release` and `property`. The release must match the configured release. Property keys must be within CORE and EXTRA, and `canonicalIri`, `replacementId` and `propertyIds` are refused. `unitId` must differ from the identifier. `urn:demo:` values are refused.

### Scope

- One monotonic deadline covers handshake, headers and body.
- DNS resolution may exceed the deadline. This is a known limit.
- A cache hit sends no GET. Each cache miss is charged one budget slot at reservation.
- Invalid wire data is charged and never cached.
- Rights and config are rechecked after fetch and after store.
- Errors collapse to `unavailable` or `budget`, with no secrets in output.
- Results are marked `internalUseOnly` and are never embeddable.

## Authenticated online property lookup

### Feature gates

All of `oidc_enabled`, `semantic_enabled` and `semantic_online_enabled = true` are required. `semantic_online_root` must be an absolute, existing, fully resolved directory. A missing gate returns 404. An unusable root returns 503.

### Permissions

Tokens need a non-empty `sub`, an integer future `exp`, a safe `org` and a `permissions` list containing `semantic:private:read` and `semantic:private:online`. Expiry is rechecked before and after each outbound call.

### Cache and storage rights

Cache and budget state live under `<root>/<org>/<provider>`. Every directory level must pass the store permission check and resolve without symlinks. The CLI runs on POSIX only.

### App routes

- `GET /api/semantic/private/online/status`
- `POST /api/semantic/private/online` with `application/json`, a 2048-byte limit and no query parameters

Fictional request body `{"provider": "eclass", "identifier": "0173-1#02-ZZZ999#001", "release": "0173-1#11-ECLASS14.0#001", "confirm": true}`

### CLI paths

- `python backend/scripts/semantic_online.py status --root /srv/sem-online --org acme --provider eclass`
- `python backend/scripts/semantic_online.py purge-cache --root /srv/sem-online --org acme --provider iec_cdd`

### Lookup side effects

Each accepted lookup may contact the provider, consume daily and per-minute budget, and write a cache entry. A token that expires during a lookup causes a 401 response even if the request has already consumed quota. An exhausted budget returns 429.

### Revocation sequence

1. Disable `semantic_online_enabled` and reload the service configuration. Confirm the routes return 404.
2. Drain by waiting for in-flight requests to finish.
3. Purge with `purge-cache` for each org and provider.

Purge removes cached rows while preserving quota counters. Secure erasure and backup retention require separate storage controls.

### Private headers

`Cache-Control: no-store, private`, `Pragma: no-cache`, `Vary: Authorization`, `X-Robots-Tag: noindex`, `Content-Security-Policy: frame-ancestors 'none'`. Responses to 401 add `WWW-Authenticate: Bearer`.

### Limitations

- Error messages are generic.
- Providers are limited to `eclass` and `iec_cdd`.
- The routes are excluded from the OpenAPI schema.

### Legacy gateway deprecation

The legacy `eclass_online` gateway is deprecated and limited to dev and demo use. It runs only with `env = development`, `semantic_demo_enabled`, `semantic_eclass_online_enabled` and OIDC disabled. It is asked only when a request names `provider=eclass_online`, never as part of a search over all sources, and neither editor names it. It does not ask for a confirmation before a request that may cost money, and it keeps no budget. Use the private online lookup for a contract that charges per request.

## Per-organisation online stop control

Run these commands on the managed host as the UID that owns the semantic root. Every command needs `--root`, `--org` and `--provider`.

1. Disable lookups first. This also clears the cache.
   `python backend/scripts/semantic_online.py disable --root /srv/semantic --org acme --provider eclass`
2. Let in-flight requests drain. A pending request that observes the stop at its final check returns `unavailable`. A request already authorised to send may still reach the provider.
3. Confirm the stop. `status` exits 2 with `error: unavailable` while lookups are disabled.
   `python backend/scripts/semantic_online.py status --root /srv/semantic --org acme --provider eclass`
4. Review the audit log. It returns the newest 100 switch and purge records with sequence, time, UID and action.
   `python backend/scripts/semantic_online.py audit --root /srv/semantic --org acme --provider eclass`
5. Purge the cache without changing the flag.
   `python backend/scripts/semantic_online.py purge-cache --root /srv/semantic --org acme --provider eclass`
6. Re-enable after review. This requires valid configuration and rights.
   `python backend/scripts/semantic_online.py enable --root /srv/semantic --org acme --provider eclass`

### Protections and limitations

- POSIX only. The CLI rejects symlinked or non-canonical paths.
- The audit records the local UID only.
- Cache rows are deleted with SQLite `DELETE`. There is no secure erase.
- Control applies to one host directory. There is no distributed guarantee.
- Upstream calls already sent may still incur charges. Daily and minute budget counters persist through purge.
