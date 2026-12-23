# Dataspace Publishing (Manufacturing-X / Catena-X)

The wizard checks the configured endpoints and uses Vault for external credentials. In the sandbox you can practise publishing and withdrawing identifiers. The editor keeps the form and policy locally. A sandbox success does not send an AAS to BaSyx, create a remote offer or prove that a partner received your data. External publication and withdrawal are unavailable until their providers can confirm the requested operation.

**Product direction.** Dataspace, Policy Builder and the isolated Classic
sandbox are retained. The [Supplier Studio exchange roadmap](../planning/08-dataspace-qualification.md)
describes future qualification for named partners. The local profile below is
for development with synthetic data. Changing identity settings alone cannot
enable verified external exchange.

---

## Highlights

- **Wizard-based onboarding** with environment selection and EDC mode
- **Policy Builder** — Visual ODRL policy construction with pre-built templates
- **Multiple Environments** — Sandbox, Catena-X Test, Catena-X Production
- **EDC Modes** — Tractus-X EDC or AAS Extension mode
- **Vault-backed secrets** (required for non-sandbox environments)
- **Health-driven status** (Connected / Degraded / Failed) based on real endpoint checks
- **Contract negotiation** with separate asset, policy and agreement views
- **Audit Logging** — Track all dataspace operations

---

## Quick Start (Local)

```bash
# Start core stack
docker compose up -d

# Enable dataspace in backend + configure Vault token
DATASPACE_ENABLED=true VAULT_TOKEN=dev-root-token docker compose up -d backend

# Start Vault, the DTR, the EDC and the Celery worker (dataspace profile), with the same settings
DATASPACE_ENABLED=true VAULT_TOKEN=dev-root-token docker compose --profile dataspace up -d vault dtr edc-control-plane edc-data-plane dataspace-worker
```

The DTR and the EDC need the `postgres-dataspace` service. Compose starts it with them.

!!! note "The DTR and the EDC run with local settings"
    `docker-compose.yaml` starts both for use on your own machine:

    - The DTR runs with the `local` profile of its image, without an identity provider. It accepts every request, so Compose publishes its port on `127.0.0.1` only. `DTR_HOST_BIND` sets another address.
    - The EDC control plane and data plane (Tractus-X EDC 0.7.3) do not start without identity settings. Compose gives them placeholders: `EDC_IAM_ISSUER_ID`, `EDC_IAM_STS_OAUTH_CLIENT_ID`, `EDC_IAM_STS_OAUTH_CLIENT_SECRET_ALIAS`, `EDC_IAM_STS_DIM_URL` and `TX_IAM_IATP_BDRS_SERVER_URL`. With them the EDC serves its management API for health checks. The placeholder addresses do not exist, so the EDC cannot get a token for another connector. Use operator-provided values only in an explicitly authorised test environment. They do not enable verified publication or withdrawal.

In the editor, the **Dataspace Publishing** card stores the switch. Outside development, only an administrator can change it. `ENV` defaults to `development`, and there no administrator is needed: with sign-in off, which is the default, anyone who can reach the backend can change it. The stored setting takes precedence over `DATASPACE_ENABLED`.

A stored switch takes effect in every running backend process and worker without a restart. The API and worker must share the switch directory (`FEATURE_FLAGS_DIR`, defaulting to `SETTINGS_STORAGE_DIR`). Compose puts the switch in `/app/cache/dataspace/runtime` so the dataspace worker need not read stored AI credentials. A process with a settings folder of its own does not see a switch that another process stored.

- Every dataspace request checks the stored switch. While dataspace is off, the dataspace API answers `503` with the code `FEATURE_DISABLED`, also in a process that started with dataspace on. Once it is on, the API answers, also in a process that started with dataspace off.
- The list of tools follows the stored switch. The card and the wizard step change at once in the browser that stored the switch, and in other browsers when they next load the editor.
- Workers check the switch before contacting a provider. If you disable the feature after dispatch, current publication jobs record a retryable failure and preserve the targets. Re-enable the feature and retry. Scheduled checks, older jobs without an operation ID and other task types skip the work. A call already running may complete.

