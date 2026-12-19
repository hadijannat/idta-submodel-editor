# Dataspace Publishing (Manufacturing-X / Catena-X)

Connect your submodels to a dataspace with a guided wizard, Vault-backed credential storage, and real health checks. The connector supports sandbox mode for local testing and Catena-X / Manufacturing-X environments for production-aligned deployments.

---

## Highlights

- **Wizard-based onboarding** with environment selection and EDC mode
- **Policy Builder** — Visual ODRL policy construction with pre-built templates
- **Multiple Environments** — Sandbox, Catena-X Test, Catena-X Production
- **EDC Modes** — Tractus-X EDC or AAS Extension mode
- **Vault-backed secrets** (required for non-sandbox environments)
- **Health-driven status** (Connected / Degraded / Failed) based on real endpoint checks
- **Contract Negotiation** — Full EDC contract workflow with asset/policy/agreement management
- **Audit Logging** — Track all dataspace operations

---

## Quick Start (Local)

```bash
# Start core stack
docker compose up -d

# Enable dataspace in backend + configure Vault token
DATASPACE_ENABLED=true VAULT_TOKEN=dev-root-token docker compose up -d backend

# Start Vault, the DTR, the EDC and the Celery worker (dataspace profile), with the same settings
DATASPACE_ENABLED=true VAULT_TOKEN=dev-root-token docker compose --profile dataspace up -d vault dtr edc-control-plane edc-data-plane celery-worker
```

The DTR and the EDC need the `postgres-dataspace` service. Compose starts it with them.

!!! note "The DTR and the EDC run with local settings"
    `docker-compose.yaml` starts both for use on your own machine:

    - The DTR runs with the `local` profile of its image, without an identity provider. It accepts every request, so Compose publishes its port on `127.0.0.1` only. `DTR_HOST_BIND` sets another address.
    - The EDC control plane and data plane (Tractus-X EDC 0.7.3) do not start without identity settings. Compose gives them placeholders: `EDC_IAM_ISSUER_ID`, `EDC_IAM_STS_OAUTH_CLIENT_ID`, `EDC_IAM_STS_OAUTH_CLIENT_SECRET_ALIAS`, `EDC_IAM_STS_DIM_URL` and `TX_IAM_IATP_BDRS_SERVER_URL`. With them the EDC serves its management API, which connecting and publishing use. The placeholder addresses do not exist, so the EDC cannot get a token for another connector. Set the five variables in `.env` for a real dataspace.

In the editor, the **Dataspace Publishing** card stores the switch. Outside development, only an administrator can change it. `ENV` defaults to `development`, and there no administrator is needed: with sign-in off, which is the default, anyone who can reach the backend can change it. The stored setting takes precedence over `DATASPACE_ENABLED`.

A running backend does not apply a stored switch completely. After you change it, restart every backend process and then reload the editor. Until every process has restarted:

- Switching off: a backend process that stored the switch refuses dataspace requests at once. Other processes that are already running, such as the other backend replicas in the Kubernetes deployment, go on accepting them.
- Switching on: a backend process that started with dataspace off has no dataspace API, even the process that stored the switch.
- The card and the wizard step keep their earlier state, because the list of tools follows the stored setting only when a backend process starts.

A restart does not remove dataspace tasks that are already queued. They still run.

If the tool has become unavailable while its step is open, the step explains why. **Back** returns to **Review & Export**.

## Full Dataspace Stack (EDC + DTR + BaSyx)

The full dataspace profile uses public images (Tractus-X, BaSyx, Vault, Postgres). Start directly:

```bash
docker compose --profile dataspace up -d
```

The BaSyx AAS server answers on port 4001 and the BaSyx registry on port 4002. Both are BaSyx 2 (`2.0.0-milestone-17`) and serve the API of AAS Part 2, version 3: shells under `/shells`, submodels under `/submodels`, and shell descriptors under `/shell-descriptors`. They keep their data in memory, so a restart empties them. A shell stored on the server is registered at the registry under `http://basyx-aas-server:4001`.

The dataspace component of the Kubernetes manifests (`kubernetes/base/dataspace`) names the same two images with the same settings. It has no volume for BaSyx, so there too a restart of a pod empties it.

The component can be switched on in an overlay that renames its resources with a `namePrefix`. The `*_HOST` keys of `dataspace-config` hold the names of its Services. kustomize renames these values together with the Services (`kubernetes/base/dataspace/name-reference.yaml`), and the deployments build their addresses from them, as in `http://$(BASYX_REGISTRY_HOST):4002`. A Service name written into another value is not renamed. The component gives the backend its addresses in the same way (`kubernetes/base/dataspace/backend-patch.yaml`). Without the component the backend deployment has no dataspace settings.

The component starts Postgres, Vault, the DTR and the EDC with local settings, as Compose does:

