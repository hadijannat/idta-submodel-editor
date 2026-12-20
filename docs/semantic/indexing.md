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