A process notices a change through the settings file, normally on its next request. It also reads the file again when its copy is more than five seconds old, so a shared volume that reports file changes late delays the switch by about that long.

If the tool has become unavailable while its step is open, the step explains why. **Back** returns to **Review & Export**.

### Local network access

Compose binds BaSyx, the DTR, both EDC ports, development Vault, the dataspace database, Mnestix and the PLC bridge to loopback by default. Other containers reach them by service name. See [host binding options](../reference/configuration.md#local-dataspace-ports) for explicit overrides. Keep the local profile isolated. Its development credentials and simulated identity settings are unsuitable for a shared network.

## Full Dataspace Stack (EDC + DTR + BaSyx)

The full dataspace profile uses public images (Tractus-X, BaSyx, Vault, Postgres). Start directly:

```bash
DATASPACE_ENABLED=true VAULT_TOKEN=dev-root-token docker compose --profile dataspace up -d
```

The BaSyx AAS server answers on port 4001 and the BaSyx registry on port 4002. Both are BaSyx 2 (`2.0.0-milestone-17`) and serve the API of AAS Part 2, version 3: shells under `/shells`, submodels under `/submodels`, and shell descriptors under `/shell-descriptors`. They keep their data in memory, so a restart empties them. A shell stored on the server is registered at the registry under `http://basyx-aas-server:4001`.

The dataspace component of the Kubernetes manifests (`kubernetes/base/dataspace`) names the same two images with the same settings. It has no volume for BaSyx, so there too a restart of a pod empties it.

### Kubernetes sandbox

Use the optional component for isolated tests with synthetic data. By default,
the editor has no dataspace queue, worker or scheduler. To render a local
sandbox, add the following to a **copy** of the development overlay's
`kustomization.yaml`. Include the component in exactly one place.

```yaml
components:
  - ../../base/dataspace
```

From the repository root of the unchanged checkout, run
`python .github/scripts/check_kubernetes_addresses.py`
and `python .github/scripts/verify_kubernetes_component.py` with PyYAML and
`kubectl` installed. These checks render temporary copies of the unmodified
base and overlays with the component off and on. They make no changes to a
cluster. The checker resolves Service names, namespaces, TCP ports, environment
references and command arguments. It allows exact Ingress hosts and three
reserved identity placeholders in their own settings. The component tests
check selectors, storage, worker queues and the intended network policy.

| Workload | What to verify |
|---|---|
| API | Supply an actual backend image and a frontend image. The example registry is a placeholder. Use the same backend image for the API, worker, worker startup check and Beat. Keep the existing production secret and OIDC checks enabled. |
| Redis | The broker and result backend use the same rendered Service on port 6379. The Redis process writes an append-only log to its own claim. The readiness probe rejects a loading response while the log is restored. Test recovery of outstanding jobs before relying on the storage. |
| Worker | The startup check waits for the API's readiness endpoint. The worker consumes only `dataspace` and mounts only the `dataspace` directory of the API claim. It uses the same EDC management URL and runtime switches as the API. The targeted readiness ping requires Redis. Repeated ping failures mark the worker unready without terminating in-flight work. Kubernetes restarts the container if Celery exits. |
| Beat | Run one scheduler per broker. It queues a connection health check every five minutes. Its local schedule file is temporary. Check the worker logs for actual execution. A successful dispatch alone cannot establish connector health. |
| Registry and connector | PostgreSQL creates the registry and EDC users on first initialization. The DTR uses its bundled Liquibase migrations. The EDC control plane waits for PostgreSQL and Vault. The data plane waits for the control plane. Both expose startup, readiness and liveness under `/api/check/` on their default ports. |

The component disables Magic Import on the API, worker and Beat. It supplies
no PDF consumer. An installation that also needs PDFs must provision a separate
`magic-import` consumer, its credentials and its own shared PDF storage before
enabling the API and scheduled cleanup. Compose does not start Beat.

**Keep the sandbox isolated.** The DTR local profile does not authenticate
the caller. A tenant header affects which records it returns and can be supplied
by a caller. Vault uses dev mode, Redis has no authentication and all example
credentials are public. The identity URLs ending in `.invalid` deliberately
cannot establish trust. The production overlay exercises name prefixes and
configuration checks only. It does not turn this component into an authenticated
exchange.

Use a dedicated namespace where only trusted administrators can create or
relabel pods. The component's [NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
restricts ingress by namespace-local pod labels and port. It needs a network
plugin that enforces policies. Other policies can add access. Verify blocked
and permitted connections in the target environment and restrict egress
separately. Keep component ports private. The existing editor Ingress still routes
`/api`. Disable public ingress or restrict it to authenticated operators before
enabling the sandbox. For a local Mnestix session, use
an authorized loopback-only port forward. A direct DTR test uses
`/api/v3/shell-descriptors` and the configured owning tenant. Sandbox
publication in the editor still changes only its own records.

### Overlay compatibility and recovery

Keep `namePrefix` on both overlays. The `*_HOST` keys of `dataspace-config`
hold Service names. The rules in `kubernetes/base/dataspace/name-reference.yaml`
rename them with their Services. Containers build addresses such as
`http://$(BASYX_REGISTRY_HOST):4002` after reading the host. A Service name
embedded in a longer literal does not follow a rename.

1. Stop submissions and Beat. Let workers drain the queue, reconcile any
   unfinished jobs and stop the workers. Keep both Deployments at zero
   replicas in the upgrade manifests. Back up the database, queue, cache and
   current manifests. Record Deployment and Service selectors and volume bindings.
2. Check that the editor claim supports `ReadWriteMany`, UID 1000, hard links,
   atomic replacement and cross-pod file locking. The API migrates the
   existing switch to `dataspace/runtime` on that same filesystem. A storage
   class named `standard` alone does not guarantee these capabilities.
3. Older component installations may have `app.kubernetes.io/part-of: dataspace`
   on the **editor's** Deployment and Service selectors. Deployment selectors
   are immutable. If the selectors differ, use a planned replacement with
   traffic stopped or a parallel installation. Switch both Services only
   after the replacement pods are ready. Keep the original claims.
4. For an existing PostgreSQL volume, verify the two roles, passwords and
   schema grants. The initialization script runs only on an empty data
   directory. For a fresh claim, verify the mounted data directory is empty,
   including any filesystem-created directories such as `lost+found`.
   Rotating a Secret alone does not rotate a database password. Check the
   backup and migrations on a copy before upgrading.
5. Wait for the new API rollout to finish and all old API pods to exit.
   An old replica can pass the worker's startup check. Confirm the saved
   `dataspace_enabled` value and its source through `GET /api/settings/features`
   before restoring worker replicas. Verify worker readiness, then restore
   one Beat replica. Check endpoints, a worker restart and broker recovery
   before accepting submissions.
6. If a check fails, stop submissions and Beat, reconcile work, stop workers and
   restore the prior images, selectors, configuration and matching state
   together. Keep the old claims until rollback has been verified.

**Migrating a custom overlay.** If your overlay used the former BaSyx
`/data` mount, back up any custom contents and verify the replacement
storage before pruning the old claim. Check every patch and workload that reads
`dataspace-config` before updating. This version removes the following
full-address keys from that ConfigMap.

- `BASYX_AAS_SERVER_URL`, `BASYX_REGISTRY_URL`, `DTR_URL`
- `VAULT_URL`, `EDC_CONTROL_PLANE_URL`, `EDC_PROTOCOL_URL`
- `EDC_PUBLIC_URL`, `EDC_DSP_CALLBACK_ADDRESS`, `EDC_DATA_PLANE_URL`
- `EDC_DATA_CONTROL_URL`, `MNESTIX_URL`, `DATASPACE_BASYX_URL`
- `DATASPACE_REGISTRY_URL`, `DATASPACE_DTR_URL`, `DATASPACE_EDC_MANAGEMENT_URL`

For example, replace the ConfigMap reference to `BASYX_REGISTRY_URL` by
reading `BASYX_REGISTRY_HOST` first and defining the workload's URL as
`http://$(BASYX_REGISTRY_HOST):4002` after it in the same container.
The old `BASYX_AASX_UPLOAD_ENABLED` switch was specific to BaSyx 1.
Render the overlay and check every expanded address before rollout.

---

## Environments

The environment selects an onboarding configuration. Only the sandbox simulates publication.

| Environment | Description | Use Case |
|-------------|-------------|----------|
| `sandbox` | Local development stack | Development, testing |
| `catena-x-test` | Catena-X test environment | Integration testing |
| `catena-x-prod` | Catena-X production settings | Onboarding and connectivity checks |
| `manufacturing-x` | Manufacturing-X settings | Onboarding configuration |

### Selecting Environment

```bash
# Via environment variable
DATASPACE_DEFAULT_ENVIRONMENT=catena-x-test docker compose up

# Or via API
curl -X POST /api/dataspace/connections \
  -H "Content-Type: application/json" \
  -d '{"environment": "catena-x-test", "edc_mode": "tractus-x"}'
```

---

## EDC Connector Modes

Two modes are available for EDC integration:

### Tractus-X Mode (Default)

Full-featured EDC with separate control and data planes:

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│  Control Plane  │────►│   Data Plane    │────►│  Partner EDC    │
│  (Policy, Contracts)  │  (Data Transfer)│     │                 │
└─────────────────┘     └─────────────────┘     └─────────────────┘
```

**Configuration:**

```bash
EDC_CONTROL_PLANE_URL=http://edc-control-plane:19192
EDC_DATA_PLANE_URL=http://edc-data-plane:19291
EDC_API_KEY=your-api-key
```

### AAS Extension Mode

Simplified mode using EDC AAS Extension for direct AAS integration:

```
┌─────────────────┐     ┌─────────────────┐
│  EDC + AAS Ext  │────►│  Partner EDC    │
│  (All-in-one)   │     │                 │
└─────────────────┘     └─────────────────┘
```

**Configuration:**

```bash
DATASPACE_DEFAULT_EDC_MODE=aas-extension
EDC_AAS_EXTENSION_URL=http://edc-aas:8080
```

---

## Policy Builder

Create ODRL policies visually with the Policy Builder component.

### Pre-built Templates

| Template | Description |
|----------|-------------|
| `unrestricted` | Allow all access (no constraints) |
| `membership` | Require Catena-X membership verification |
| `bpn-restricted` | Restrict to specific Business Partner Numbers |

### Custom Policies

Build custom ODRL policies with:

- **Access Level Selection** — Public, membership, or restricted
- **Partner Selection** — Allow-list of BPNs
- **Element Selection** — Partial submodel access

### API Usage

```bash
# Preview ODRL from policy config
curl -X POST /api/dataspace/policies/preview \
  -H "Content-Type: application/json" \
  -d '{
    "template": "bpn-restricted",
    "allowed_bpns": ["BPNL000000000001", "BPNL000000000002"]
  }'

