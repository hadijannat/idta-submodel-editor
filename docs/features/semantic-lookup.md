# Semantic Dictionary Lookup + Resolver

Attach standardized semantic identifiers (ECLASS / IEC CDD) to SubmodelElements. This is especially important for "generic frame" templates (e.g., Technical Data) where users must define domain-specific properties and need correct semantics.

![Semantic Lookup Live Demo](../semantic/semantic-lookup-live-demo.gif)

## Goal

Enable users to search, select, and apply standardized semantic identifiers while preserving metadata and keeping the Fetcher → Parser → Hydrator → Validation pipeline intact.

## Why Semantic Lookup Matters

1. **AAS semantics are required for interoperability** - matching strategies and ID examples
2. **IDTA submodel context stresses dictionaries** like ECLASS and IEC CDD
3. **ECLASS access is certificate-authenticated and costed per IRDI** → caching + throttling are required
4. **Dictionary data types can suggest correct AAS element type/valueType** (e.g., STRING_TRANSLATABLE)

## Find and cite a concept

Both editors use the same lookup.

| Where | How to open it |
|---|---|
| Supplier Studio | **About** next to a field, then **Find a concept** |
| Classic Editor | Tick **Show semantic IDs**, then **Add** or **Look up** on the field |

1. Enter a name or an exact identifier. The list of sources shows which ones can be searched and why the others cannot.
2. Open a result. It shows the definition, names in other languages, type, unit, allowed values, source and release. A difference from the field's own type appears before anything is applied. Units are not compared here: read the unit shown and compare it yourself.
3. Choose **Use this identifier**. The field then cites exactly the identifier shown. Names, definitions and values from a dictionary are never copied into the product.

If the template or the opened file already gives an identifier, replacing it needs a second confirmation. Receivers may no longer recognise the field.

An identifier that no source knows is not wrong. The lookup says so and changes nothing.

### Sources

| Source | Sign-in | Notes |
|---|---|---|
| Concepts in the template or product | No | Work without any dictionary. Marked as not checked against one |
| Public dictionaries on this server | No | Only what the operator has indexed |
| Licensed ECLASS and IEC CDD releases | Yes | Read only from the active release of your organisation. A release that has expired or is damaged is named and not used |
| Web service | Yes | Off unless the operator sets it up. A request may be charged, so it is sent only after you tick the exact identifier and choose **Send request** |

A licensed property also lists the classes it belongs to, and a class lists its properties. Both come from the release. Nothing is suggested from similar names.

### Check the meaning

**Review** in Supplier Studio offers **Check the meaning**. After sign-in it compares identifiers, types, units and values with the active releases. Without sign-in it uses only the concepts in the product. It lists what differs and what could not be compared. The result stays on the screen. It is not part of the product or the saved report.

## Releases and mappings

**Releases and mappings** in the lookup shows only what the account may see or do.

| Task | Permission besides `semantic:private:read` |
|---|---|
| See older releases and changes | `semantic:private:history` |
| Choose the release in use, also an earlier one | `semantic:private:release`, and `semantic:private:history` to see the choices |
| Ask a web service | `semantic:private:online` |
| Propose a mapping between two concepts | `semantic:private:mapping:propose` |
| Approve, reject or revoke a mapping | `semantic:private:mapping:review` |

Every change needs a reason and is recorded with the account. A mapping needs two approvals, neither from the person who proposed it. It lets a check use the facts of another concept and never changes a product.

A damaged release is listed as damaged and cannot be chosen. The healthy ones stay available.

The desktop edition for macOS has no dictionary service, so it offers neither the lookup nor the check.

The operator still imports releases and sets up web services, budgets and storage rights [on the server](../semantic/indexing.md#private-release-lookup). The screens show their state but cannot change them.

## Limits

- The browser tests use invented releases under real identifiers. No authoritative ECLASS or IEC CDD release has been tested in these screens.
- Warnings from the comparison with a field are in English.
- A list of allowed values shows the first 200.

## Offline Index

The offline index supports JSON/CSV and SQLite FTS. See: [indexing.md](../semantic/indexing.md)

## Configuration

| Variable | Description | Default |
|----------|-------------|---------|
| `SEMANTIC_ENABLED` | Enable semantic lookup | true |
| `SEMANTIC_DEMO_ENABLED` | List a separate fictional demo provider only in development | false |
| `SEMANTIC_PREFER_IRI` | Prefer IRI when available | true |
| `SEMANTIC_ECLASS_OFFLINE_ENABLED` | Enable ECLASS offline index | true |
| `SEMANTIC_IEC_CDD_OFFLINE_ENABLED` | Enable IEC CDD offline index | true |
| `SEMANTIC_ECLASS_ONLINE_ENABLED` | Enable ECLASS online webservice | false |
| `ECLASS_API_BASE` | ECLASS webservice base URL | - |
| `ECLASS_SEARCH_URL` | Search endpoint (relative or absolute) | - |
| `ECLASS_RESOLVE_URL` | Resolve endpoint (relative or absolute) | - |
| `ECLASS_CERT_PATH` | Client certificate path | - |
| `ECLASS_KEY_PATH` | Client key path | - |
| `SEMANTIC_CACHE_TTL_SECONDS` | Semantic cache TTL (sec) | 86400 |
| `SEMANTIC_SEARCH_RATE_LIMIT_PER_MIN` | Search rate limit | 60 |
| `SEMANTIC_RESOLVE_RATE_LIMIT_PER_MIN` | Resolve rate limit | 120 |
| `ECLASS_INDEX_PATH` | Offline index path (JSON/CSV/SQLite) | ./cache/semantic/eclass.json |
| `IEC_CDD_INDEX_PATH` | Offline index path (JSON/CSV/SQLite) | ./cache/semantic/iec_cdd.json |
| `SEMANTIC_EMBED_CONCEPT_DESCRIPTIONS` | Generate missing ConceptDescriptions on export. Loaded descriptions are always included. | false |

## API Endpoints

- `GET /api/semantic/providers` - List available semantic providers
- `GET /api/semantic/search` - Search semantic dictionaries
- `GET /api/semantic/resolve` - Resolve an ID/IRI to metadata
- `POST /api/semantic/apply-preview` - Suggest semanticId + type warnings
