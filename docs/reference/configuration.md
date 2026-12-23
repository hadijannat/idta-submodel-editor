# Configuration Reference

This page lists runtime configuration for backend and frontend components.

For quick local startup, use the [repository README](https://github.com/hadijannat/idta-submodel-editor/blob/main/README.md). For API behavior, see [API Endpoints Reference](api-endpoints.md).

## Backend

### Core Settings

| Variable | Description | Default |
|---|---|---|
| `ENV` | Runtime environment (`development`, `staging`, `production`) | `development` |
| `DEBUG` | Enable debug behaviors | `false` |
| `SECRET_KEY` | Signing/encryption secret | **Required for all non-local environments (no safe default)** |
| `HOST` | Bind address | `0.0.0.0` |
| `PORT` | Backend port | `8000` |
| `WORKERS` | Worker count for process managers | `4` |
| `CORS_ORIGINS` | Allowed CORS origins (JSON array or comma-separated string) | `http://localhost:8080,http://localhost:5173` |
| `MAX_UPLOAD_SIZE_MB` | Upload size limit | `50` |
| `PDF_ENABLED` | Enable PDF export | `true` |
| `AASX_LENIENT_NAME_TYPES` | Allow the template reader to shorten names exceeding SDK field limits. The schema reports shortening in `readWarnings`. | `true` |
| `EXPORT_SUBMODEL_KIND` | What an export contains: `instance` (a submodel instance) or `template` (the template with values filled in). See [Export](api-endpoints.md#export). | `instance` |

### Template Sources and Caching

| Variable | Description | Default |
|---|---|---|
| `GITHUB_TOKEN` | GitHub API token for higher rate limits | unset |
| `GITHUB_REPO` | Template source repository | `admin-shell-io/submodel-templates` |
| `GITHUB_TEMPLATE_REF` | Git ref for templates | `main` |
| `TEMPLATE_REPO_INDEX_ENABLED` | Resolve releases, template parts and companion documents from one listing of the template repository | `true` |
| `TEMPLATE_REPO_DIR` | Local checkout of the template repository; when set, templates are served from disk and GitHub is not contacted. In a container this is the path inside the container | unset |
| `TEMPLATE_SPEC_PDF_ENABLED` | Read notes, examples and page references from the specification PDF | `true` |
| `CACHE_DIR` | Template cache directory | `./cache/templates` |
| `CACHE_TTL_HOURS` | Template cache TTL | `24` |
| `MAPPER_CACHE_DIR` | Mapper cache directory | `./cache/mapper` |
| `LOCAL_TEMPLATES_ENABLED` | Enable custom local templates | `true` |
| `LOCAL_TEMPLATES_DIR` | Local template directory | `./templates/local` |
| `REDIS_URL` | Optional legacy cache setting. Celery uses the two queue URLs below | unset |

### Authentication (OIDC)

| Variable | Description | Default |
|---|---|---|
| `OIDC_ENABLED` | Enable token validation and auth enforcement | `false` |
| `ALLOW_INSECURE_PROD_AUTH` | Allow startup without OIDC in production (escape hatch) | `false` |
| `OIDC_ISSUER_URL` | OIDC issuer URL | unset |
| `OIDC_AUDIENCE` | Expected audience | unset |
| `OIDC_CLIENT_ID` | OIDC client ID | unset |
| `OIDC_CLIENT_SECRET` | OIDC client secret | unset |

Notes:
- If `OIDC_ENABLED=false`, user checks resolve to anonymous and permission checks allow requests.
- In `ENV=production`, backend startup fails unless `OIDC_ENABLED=true` or `ALLOW_INSECURE_PROD_AUTH=true`.
- Running Keycloak via compose profile does not by itself enforce auth.
- Keycloak host port defaults to `8081` (`KEYCLOAK_HOST_PORT`) to avoid frontend collisions on `8080`.

### Exchange with a Buyer

| Variable | Description | Default |
|---|---|---|
| `EXCHANGE_ENABLED` | Offer the exchange in Supplier Studio. Needs OIDC and all values below | `false` |
| `EXCHANGE_ROOT` | Existing private folder (mode `0700`) shared with the worker | unset |
| `EXCHANGE_DATABASE` | Private file with the [PostgreSQL settings](exchange-operations.md) | unset, SQLite |
| `EXCHANGE_PROVIDER` | Participant that provides the product | unset |
| `EXCHANGE_RECIPIENT` | Participant that receives it | unset |

See [Exchange with a Buyer](../features/supplier-exchange.md).

### Semantic Lookup

| Variable | Description | Default |
|---|---|---|
| `SEMANTIC_ENABLED` | Enable semantic dictionary features | `true` |
| `SEMANTIC_PREFER_IRI` | Prefer IRI values when available | `true` |
| `SEMANTIC_EMBED_CONCEPT_DESCRIPTIONS` | Generate missing concept descriptions for semantic references. Source descriptions are retained either way. | `false` |
| `SEMANTIC_ECLASS_OFFLINE_ENABLED` | Use offline ECLASS index | `true` |
| `SEMANTIC_IEC_CDD_OFFLINE_ENABLED` | Use offline IEC CDD index | `true` |
| `SEMANTIC_ECLASS_ONLINE_ENABLED` | Enable ECLASS web-service calls | `false` |
| `SEMANTIC_CACHE_TTL_SECONDS` | Semantic cache TTL | `86400` |
| `SEMANTIC_SEARCH_RATE_LIMIT_PER_MIN` | Search rate limit per minute | `60` |
| `SEMANTIC_RESOLVE_RATE_LIMIT_PER_MIN` | Resolve rate limit per minute | `120` |
| `SEMANTIC_INDEX_DIR` | Semantic index directory | `./cache/semantic` |
| `ECLASS_INDEX_PATH` | ECLASS offline index path | `./cache/semantic/eclass.json` |
| `IEC_CDD_INDEX_PATH` | IEC CDD offline index path | `./cache/semantic/iec_cdd.json` |
| `ECLASS_API_BASE` | ECLASS API base URL | unset |
| `ECLASS_SEARCH_URL` | ECLASS search endpoint | unset |
| `ECLASS_RESOLVE_URL` | ECLASS resolve endpoint | unset |
| `ECLASS_CERT_PATH` | Client certificate path | unset |
| `ECLASS_KEY_PATH` | Client key path | unset |
| `ECLASS_CERT_PASSWORD` | Certificate passphrase | unset |

### Magic Import and LLM Settings

| Variable | Description | Default |
|---|---|---|
| `MAGIC_IMPORT_ENABLED` | Enable Magic Import APIs | `true` |
| `MAGIC_IMPORT_LLM_PROVIDER` | Provider (`openai`, `anthropic`, `openrouter`, `local`) | `openai` |
| `MAGIC_IMPORT_LLM_MODEL` | Active LLM model | `gpt-5.5` |
| `MAGIC_IMPORT_LLM_MAX_RETRIES` | LLM SDK retry attempts per request | `0` |
| `OPENAI_API_KEY` | OpenAI API key | unset |
| `ANTHROPIC_API_KEY` | Anthropic API key | unset |
| `OPENROUTER_API_KEY` | OpenRouter API key | unset |
| `OPENAI_BASE_URL` | Custom OpenAI-compatible base URL | unset |
| `OLLAMA_BASE_URL` | Local Ollama URL | `http://localhost:11434` |
| `SETTINGS_STORAGE_DIR` | Encrypted settings store path | `./cache/settings` |
| `FEATURE_FLAGS_DIR` | Optional shared runtime switch directory on the same filesystem | `SETTINGS_STORAGE_DIR`, or `/app/cache/dataspace/runtime` in Compose and the Kubernetes sandbox |
| `SETTINGS_ENCRYPTION_KEY` | Fernet key for encrypting stored provider secrets | unset (auto-generated at runtime if missing) |
| `MAGIC_IMPORT_CONFIDENCE_THRESHOLD` | Confidence threshold | `0.80` |
| `MAGIC_IMPORT_OCR_ENABLED` | Enable OCR fallback | `true` |
| `MAGIC_IMPORT_OCR_LANGUAGE` | OCR language bundle | `eng+deu` |
| `MAGIC_IMPORT_OCR_DPI` | OCR resolution | `300` |
| `MAGIC_IMPORT_MAX_PDF_SIZE_MB` | Max PDF size | `50` |
| `MAGIC_IMPORT_JOB_TTL_HOURS` | Job retention time | `24` |
| `MAGIC_IMPORT_VALIDATION_MODE` | Validation mode (`warn`, `strict`, `off`) | `warn` |
| `MAGIC_IMPORT_ALLOW_VULNERABLE_PYMUPDF` | Allow production Magic Import PDF parsing with a PyMuPDF/MuPDF build that is vulnerable or unknown; use only with an external sandbox | `false` |
| `CELERY_BROKER_URL` | Celery broker URL | `redis://localhost:6379/0` |
| `CELERY_RESULT_BACKEND` | Celery result backend URL | `redis://localhost:6379/0` |

Security/operations note:
- For HA, multi-replica, or ephemeral-storage deployments, set a stable `SETTINGS_ENCRYPTION_KEY` explicitly to avoid losing access to previously encrypted provider credentials after restart/reschedule.

### Template Knowledge

| Variable | Description | Default |
|---|---|---|
| `TEMPLATE_KNOWLEDGE_ENABLED` | Enable template knowledge indexing | `true` |
| `TEMPLATE_KNOWLEDGE_EMBEDDING_MODEL` | Embedding model name | `nomic-embed-text` |
| `TEMPLATE_KNOWLEDGE_AUTO_BUILD` | Build knowledge index on startup | `false` |

### Dataspace and Integration

| Variable | Description | Default |
|---|---|---|
| `DATASPACE_ENABLED` | Enable dataspace endpoints and workflows. A [switch stored from the editor](../features/dataspace-publishing.md#quick-start-local) takes precedence and applies without a restart | `false` |
| `DATASPACE_CACHE_DIR` | Dataspace cache directory | `./cache/dataspace` |
| `DATASPACE_DEFAULT_ENVIRONMENT` | Default target environment | `sandbox` |
| `DATASPACE_DEFAULT_EDC_MODE` | Default EDC mode (`tractus-x`, `aas-extension`) | `tractus-x` |
| `BASYX_AAS_SERVER_URL` | BaSyx AAS Server URL | `http://basyx-aas-server:4001` |
| `BASYX_REGISTRY_URL` | BaSyx Registry URL | `http://basyx-registry:4002` |
| `EDC_CONTROL_PLANE_URL` | EDC control plane URL | `http://edc-control-plane:19192` |
| `EDC_DATA_PLANE_URL` | EDC data plane URL | `http://edc-data-plane:19291` |
| `EDC_API_KEY` | EDC Management API key, also used by the EDC health check | unset (`edc-api-key` in Docker Compose) |
| `EDC_ALLOWED_PROVIDER_URLS` | JSON array of exact operator-approved DSP addresses for [catalog and negotiation access](../features/dataspace-publishing.md#catalog-and-negotiation-access) | `[]` |
| `EDC_AAS_EXTENSION_URL` | Alternate AAS extension URL | unset |
| `DTR_URL` | Digital Twin Registry URL | `http://dtr:4003` |
| `VAULT_URL` | Vault URL | `http://vault:8200` |
| `VAULT_TOKEN` | Vault token | unset |
| `CATENA_X_PORTAL_URL` | Catena-X portal URL | unset |
| `CATENA_X_BPN` | Business Partner Number | unset |
| `PLC4X_BRIDGE_ENABLED` | Enable PLC4X bridge integration | `false` |
| `PLC4X_BRIDGE_URL` | PLC4X bridge URL | unset |
| `MNESTIX_ENABLED` | Enable Mnestix browser integration in the app UI | `false` |
| `MNESTIX_URL` | Browser-accessible Mnestix base URL | `http://mnestix:3000` |
| `MNESTIX_HOST_BIND` | Host interface used by the optional Mnestix compose profile | `127.0.0.1` |
| `MNESTIX_HOST_PORT` | Host port used by the optional Mnestix compose profile | `3001` |
| `MNESTIX_SECRET_ENC_KEY` | Encryption key of Mnestix in Compose: a base64-encoded 32-byte key | a local placeholder |
| `MNESTIX_NEXTAUTH_SECRET` | Session secret of Mnestix in Compose | a local placeholder |

In the Kubernetes manifests, Mnestix reads the last two from the keys of the same names in the Secret `dataspace-secrets` (`kubernetes/base/dataspace/dataspace-secrets.yaml`). The file sets the same local placeholders, which anyone can read in the repository. Replace both in every cluster that is not a local test.

#### Kubernetes dataspace settings

The [optional sandbox](../features/dataspace-publishing.md#kubernetes-sandbox)
builds `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `VAULT_URL`, `DTR_URL`,
`EDC_CONTROL_PLANE_URL`, `EDC_DATA_PLANE_URL` and `BASYX_AAS_SERVER_URL` from
rendered Service names. The obsolete `REDIS_URL` entry in the editor
ConfigMap has been removed. The API and worker share `FEATURE_FLAGS_DIR`,
`DATASPACE_CACHE_DIR` and the same EDC key and endpoint. Beat has no mount
for customer records. All three set `MAGIC_IMPORT_ENABLED=false`.

Supply credentials from outside Git. The `dataspace-secrets` examples include
the PostgreSQL administrator, DTR and EDC role credentials, the Vault dev
token, the EDC management key, participant ID and Mnestix secrets. The DTR
uses `EDC_PARTICIPANT_ID` as its owning tenant. Its local profile accepts
unauthenticated requests. The six identity settings in `dataspace-config`
are placeholders for local startup only.

### Feature Flags for Additional Tools

| Variable | Description | Default |
|---|---|---|
| `DPP_ENABLED` | Enable DPP builder | `false` |
| `SAMM_ENABLED` | Enable SAMM converter | `true` |
| `SAMM_DEFAULT_NAMESPACE` | Default SAMM namespace | `org.idta.generated` |
| `OPCUA_BRIDGE_ENABLED` | Enable OPC UA bridge tooling | `true` |
| `OPCUA_DEFAULT_NAMESPACE` | Default OPC UA namespace | `urn:idta:generated:aas` |

## Frontend

| Variable | Description | Default |
|---|---|---|
| `VITE_API_URL` | Backend API base URL | `http://localhost:8000` |
| `VITE_PORT` | Local Vite dev server port | `8080` |
| `VITE_PCF_TOOLS_ENABLED` | Show/hide PCF tools in UI | enabled unless explicitly `false` |
| `VITE_PCF_ACTIVITY_LIST_SEMANTIC_IDS` | Semantic IDs treated as activity-list fields | built-in list |
| `VITE_PCF_ACTIVITY_LIST_IDSHORTS` | `idShort` names treated as activity-list fields | built-in list |

## Compose Profile Notes

- `docker compose up` starts backend, frontend, and Redis.
- `--profile magic-import` adds `celery-worker` for the `magic-import` queue. Disabling Magic Import also stops queued PDF processing and scheduled cleanup at execution time.
- `--profile dataspace` adds dataspace infrastructure and `dataspace-worker` for the `dataspace` queue. Enable both profiles to consume both. See [worker and cache migration](../features/dataspace-publishing.md#background-worker-and-upgrades) before upgrading an existing deployment.
- The dataspace profile starts the DTR without sign-in, published on `127.0.0.1:4003` (`DTR_HOST_BIND` sets another address), and the EDC with placeholder identity settings: `EDC_IAM_ISSUER_ID`, `EDC_IAM_STS_OAUTH_CLIENT_ID`, `EDC_IAM_STS_OAUTH_CLIENT_SECRET_ALIAS`, `EDC_IAM_STS_DIM_URL` and `TX_IAM_IATP_BDRS_SERVER_URL`. Set them for a real dataspace.
- `--profile dataspace --profile mnestix` additionally starts Mnestix on `127.0.0.1:3001`; set `MNESTIX_ENABLED=true` to expose the AAS Browser in the app UI. Mnestix starts with placeholders for its encryption key and its session secret; set `MNESTIX_SECRET_ENC_KEY` (a base64-encoded 32-byte key) and `MNESTIX_NEXTAUTH_SECRET` for anything but a local run. `--profile mnestix` alone starts Mnestix with the two BaSyx services.
- `--profile plc` adds PLC4X bridge plus required BaSyx services.
- `--profile auth` starts Keycloak. The development Compose file sets `OIDC_ENABLED=false` explicitly. A shell variable alone cannot override that literal. Override the backend service environment in your deployment, verify the resolved service settings and test access with and without a token.
- Keycloak maps to host `8081` by default and can run alongside the frontend.
- In a shared deployment, enforce HTTPS and authentication at the gateway for both the frontend and backend, including `/api/studio/*`. Studio routes have no per-user authentication dependency. Prevent direct access to backend ports that would bypass the gateway.

### Compose Host-Port Overrides

| Variable | Description | Default |
|---|---|---|
| `KEYCLOAK_HOST_PORT` | Host port mapped to Keycloak container `8080` | `8081` |
| `VAULT_HOST_PORT` | Host port mapped to Vault container `8200` | `8200` |

### Local dataspace ports

These Compose address overrides default to `127.0.0.1`. The table shows host ports for the optional services. Configure authentication, network controls and non-development credentials before exposing any of them. A public data plane does not require the management API to listen publicly.

| Variable | Host ports | Service |
|---|---|---|
| `BASYX_HOST_BIND` | 4001, 4002 | AAS server and registry |
| `DTR_HOST_BIND` | 4003 | Local registry without authentication |
| `EDC_MANAGEMENT_HOST_BIND` | 19192 | EDC management |
| `EDC_PUBLIC_HOST_BIND` | 19291 | EDC data plane |
| `VAULT_HOST_BIND` | 8200 by default | Development Vault |
| `DATASPACE_POSTGRES_HOST_BIND` | 5433 | Dataspace PostgreSQL |
| `MNESTIX_HOST_BIND` | 3001 by default | Mnestix browser |
| `PLC_BRIDGE_HOST_BIND` | 8090 | PLC bridge |