# Create policy
curl -X POST /api/dataspace/policies \
  -H "Content-Type: application/json" \
  -d '{
    "name": "partner-access",
    "odrl": { ... }
  }'
```

### Example ODRL Output

```json
{
  "@context": "https://www.w3.org/ns/odrl/2/",
  "@type": "Offer",
  "permission": [{
    "action": "use",
    "constraint": [{
      "leftOperand": "BusinessPartnerNumber",
      "operator": "isAnyOf",
      "rightOperand": ["BPNL000000000001", "BPNL000000000002"]
    }]
  }]
}
```

---

## Publication Workflow

### 1. Connect to Dataspace

```bash
curl -X POST /api/dataspace/connections \
  -H "Content-Type: application/json" \
  -d '{
    "environment": "sandbox",
    "edc_mode": "tractus-x"
  }'
```

### 2. Publish Submodel

```bash
curl -X POST /api/dataspace/publications \
  -H "Content-Type: application/json" \
  -d '{
    "connection_id": "conn_123",
    "template_name": "DigitalNameplate",
    "form_data": {},
    "policy": {"access_type": "membership"}
  }'
```

### 3. Monitor Status

```bash
# Get publication status
curl /api/dataspace/publications/pub_789

# List all publications
curl /api/dataspace/publications?connection_id=conn_123
```

### 4. Withdraw a publication or disconnect

Choose **Unpublish** to withdraw one registration. When you choose **Disconnect**, the connector asks to withdraw all registrations. Once the server accepts the request, it blocks new publications, updates and reconnects for that connection. Keep the view open, or return to it later. Reopening the connector checks the saved request without submitting another job.

![The connector shows a saved Digital Nameplate while a sandbox withdrawal waits for its worker.](../dataspace/withdrawal-pending.png)

| What you see | What happened | What to do |
|---|---|---|
| Unpublishing or Disconnecting | The server is waiting for one or more confirmations. | Check that the worker is running. The browser checks up to 60 times and then offers a retry. |
| Queue unavailable | The server stopped submitting jobs at the first refusal. | Restore Redis, then retry. The connection and outstanding targets remain available. |
| Withdrawal failed | A worker could not confirm the requested change. | Check the worker and feature switch, then choose **Retry withdrawal** or **Retry disconnect**. |
| Disconnected | The normal disconnect flow confirmed all withdrawals before removing the local connection. | You can onboard again. |

For `POST /api/dataspace/publications` and `PUT /api/dataspace/publications/{id}`,
check `queued` before polling. A refused POST saves a failed publication and
returns HTTP 201. Retry that record with PUT when the broker is available.
A refused PUT keeps the earlier form data. Audit listings and totals for a
signed-in user cover that user's existing connections only.

For a single `DELETE /api/dataspace/publications/{id}`, check `queued` even on HTTP 200. A true value means the broker accepted this submission. Follow `GET /api/dataspace/publications/{id}` until `unpublished` or `failed`. A false value with `already_withdrawn: true` confirms a previous withdrawal. Other false values indicate a refusal. The reported status may still reflect an older job. The sandbox supports only complete withdrawals. Setting either removal flag to false returns HTTP 422.

For the whole connection send `DELETE /api/dataspace/connections/{id}` with `{"unpublish_all":true}`. While the result is `disconnecting`, send the same method and path with `{"finalize_only":true}` to check and finish. The latter cannot start a disconnect or queue a job. It returns HTTP 409 if no disconnect has started. Stop on `disconnected`. If a response is lost, check the connection list before retrying.

- `queued_count` counts submissions accepted during this request. `unpublished_count` counts confirmed withdrawals, including earlier ones.
- `pending_count` counts outstanding jobs. `failed_count` counts items needing a retry, including items left unsent after a dispatch failure. If a retry is refused, earlier withdrawals that are still pending keep their original jobs. The browser continues checking when no publication needs a new submission. These are snapshots. A worker can finish before the next response.
- An explicit retry with `unpublish_all` replaces outstanding jobs and skips confirmed records. The API and workers use operation IDs and locked writes to ignore stale or duplicate jobs. Failed jobs keep the identifiers needed for retry.
- Disconnect removes the associated transfer records and local endpoint tokens. An authenticated user cannot read a transfer, negotiation or audit entry through a missing parent. Audit files are retained for the operator.
- The separate API option `{"force":true}` discards local records even if publications remain. It performs no withdrawal. The wizard never uses this shortcut. With `unpublish_all` or `finalize_only`, withdrawal confirmation still takes precedence.
- An external provider with unconfirmed publications returns HTTP 409 without submitting jobs. Keep its records until you can reconcile them with the operator. Authenticated requests require the stored owner. Migrate ownerless records under administrator control before switching an existing sandbox to authenticated use.

### Background worker and upgrades

The `dataspace` profile starts `dataspace-worker` on the `dataspace` queue.
The `magic-import` profile starts `celery-worker` on the `magic-import` queue.
Select both profiles to run both workers. Without the appropriate consumer,
the broker can accept a job that remains pending. Outside Compose, pass
`--queues=dataspace` to a dedicated dataspace worker. An unqualified local
worker subscribes to both queues and the legacy default queue.

Compose needs support for named volume subpaths. The backend creates
`dataspace/runtime` in the existing cache before the worker starts. On an
upgrade it links the earlier `settings/feature_flags.json` into that directory
if the new switch is absent. Both paths must be on the same filesystem with
hard-link support. Later settings changes replace only the new switch. Back up
the state first and restore it together with the old version on rollback.
The worker mounts only the dataspace subdirectory of the cache. It receives
neither the PDF volume nor the Magic Import API keys.

Set the same `DATASPACE_ENABLED`, `VAULT_URL`, `VAULT_TOKEN`, broker and result backend for both API and worker. For both connection creation and reconnect, check `queued` before polling. A refused creation saves the connection as `failed`. A degraded result means the health checks did not pass. Use **Retry** in the wizard or **Retry connection** after reopening the panel to reuse the saved ID. Reopening while the worker is still running resumes status reads without resubmitting the job. A successful submission remains in progress until the worker finishes probing the configured services. A disabled worker records a retryable failure for the current attempt. Stale submissions cannot complete a newer attempt.

While a disconnect is waiting for withdrawals, the API refuses new negotiations. An in-flight negotiation and a disconnect for the same connection run in sequence. A delayed status check cannot recreate a deleted negotiation.

A new publication becomes `failed` if dispatch is refused. Reconnect or retry the publication with PUT after restoring Redis. A refused update or reconnect preserves the previous state unless a newer operation advanced it. On PUT, check `queued` before using the stored publication status. A refusal returns `queued: false` and retry guidance even if the earlier revision is still published.

A refused transfer start or termination returns HTTP 503 and a failed audit event. Retry after restoring the broker. The start record is marked failed. A refused termination leaves the earlier transfer state in place. If the start failed while the stop was being submitted, the stop returns HTTP 409 and the log retains the failed result.

All dataspace API and worker processes must see the same switch and dataspace files. The records and lock files live in the `dataspace` directory beside `CACHE_DIR`, by default `./cache/dataspace`. Use a filesystem that supports atomic replacement and advisory file locks across all participating processes. Test locking across nodes before using shared volumes. A writable mount alone cannot guarantee this. Do not remove lock files while any process is running.

Use the same filesystem user ID for the API and worker. New or replaced state records are private to that user on Unix. Before upgrading, stop admitting requests, drain the previous workers and back up the shared state. Check the previous `celery` queue for pending jobs before switching profiles. The two dedicated workers leave that queue untouched. If it holds old work, reconcile it with the matching previous version and authorized providers before continuing. Start matching worker and API versions together. Old workers do not understand new operation IDs. A legacy job without one can only process a matching legacy record. Check pending records after a restart. To roll back, quiesce the service, drain outstanding jobs and restore the matching code and snapshot together. Never run old and new workers against the same queue during the transition.

After the drain and backup, rebuild the API and worker images together.
The Celery routing file is part of the image, outside the code bind mount.

```bash
DATASPACE_ENABLED=true VAULT_TOKEN=dev-root-token docker compose --profile dataspace up -d --build
```

Use the development token only for the isolated local stack above. Add
`--profile magic-import` before `up` if you use both profiles. The import
worker and local Redis are trusted services. The import worker still sees
the common cache. Check the owner of existing PDF volumes on upgrade.
Rebuilding initializes new volumes as the application user, and does not
change ownership of existing files. Disconnecting removes local records.
Revoke credentials in Vault separately according to your access policy.

### Health Checks

A connection becomes `connected` only when every component answers its health check. Otherwise it becomes `degraded`.

- **DTR**: `GET` on `/health`, then `/actuator/health`, then the URL itself. Only a direct HTTP 2xx response counts. The probe never forwards credentials on a redirect.
- **EDC** (mode `tractus-x`): one asset query, `POST /management/v3/assets/request` on `EDC_CONTROL_PLANE_URL`, with the API key in the `X-Api-Key` header. The Tractus-X EDC has no health path on its management port, so the check uses its management API. The key is the one stored in Vault for the connection, or else `EDC_API_KEY`.
- **EDC** (mode `aas-extension`): the same three paths as the DTR.

The message of a failed EDC check says whether the EDC rejected the API key, whether no key is set, or which HTTP status the EDC returned.

The health check uses a connection-specific Vault key first. It sends the
deployment key only when the saved EDC URL matches `EDC_CONTROL_PLANE_URL`
apart from trailing slashes. If an endpoint changes, check the saved
connection and reconcile outstanding work before replacing it. A mismatch
leaves health degraded without sending the deployment key.

In Docker Compose, `EDC_API_KEY` goes to the backend, the Celery worker and the EDC control plane, and it defaults to `edc-api-key`. Change it in `.env` so that all three get the same value.

### Catalog and negotiation access

The sandbox enables local connection and publication checks. It does not
authorize partner traffic. Saving a provider only records the address.
For catalog requests and negotiations the operator must set
`EDC_ALLOWED_PROVIDER_URLS` on the API to a JSON array of exact DSP URLs,
for example `["https://provider.example.org/api/v1/dsp"]`. The default is
`[]`. Treat a trailing slash as part of the provider address. Use trusted,
credential-free endpoints, restrict connector egress and protect the editor with authentication.

The catalog client requires a Tractus-X connection, a configured management
key and the same saved control plane URL as the health check. It ignores
keys in stored metadata. The provider address is in the request body.
Only the configured management API receives the key. After an endpoint or
permission change, recheck operator settings before retrying. If a
negotiation can no longer be refreshed, its last saved state remains visible.
A redirect never confirms a catalog request or negotiation. The API reports a
request failure for unreadable catalog JSON and malformed dataset containers.
A typed, empty DCAT catalog can omit the dataset property. Offers must
provide an identifier. A malformed offer fails the search so that an
incomplete page cannot look like the complete result. A negotiation
refresh preserves the last saved record if the reply is malformed or
another refresh has already written a newer result.

---

## Configuration

| Variable | Description | Default |
|----------|-------------|---------|
| `DATASPACE_ENABLED` | Enable dataspace features, until a switch is stored from the editor | false |
| `DATASPACE_CACHE_DIR` | Cache directory | ./cache/dataspace |
| `DATASPACE_DEFAULT_ENVIRONMENT` | Default environment | sandbox |
| `DATASPACE_DEFAULT_EDC_MODE` | Default EDC mode | tractus-x |
| `BASYX_AAS_SERVER_URL` | BaSyx AAS server URL | http://basyx-aas-server:4001 |
| `BASYX_REGISTRY_URL` | BaSyx registry URL | http://basyx-registry:4002 |
| `EDC_CONTROL_PLANE_URL` | EDC control plane URL | http://edc-control-plane:19192 |
| `EDC_DATA_PLANE_URL` | EDC data plane URL | http://edc-data-plane:19291 |
| `EDC_API_KEY` | EDC Management API key, also used by the EDC health check | - (`edc-api-key` in Docker Compose) |
| `EDC_AAS_EXTENSION_URL` | EDC AAS Extension URL | - |
| `DTR_URL` | Digital Twin Registry URL | http://dtr:4003 |
| `VAULT_URL` | Vault URL | http://vault:8200 |
| `VAULT_TOKEN` | Vault token | - |
| `CATENA_X_BPN` | Business Partner Number | - |

---

## API Reference

### Connection Management

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/dataspace/connections` | Start dataspace onboarding |
| GET | `/api/dataspace/connections` | List all connections |
| GET | `/api/dataspace/connections/{id}` | Get connection status with health |
| DELETE | `/api/dataspace/connections/{id}` | Disconnect from dataspace |
| POST | `/api/dataspace/connections/{id}/reconnect` | Reconnect failed connection |

