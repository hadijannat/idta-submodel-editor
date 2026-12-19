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
| `REDIS_URL` | Optional Redis endpoint for distributed caching | unset |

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
| `DATASPACE_ENABLED` | Enable dataspace endpoints and workflows | `false` |
| `DATASPACE_CACHE_DIR` | Dataspace cache directory | `./cache/dataspace` |
| `DATASPACE_DEFAULT_ENVIRONMENT` | Default target environment | `sandbox` |
| `DATASPACE_DEFAULT_EDC_MODE` | Default EDC mode (`tractus-x`, `aas-extension`) | `tractus-x` |
| `BASYX_AAS_SERVER_URL` | BaSyx AAS Server URL | `http://basyx-aas-server:4001` |
| `BASYX_REGISTRY_URL` | BaSyx Registry URL | `http://basyx-registry:4002` |
| `EDC_CONTROL_PLANE_URL` | EDC control plane URL | `http://edc-control-plane:19192` |
| `EDC_DATA_PLANE_URL` | EDC data plane URL | `http://edc-data-plane:19291` |
| `EDC_API_KEY` | EDC Management API key, also used by the EDC health check | unset (`edc-api-key` in Docker Compose) |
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

Every other value of that Secret is a local placeholder as well: `POSTGRES_PASSWORD`, `DTR_DB_PASSWORD`, `EDC_DB_PASSWORD`, `VAULT_DEV_ROOT_TOKEN` and `EDC_API_KEY`. Replace each one in every cluster that is not a local test. Postgres creates the database users of the DTR and the EDC with `DTR_DB_PASSWORD` and `EDC_DB_PASSWORD` when it initialises an empty volume, and it does not read them again.

The EDC of the Kubernetes manifests reads its identity settings from the ConfigMap `dataspace-config` (`kubernetes/base/dataspace/dataspace-configmap.yaml`), which holds a local placeholder for each. Set all six for a real dataspace.

| Key of `dataspace-config` | Description | Placeholder |
|---|---|---|
| `EDC_IAM_ISSUER_ID` | DID of the connector | `did:web:edc.invalid` |
| `EDC_IAM_STS_OAUTH_TOKEN_URL` | Token address of the secure token service | `http://sts.invalid/token` |
| `EDC_IAM_STS_OAUTH_CLIENT_ID` | Client ID at the secure token service | `local-client` |
| `EDC_IAM_STS_OAUTH_CLIENT_SECRET_ALIAS` | Name of the Vault entry that holds the client secret | `local-sts-client-secret` |
| `EDC_IAM_STS_DIM_URL` | Address of the Decentralized Identity Management service | `http://dim.invalid` |
| `TX_IAM_IATP_BDRS_SERVER_URL` | Address of the BPN-DID Resolution Service | `http://bdrs.invalid` |

The DTR of the Kubernetes manifests runs without sign-in, as in Compose. Every pod in the cluster can reach its Service.

With the dataspace component, the backend of the Kubernetes manifests gets `DATASPACE_ENABLED`, `VAULT_TOKEN` and `EDC_API_KEY` from `dataspace-config` and `dataspace-secrets`, and `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `VAULT_URL`, `DTR_URL`, `EDC_CONTROL_PLANE_URL`, `EDC_DATA_PLANE_URL` and `BASYX_AAS_SERVER_URL` built from the `*_HOST` keys of `dataspace-config`, so they follow a `namePrefix` (`kubernetes/base/dataspace/backend-patch.yaml`). The Celery worker and Celery beat of the component get the queue in the same way. Without the component the manifests set none of these.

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
- `--profile magic-import` adds a Celery worker.
- `--profile dataspace` adds dataspace infrastructure and the same Celery worker.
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
