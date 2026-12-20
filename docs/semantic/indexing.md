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