### Publication Management

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/dataspace/publications` | Publish submodel to dataspace |
| GET | `/api/dataspace/publications` | List publications |
| GET | `/api/dataspace/publications/{id}` | Get publication details |
| PUT | `/api/dataspace/publications/{id}` | Update published submodel |
| DELETE | `/api/dataspace/publications/{id}` | Unpublish submodel |

### Policy Management

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/dataspace/policies/templates` | Get pre-built policy templates |
| POST | `/api/dataspace/policies/preview` | Preview ODRL from policy config |
| POST | `/api/dataspace/policies` | Create new policy |
| GET | `/api/dataspace/policies/{id}` | Get policy details |
| PUT | `/api/dataspace/policies/{id}` | Update policy |
| DELETE | `/api/dataspace/policies/{id}` | Delete policy |

### Health & Discovery

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/dataspace/health` | Check dataspace component health |
| GET | `/api/dataspace/environments` | List available environments |
| GET | `/api/dataspace/edc-modes` | List available EDC modes |

---

## Architecture

This diagram shows the surrounding services. The sandbox simulates the publication step locally.

The dataspace connector integrates with:

```
┌─────────────────────────────────────────────────────────────┐
│                     IDTA Editor Backend                      │
│  ┌───────────────┐  ┌───────────────┐  ┌───────────────┐   │
│  │  Connection   │  │   Publisher   │  │    Policy     │   │
│  │   Manager     │  │               │  │    Engine     │   │
│  └───────┬───────┘  └───────┬───────┘  └───────┬───────┘   │
└──────────┼──────────────────┼──────────────────┼───────────┘
           │                  │                  │
           ▼                  ▼                  ▼