- The DTR runs with the `local` profile of its image, without an identity provider, and accepts every request. Its Service has no address outside the cluster, and every pod in the cluster can reach it. Use it for a local test only.
- The EDC control plane and data plane come from Docker Hub (`tractusx/edc-controlplane-postgresql-hashicorp-vault:0.7.3` and `tractusx/edc-dataplane-hashicorp-vault:0.7.3`). They read six identity settings from `dataspace-config`: the five placeholders of Compose and `EDC_IAM_STS_OAUTH_TOKEN_URL`. Every address among them ends in `.invalid` and does not exist, so the EDC serves its management API and cannot get a token for another connector. Set the six keys in your overlay for a real dataspace.
- Every value of the Secret `dataspace-secrets` (`kubernetes/base/dataspace/dataspace-secrets.yaml`) is a local placeholder that anyone can read in the repository: the Postgres password, the database passwords of the DTR and the EDC, the Vault root token, the EDC API key and the two values of Mnestix. Replace each one in every cluster that is not a local test, and keep the real values out of the repository.
- Postgres creates the database users of the DTR and the EDC with the names and passwords of that Secret (`DTR_DB_USER`, `DTR_DB_PASSWORD`, `EDC_DB_USER`, `EDC_DB_PASSWORD`). It does so once, when it initialises an empty volume. After a later change of a password in the Secret, change it in the database as well (`ALTER USER`), or Postgres refuses the DTR or the EDC. The init script of an earlier version of the manifests created the users with the passwords `dtr_password` and `edc_password`, so a volume that it initialised does not fit the Secret. Start from an empty volume.
- The DTR and the control plane wait for Postgres before they start, the control plane also for Vault, and the data plane for the control plane. From an empty namespace the five pods are ready after about two and a half minutes in a local cluster.

The component also makes the editor use these services:

- Redis (`redis-dataspace`) holds the task queue and keeps it over a restart, as in Compose.
- A Celery worker runs the tasks. It is the image of the backend with another command, and it shares the volume claim of the backend, because the dataspace records are files on it. The claim therefore has to stay `ReadWriteMany`.
- The backend gets the queue, `DATASPACE_ENABLED`, `VAULT_URL`, `VAULT_TOKEN`, `EDC_API_KEY` and the addresses of the DTR, the EDC and the BaSyx server, each built from a `*_HOST` key. It stores the addresses in every connection it creates, and the worker reads them from there.
- Celery beat, which Compose does not start, queues the health check of all connections every five minutes and the removal of Magic Import jobs older than `MAGIC_IMPORT_JOB_TTL_HOURS` once a day, at 03:00 UTC. Run one beat only, because each further one queues every task once more.
- The worker and beat check the same settings at their start as the backend: in production none of them starts with the placeholder `SECRET_KEY` or without `OIDC_ENABLED=true`.

Without the component the manifests have no queue, no worker and no beat. `REDIS_URL` of the ConfigMap `submodel-editor-config` names a host `redis` that the manifests do not contain, and no code of the backend uses the setting.

---

## Environments

The connector supports multiple dataspace environments:

| Environment | Description | Use Case |
|-------------|-------------|----------|
| `sandbox` | Local development stack | Development, testing |
| `catena-x-test` | Catena-X test environment | Integration testing |
| `catena-x-prod` | Catena-X production | Production deployment |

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
    "form_data": { ... },
    "policy_id": "policy_456"
  }'
```

### 3. Monitor Status

```bash
# Get publication status
curl /api/dataspace/publications/pub_789

# List all publications
curl /api/dataspace/publications?connection_id=conn_123
```

### Background Worker

Connecting, reconnecting, publishing and updating are done by a Celery worker, so each request returns before the work is done. Without a running worker the tasks wait in Redis, and the connection or publication keeps its `configuring_edc`, `pending` or `updating` status. In Docker Compose the worker is the `celery-worker` service. It starts with the `dataspace` profile and with the `magic-import` profile, and it reads `DATASPACE_ENABLED`, `VAULT_URL` and `VAULT_TOKEN` as the backend does. Set them in `.env` or for every `docker compose` command that starts one of the two, as the Quick Start does, so that both services get the same values.

If Redis cannot be reached, the request still succeeds, and its task is not queued. When the connection is refused, the request waits about 20 seconds first. No timeout is set for a Redis that accepts the connection and does not answer.

- **Connecting, publishing**: the `message` of the response says that the work was not started. The connection keeps its `configuring_edc` status and the publication its `pending` status. Reconnect, or send the publication again with `PUT /api/dataspace/publications/{id}`, once Redis is back.
- **Reconnecting**: the connection keeps its earlier status and error, and the `message` says that reconnecting was not started.
- **Updating**: the publication keeps its earlier status and form data, and the response shows them. Send the update again.
- **Unpublishing**: the publication keeps its earlier status, and the `message` says that unpublishing was not started.
- **Disconnecting with `unpublish_all`**: one task is queued for each publication that is `pending`, `published` or `updating`, up to the first that cannot be queued. A publication in another status, such as `failed`, gets no task. The connection is removed. `unpublished_count` counts the publications whose unpublish was queued, and the `message` says for how many it was not.

A second update or unpublish of the same publication, or a second reconnect of the same connection, waits until the first request has ended, so it can take about 20 seconds longer. This holds for one backend process. Several backend processes that share the stored records do not wait for each other.

### Health Checks

A connection becomes `connected` only when every component answers its health check. Otherwise it becomes `degraded`.

- **DTR**: `GET` on `/health`, then `/actuator/health`, then the URL itself. The first answer below 400 counts.
- **EDC** (mode `tractus-x`): one asset query, `POST /management/v3/assets/request` on `EDC_CONTROL_PLANE_URL`, with the API key in the `X-Api-Key` header. The Tractus-X EDC has no health path on its management port, so the check uses the API that publishing uses later. The key is the one stored in Vault for the connection, or else `EDC_API_KEY`.
- **EDC** (mode `aas-extension`): the same three paths as the DTR.

The message of a failed EDC check says whether the EDC rejected the API key, whether no key is set, or which HTTP status the EDC returned.

In Docker Compose, `EDC_API_KEY` goes to the backend, the Celery worker and the EDC control plane, and it defaults to `edc-api-key`. Change it in `.env` so that all three get the same value.

---

## Configuration

| Variable | Description | Default |
|----------|-------------|---------|
| `DATASPACE_ENABLED` | Enable dataspace features | false |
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

Published submodels can be explored using the embedded Mnestix AAS Browser:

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