┌──────────────────┐  ┌───────────────┐  ┌───────────────┐
│  Eclipse BaSyx   │  │  Tractus-X    │  │   HashiCorp   │
│   AAS Server     │  │     EDC       │  │     Vault     │
└──────────────────┘  └───────────────┘  └───────────────┘
           │                  │
           ▼                  ▼
┌──────────────────┐  ┌───────────────┐
│  Digital Twin    │  │   Partner     │
│    Registry      │  │     EDC       │
└──────────────────┘  └───────────────┘
```

- **Eclipse BaSyx AAS Server** — Hosts submodel instances
- **Catena-X Digital Twin Registry (DTR)** — Registers digital twins for discovery
- **Tractus-X EDC** — Handles sovereign data exchange with ODRL policies
- **HashiCorp Vault** — Secures credentials and certificates

---

## AAS Browser Integration

Mnestix can display submodels that you load separately into BaSyx. A simulated sandbox publication does not populate that server.

| Variable | Description | Default |
|----------|-------------|---------|
| `MNESTIX_ENABLED` | Enable AAS Browser in the app UI | false |
| `MNESTIX_URL` | Browser-accessible Mnestix instance URL | http://localhost:3001 |

Start the browser explicitly when needed:

```bash
MNESTIX_ENABLED=true docker compose --profile dataspace --profile mnestix up -d
```

Mnestix reads the shells and submodels of the BaSyx AAS server and the shell descriptors of the BaSyx registry.

!!! note "Mnestix runs with two local placeholders"
    Mnestix needs an encryption key and a session secret to start. `docker-compose.yaml` sets a placeholder for each, which anyone can read in the repository. Set `MNESTIX_SECRET_ENC_KEY` (a base64-encoded 32-byte key) and `MNESTIX_NEXTAUTH_SECRET` for anything but a local run.

The dataspace component of the Kubernetes manifests runs the same Mnestix image with the same settings. Its deployment reads the key and the session secret from the keys `MNESTIX_SECRET_ENC_KEY` and `MNESTIX_NEXTAUTH_SECRET` of the Secret `dataspace-secrets`. `kubernetes/base/dataspace/dataspace-secrets.yaml` sets the same two placeholders as Compose. Replace both in every cluster that is not a local test, and keep the real values out of the repository. `openssl rand -base64 32` prints a key of the right form.

Access at http://localhost:3001 on the host by default.

---

## See Also

- [PLC4X Bridge](plc4x-bridge.md) — Real-time PLC data for dataspace publishing
- [Template Operations](template-ops.md) — Managing template versions
- [Configuration Reference](../reference/configuration.md)
