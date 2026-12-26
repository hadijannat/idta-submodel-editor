# Managed Supplier Studio

Use this profile to evaluate a single organisation's [Phase A file handoff](../planning/11-phase-a.md).
The site must approve its own network, identities, data handling, recovery and release.
The profile provides one HTTPS application, English and German, the Studio API and
private metrics. It serves neither the Classic API nor the dataspace connectors.
The general Kubernetes overlay does not configure this profile.

Before site use, assign the [support roles, incident routes and patch window](studio-support.md).

## Boundaries and recovery responsibilities

| Owner | What to keep | What to test before admitting users |
|---|---|---|
| Platform | Approved OCI digest, rendered manifests, site CA, gateway routes and current and previous secret references | Two independent installations, denied traffic from outside the gateway, server certificate verification, upgrade, rollback and complete outage |
| Identity | Realm backup, stable subject IDs, client settings, signing keys and role approvals | Revoke a role, replace a key, expire a token, lose and recover the key service |
| User and buyer | Private draft export, original request, agreed quantities, attachment digests, delivery, inspection report | Restore into a new browser and compare the retained delivery with the buyer's own request |
| Operations | Restricted logs, incident and support contacts, alerts, retention periods and deletion process | Find a failed request by ID, restore the log store and demonstrate the agreed recovery point |

The web service is stateless for product data. Every review sends the relevant files
to the service. Back up browser drafts before switching device, clearing storage
or changing application version. A backup can contain confidential material.
Do not put backups in tickets, Git, screenshots, telemetry or public test runs.

Use an individual browser profile on a managed device. The app selects a separate
IndexedDB name from the issuer and subject. That helps prevent an accidental
account mix-up. Anyone with access to the browser profile or its underlying
storage may still read local data. Locking the workspace clears the in-memory
access token and hides the editor until the same user returns with the same roles.
It leaves local files and the identity-provider session in place. Sign out of
the identity service and close the browser profile when leaving the device.
Prohibit shared terminals unless the site provides isolated, disposable profiles
and an approved backup process.

## Move all products to a clean profile

Use **Back up products…** on the Products screen after saving changes. Choose
**Prepare backup**. Check the draft, attachment and activity counts. Download
both the product file and its SHA-256 checksum. Confirm both downloads
completed. A browser can cancel a download after Studio hands it off.

* One product set holds 1–100 drafts, up to 35 MiB including the file
  contents and JSON framing. It includes product identities, values, buyer
  requirements, attachments, spreadsheet rows, history and source notes.
  Use individual draft backups when a set exceeds those limits.
* Keep the unencrypted product file in approved private storage. Retain the
  checksum separately with an authenticated record of the source and date.
  Keep the original requests, inspection records and accepted deliveries
  independently. Saved buyer profiles, import mappings, undo data, tokens,
  previous delivery approvals and editor preferences are excluded.
* A managed backup includes a salted check of the signed-in workspace. It
  helps prevent accidentally sending drafts from another account to the
  service. Anyone with file access can still read the contents. Protect the
  file and checksum against replacement. Neither identifies a trusted signer.

On a clean profile, sign in with the same issuer, subject and author access.
Choose **Restore products…**. Select the product file and the separately
retained checksum, or paste its 64 hexadecimal characters. Check the service
and data handling policy before choosing **Check all products**. The browser
checks the entire file, workspace and every draft digest before sending any
draft for validation. Each file goes through the normal single-draft endpoint.
An error keeps the catalogue empty. Investigate the indicated position using
the private original.

Check the totals and choose **Restore all products**. The application stores
the full set and shared attachment contents in one IndexedDB transaction.
An intervening product in another tab stops the write. It never replaces
existing drafts. Each restored draft has a fresh local ID and revision
sequence. The product identifiers in the model remain unchanged. Source
notes are marked as restored. Reload, compare the activity and file counts,
run a fresh review and independently inspect the resulting delivery.

Test this procedure before removing the original profile, changing identity
configuration or updating the service. This is a user-controlled snapshot.
It cannot recover newer edits, provide continuous backup or coordinate
multiple authors in a shared server-side workspace.

## Set up the identity service

Use a maintained Keycloak deployment with HTTPS, protected administration,
site-approved multifactor authentication, short access tokens and backed-up keys.
The [Keycloak endpoints](https://www.keycloak.org/securing-apps/oidc-layers)
must be reachable at the configured issuer. The operator owns the public
DNS entry, clock synchronisation, TLS chain and trusted proxy configuration.

1. Choose one dedicated editor origin such as `https://studio.example.org`.
   Use a separate realm URL such as `https://login.example.org/realms/supplier`.
   Keep the exact scheme, port and path stable. Omit a trailing slash.
2. Create a public OpenID Connect client `studio-web`. Allow only the standard
   authorization code flow. Require PKCE S256. Disable direct password grants
   and the implicit flow. Allow only the editor origin and the exact callback
   `https://studio.example.org/studio-assets/signed-in.html`. Keep the issuer
   parameter in the authorization response. Never use a wildcard callback.
3. Create a distinct API audience `studio-api`. Add it to the access token with
   an audience mapper. Include only approved API client roles under
   `resource_access.studio-api.roles`. Avoid default assignments. Restrict
   client scopes to the approved role map and remove unrelated claims.
4. Sign access tokens with RS256. Provide the public signing keys at the realm's
   `/protocol/openid-connect/certs` endpoint. Set an access lifetime of ten
   minutes or less. The service rejects lifetimes above fifteen minutes.
   It checks the signature, exact issuer, API audience, authorised client,
   subject, issued-at time, expiry and Bearer type. See the
   [JWT deployment guidance](https://www.rfc-editor.org/rfc/rfc8725.html) and
   [OAuth security guidance](https://www.rfc-editor.org/rfc/rfc9700.html).
5. Issue distinct accounts. Separate the person approving an order from the
   supplier author by site policy. A combination of assigned roles grants their
   union. A successful inspection establishes a file comparison. It cannot
   independently prove the sender, business approval or physical product.

| Client role | Granted actions |
|---|---|
| `issue` | Design and issue a buyer request |
| `author` | Open product data, map a part type, review a product or batch and create deliveries |
| `inspect` | Compare an incoming delivery with the independently retained order and, when selected, the [separate quantity agreement](offline-inspection.md#use-the-same-agreement-in-the-browser) |
| `monitor` | Read `/ops/metrics` with a valid token. With a [dedicated collector](studio-monitoring.md), only its exact client, subject and single role can read metrics. |

All three workspace roles can read the catalogue and guides, validate a request
and open a request for that purpose. Other file uploads require an author.
The unauthenticated surface includes the UI assets, the public issuer and client
identifiers and minimal live and ready probes. Protect the editor origin as a
whole at the gateway. Do not expose metrics at a public route.

## Install on an approved cluster

The renderer writes a Kubernetes List to standard output. It does not read
secret values, create a namespace or contact a cluster. Use a dedicated namespace
with [restricted pod admission](https://kubernetes.io/docs/concepts/security/pod-security-standards/),
a working NetworkPolicy provider, a verified registry and two schedulable nodes.
The spread rule prefers different nodes. Verify placement and disruption
behaviour on the actual cluster. Two pods on one host do not provide host failover.

Provision these objects through the site's secret manager.

* `studio-auth` is a Secret with one `SECRET_KEY` entry. Use at least 32 bytes
  of independent random material encoded as a printable secret. It pseudonymises
  log actors. It does not sign access tokens or encrypt browser drafts.
* `studio-tls` is a TLS Secret with the certificate chain and matching private
  key for the host name the gateway verifies. The pod reads `tls.crt` and
  `tls.key` from a read-only volume. The process runs as UID and GID 10001.
* For a private identity CA, provision the ConfigMap `studio-identity-ca` with
  `ca.pem` and add `--ca studio-identity-ca`. Otherwise the service uses its
  system trust store. The browser also needs to trust both HTTPS origins.

Obtain the exact verified image reference independently. The following addresses
are documentation examples. Replace them with approved values. Check the context,
namespace and manifest diff before a site operator applies anything.

```sh
python deploy/studio/render.py \
  --namespace supplier-studio --image "$VERIFIED_STUDIO_IMAGE" \
  --issuer https://login.example.org/realms/supplier \
  --client-id studio-web --audience studio-api \
  --secret studio-auth --tls studio-tls \
  --ingress-namespace gateway-system \
  --identity-ip 192.0.2.25 --identity-ip 192.0.2.26 > studio.json
kubectl --context "$APPROVED_CONTEXT" apply --dry-run=server -f studio.json
kubectl --context "$APPROVED_CONTEXT" diff -f studio.json
```

The service is ClusterIP port 443, forwarding HTTPS to 8443. By default, only
pods labelled `studio-access=gateway` in the chosen gateway namespace should
be able to reach it. Enabling the [collector](studio-monitoring.md) adds one
peer matching its own namespace and pod label, plus per-worker DNS discovery.
The egress rule covers cluster DNS and the supplied identity addresses and port.
Adjust the DNS rule for node-local DNS or another DNS implementation. Coordinate
address changes with the operator before rotating the login endpoint. Test actual
traffic from allowed and denied clients. Kubernetes accepting a policy object
does not demonstrate enforcement.

Configure the gateway separately. Serve the editor and API on one origin at the
root. Preserve paths, credentials and response headers. For TLS termination at the
gateway, verify the upstream chain, name and SNI. Reject other hosts. Suppress
authorization headers, query strings, callback codes, uploaded content and
response bodies in logs. Set rate, connection, timeout, body and concurrency
limits appropriate to the approved files. Ensure the gateway permits the sign-in
popup and cross-window callback on that origin. Keep third-party scripts,
shared caches and unrelated applications off this origin.

The image accepts up to 256 Uvicorn connections per process with a three-second
idle timeout. Each worker separately budgets 32 units for active uploads.
A normal small review takes one unit. Small file imports take four. Requests over
1 MiB take eight. Batches, unknown lengths and requests over 4 MiB take sixteen.
Existing file and total body limits still apply. A busy worker returns 429 with
a retry interval. Saturation at the outer server can return 503. Rehearse the
largest approved cases and the expected mix before setting quotas.

## Observe, rotate and recover

* Poll `/health/live` for liveness and `/health/ready` for access to usable
  identity keys. A cached set remains usable for at most five minutes. A new
  key ID can trigger an earlier refresh, limited to once every five seconds.
  An expired cache with no reachable key source returns 503. A revoked user
  may still hold a valid signed token until it expires. For emergency revocation
  block the affected route, revoke sessions at the issuer and restart affected
  workers after replacing the keys. Verify all replicas before reopening.
* Keep the old public key available until its final approved token expires
  during a routine rotation. Add the new key before switching the signer.
  Roll pods on TLS key, CA or audit-secret changes. Retain the previous secret
  reference for rollback. Rotating the audit secret changes actor pseudonyms.
  Preserving the issuer and subject preserves the local draft partition.
* Collect structured `studio.request` events and `X-Request-ID` in a restricted
  sink. A request event contains a trace ID, time, actor pseudonym when known,
  route template, method, status and duration. It does not identify a specific
  purchase order. Check gateway and identity logs separately. Restrict access to
  the event store. Protect it against edits and enforce the approved retention.
* Follow the [private monitoring procedure](studio-monitoring.md). Collect
  `studio_http_request_seconds` and `studio_operations_total` per replica through the protected route
  with a short-lived monitor credential. Never put tokens in URLs or deployment
  files. Alert on missing scrapes, sustained 429 and 5xx responses, identity
  failures, high latency, restarts and memory pressure. Check the client-side
  latency and integrity reports separately. Use the site-approved threshold and
  evaluation window for paging.
* Before updating, export drafts and retain one known-good delivery plus its
  original order outside the browser. Record the previous verified image, manifest
  and compatible identity, CA and secret versions. Use a rolling update with
  zero unavailable replicas. Stop after a data mismatch or incorrect permission.
  Restore the entire previous manifest if configuration changed. A deployment
  rollback alone cannot restore overwritten Secrets or identity objects.
  Verify readiness, role refusals, draft recovery and reinspection from another
  browser. Record both time to service and time to verified business recovery.
  Do not claim a recovery point for the identity or backup systems without
  testing them independently.

### Reopen after identity recovery

Keep ingress closed during a recovery. Reconcile accounts and role changes
since the last backup with the independent access register. Close restored
sessions at the issuer and confirm refresh credentials have been revoked.
If a key may have been disclosed, replace it and restart every verifier before
reopening. Keep clocks synchronised.

For a restored realm, record the UTC Unix second when the last permission or
session change completed. Render every managed Studio replica with
`--reject-tokens-through SECONDS`, or supply
`STUDIO_REJECT_TOKENS_THROUGH=SECONDS` to the managed image. The setting is
a ten-digit Unix timestamp in seconds. Zero, the default, disables this
additional check. A future timestamp stops startup. A token issued in the
specified second or earlier receives HTTP 401 even if its signature and expiry
remain valid. This affects **all users**, including monitors. Issue fresh
tokens after that second. Test an old token, a fresh allowed account and an
account that has lost access on every replica before allowing traffic.

Keep the checkpoint in subsequent deployments, including rollbacks, until all
older credentials have expired or are independently invalidated. An earlier
image may ignore this setting. Keep that image isolated until expiry or key
replacement and a successful refusal test. This setting does not revoke a
refresh credential, change an account or protect other services that accept
tokens from the issuer.

## Repeat the local rehearsal

Use an isolated local Docker engine with a Unix socket, Python 3.11 or later
with the repository's backend dependencies, a compatible Node runtime and
Chromium. Install the browser locally if necessary. Only the image pull, build
and dependency installation require access to external repositories.
The rehearsal creates a private test CA, loopback ports and a temporary
Keycloak development realm with generated users. It pins the two public keys
inside the Chromium test process. It leaves the workstation trust store alone.

```sh
npm ci --prefix frontend --ignore-scripts
frontend/node_modules/.bin/playwright install chromium
python -m unittest discover -s deploy/studio -p 'test_*.py'
python -m unittest discover -s deploy/studio/qa -p 'test_*.py'
docker pull "$(PYTHONPATH=deploy/studio/qa python -c 'from lab import KEYCLOAK; print(KEYCLOAK)')"
docker build --build-arg REVISION="$(git rev-parse HEAD)" \
  -f deploy/studio/Dockerfile -t supplier-studio:review .
work=$(mktemp -d)
python deploy/studio/qa/rehearse.py --image supplier-studio:review \
  --output "$work/rehearsal.json"
python deploy/studio/qa/keyboard.py --image supplier-studio:review \
  --output "$work/keyboard.json"
PYTHONPATH=backend python deploy/studio/qa/trial.py --image supplier-studio:review \
  --plan preflight --output "$work/preflight"
```

Supply `--previous` with an earlier local managed image for a real upgrade and
rollback. Without it the test measures a same-image restart. The browser script
checks distinct accounts and denied actions, locks, focus, backup, a fresh
profile, buyer inspection, signing key replacement and an automated accessibility
scan. It saves only redacted results. Review the [user trial](../planning/11-phase-a.md#acceptance-record)
with human participants before claiming usability.

The keyboard run follows the buyer, supplier and inspector in both languages.
It uses Tab to reach the actual Studio controls, Enter and Space for activation,
and typing for two edits. It checks the focused target for obstruction, drives
four file choosers and reopens the draft in a fresh profile. From a newly
opened or restored product heading, Tab once and press Enter to move to Review.
Tab twice and press Enter to move to Buyer requirements. Press Enter again to
open the selected action. Escape returns from the shortcut list to the heading.

The run checks 15 states in each language at 1440 × 900, 640 × 450 and
320 × 225 CSS pixels. It repeats 640 × 450 with forced colours and 320 × 225
with increased line, paragraph, letter and word spacing. The report retains
counts and hashes. The request and product must agree across all ten runs.
The test automates the identity provider and native file selection. Chromium
viewport sizes, axe checks and emulated settings leave actual browser zoom,
screen readers, operating-system themes and first-use testing to human review.

Use `--plan eight-hours` in place of `preflight` with a fresh directory for a
sustained run. There are 25 isolated Chromium sessions and a wave of 25 reviews
every 30 seconds, including the first and last waves. Each response must match
one of four reviewed P-402 fixtures, including both JSON and XML packages.
The two larger packages exercise five submodels as a service workload. They
do not expand the three-guide support matrix. Report all launch delays, sample
counts, refusals, errors and digest differences. An interrupted run remains
incomplete. The default run measures one web container, one local network and synthetic
data. Re-run the agreed workload at the buyer site on a verified release.

### Verify every protected operation

Use the local prerequisites above with the managed web lock installed and
the temporary Keycloak and PostgreSQL images. The browser test has no option
for pointing it at a live organisation.

```bash
docker pull "$(PYTHONPATH=deploy/studio/qa python -c 'from database_lab import POSTGRES; print(POSTGRES)')"
PYTHONPATH=backend python deploy/studio/qa/access.py \
  --image supplier-studio:review --output "$work/access.json"
```

The versioned policy in `deploy/studio/access.json` lists each role grant
independently of the web server. The backend tests compare it with all
protected routes, seven file purposes and three review modes. Test the same
22 operations under seven separate browser profiles, including a signed-out
visitor, an account with no grants, each single role and a combination of
the three workspace roles. Use real inputs from the synthetic P05 delivery
and check their meaning after success. The 154 attempts must include 59
verified results, 22 sign-in challenges and 73 refusals. Each response must
carry a unique request ID and disable caching. Denials expose only a message.

The report reconciles every measured request with its browser profile and
the server audit. It counts sign-in and startup requests separately from the
154 attempts. The default exercise covers the browser monitoring role. Run
the [private collector checks](studio-monitoring.md) for a dedicated
monitoring identity and verify that it cannot enter a workspace. Before
field use, repeat the allowed and refused cases with approved site accounts,
the actual gateway and the agreed separation of roles.

### Measure the proposed two-replica workload

The paired run uses Keycloak in start mode with PostgreSQL over TLS. Use
the same prerequisites and a fresh output directory for each run. Supply
the verified local image ID instead of the example tag for release evidence.

```bash
docker pull "$(PYTHONPATH=deploy/studio/qa python -c 'from database_lab import POSTGRES; print(POSTGRES)')"
PYTHONPATH=backend python deploy/studio/qa/trial.py --postgres --pair \
  --image supplier-studio:review --plan preflight --output "$work/two-copies"
PYTHONPATH=backend python deploy/studio/qa/trial.py --postgres \
  --image supplier-studio:review --plan burst --output "$work/burst"
```

| Plan | Accounts | Waves at 30 s intervals | Expected reviews | Duration between first and last launches |
|---|---:|---:|---:|---:|
| `preflight` | 25 | 3 | 75 | 1 min |
| `eight-hours` | 25 | 961 | 24,025 | 8 h |
| `burst` | 50 | 11 | 550 | 5 min |
| `twenty-four-hours` | 25 | 2,881 | 72,025 | 24 h |

The last two plans require `--postgres` and always use a pair. For the other
plans, add `--postgres --pair` for two copies, or omit `--pair` for the
single-container reference with three CPUs. Both paired processes run the
same digest, with two CPUs and 1,536 MiB each, as in the managed manifests.
A temporary loopback endpoint distributes new TCP connections in turn. It
forwards TLS intact and makes no retries. There is one host, local storage
and one identity service. Kubernetes, ingress controller behaviour and a
real site network need separate measurements.

The coordinator checks the UTC duration against its monotonic clock, checks
every scheduled launch within five seconds, and recomputes overlap from all
browser timestamps. It rejects a truncated series, a missing account, an
unverified success or an unexpected refusal. The p95 and service error limits
are the same for every plan. Each server has its own live event stream. Both
must serve reviews in every paired wave. Match every response, restore the
private journal and count the expected reviews for each account before
accepting the run. Review `trial.json` for totals, limits, account counts,
replica distribution, case latency, integrity and recovery. Preserve the
redacted `samples.jsonl` if a check fails. Starting again creates a new run.
Adding partial runs together cannot establish uninterrupted service.

#### Recalculate a two-replica report offline

Give the reviewer the original `samples.jsonl` and `trial.json` from a
completed paired run. Record their SHA-256 digests separately when collecting
the files. Use the reviewed `deploy/studio/qa/review_trial.py` from this
revision on Linux or macOS with Python 3.11 or later. No containers, site
credentials, network access or installed packages are needed for this check.

```bash
python3 -I -S deploy/studio/qa/review_trial.py \
  --image "$VERIFIED_IMAGE_ID" --plan burst \
  --samples "$work/burst/samples.jsonl" --samples-sha256 "$SAMPLES_SHA256" \
  --report "$work/burst/trial.json" --report-sha256 "$REPORT_SHA256"
```

Choose the plan independently. Supply the verified local Docker image ID
(`sha256:` followed by 64 lower-case hex digits). Image tags and index
digests serve different purposes. Use digests obtained through a trusted
channel. If both file
digests are omitted, the command still prints the hashes and reports
`fileDigestsChecked: false`. Comparing two files from the same untrusted
source cannot establish authenticity.

| Exit | Result | Meaning |
|---|---|---|
| 0 | `consistent` | Redacted observations reproduce the report and meet the lab thresholds. |
| 1 | `hold` | Calculations agree and a threshold was missed. Preserve the original files. |
| 2 | `invalid` | Missing evidence, a different workload, inconsistent figures or a file check failed. |

The reviewer checks the four payload pins, profile, sample sequence, sign-in
rounds, UTC and elapsed time, overlap, per-case percentiles and recovery
totals. It reads completed paired runs only, with the reviewed Keycloak and
PostgreSQL versions. Record trace IDs and account mappings only in the
controlled original exercise. Redacted files cannot re-establish the private
journal match, prove what ran, or establish site performance. A new workload
or dependency pin needs its own review. Keep that decision separate from
operational acceptance.

Use the 50-account run to test twice this proposed peak. Agree the real peak,
duration and mix with the operator before using either plan for qualification.
Keep the load driver on an independent host for site measurements. These
commands intentionally accept only a disposable local lab.

### Move an order between browser engines

Install the NSS `certutil` tool (`libnss3-tools` on Ubuntu or `nss` with
Homebrew). With the same local build, installed frontend and temporary output
folder, run the following additional check.

```bash
docker pull "$(PYTHONPATH=deploy/studio/qa python -c 'from engines import PLAYWRIGHT; print(PLAYWRIGHT)')"
python deploy/studio/qa/engines.py --image supplier-studio:review \
  --output "$work/engines.json"
```

This checks six independent English and German handoffs in Playwright’s
Chromium, Firefox and WebKit. Each browser issues a fresh request, saves a
draft, switches accounts, restores into empty storage and inspects a delivery.
Each of the six backups then crosses to a different engine and language.
The receiving browser verifies both the original ZIP and a regenerated ZIP
against the original buyer request. Compare the order and inner AASX digests
across runs. Each ZIP must match its own inspection record. The ZIP can change
when the delivery report is regenerated.

The host runs the local Chromium check with the same temporary public key
pins as the upgrade rehearsal. Firefox and WebKit run as a non-root user in
the pinned Linux browser container. Encrypted connections from its loopback
ports reach only the two named services on the new Docker network. Firefox
uses a new NSS certificate database in each profile. WebKit reads the lab CA
inside the container. The script never installs a CA into the host. It checks
browser responses against the service audit log and excludes the order bytes,
identity records and individual request IDs from the final report.

Repeat with your supported browser versions, access tools, network policies
and real identity provider before making a support commitment. Playwright
WebKit is an engine check. Safari and managed mobile devices still require
separate testing.

### Recover the identity database and check revoked access

The [Keycloak import and export guide](https://www.keycloak.org/server/importExport)
describes which state a realm export omits. This drill restores an actual
PostgreSQL database, including the identity records, signing keys and active
ordinary sessions. Keycloak runs in `start` mode with a local cache. Its
database connections use TLS, the private lab CA and hostname verification.
The lab creates a fresh network and a new memory-backed database with no
published database port. Use the same image and output folder as above.

```bash
docker pull "$(PYTHONPATH=deploy/studio/qa python -c 'from database_lab import POSTGRES; print(POSTGRES)')"
python deploy/studio/qa/identity_recovery.py --image supplier-studio:review \
  --output "$work/identity.json"
PYTHONPATH=backend python deploy/studio/qa/trial.py --postgres \
  --image supplier-studio:review --plan preflight --output "$work/postgres-preflight"
```

The first command after the pull exercises a cold restore.

1. A fixture operator disables an account. A consistent
   [database dump](https://www.postgresql.org/docs/18/backup-dump.html)
   is encrypted, written to private storage, read back and checked against its
   receipt. The recovery point is measured from the beginning of the dump.
2. The operator disables another account after the checkpoint. The drill stops
   Studio, removes the identity service and destroys its database. It restores
   into an empty database with fresh database credentials. The new server has
   no realm import file.
3. Before starting Studio, compare all eight subjects, the public signing keys,
   ordinary session identifiers and access approvals. The older backup must
   expose exactly one stale authorisation. Disable that account, end every
   recovered session, verify closure and set the Studio token checkpoint.
4. Sign in again. With the signing keys unchanged, the old token must receive
   HTTP 401. Check both disabled accounts at the issuer. Verify the original
   author's workspace, restore the saved draft, inspect both deliveries, repeat
   the role checks and match all API responses to the combined audit trail.

The second command after the pull selects the same database configuration for
a load preflight. It has no recovery administrator. Retain `--postgres` when
using the eight-hour plan to measure that profile.

This test keeps its backup key and simulated access register in the test
process. All containers run on the same host. A site still needs independent
encrypted backups and key custody, an approved change register, checks for
federation and offline credentials, all replicas, a real loss window and a
separate recovery host. Test any identity extensions and external stores
explicitly. Never use the fixture operator or these credentials on a live site.

### Interrupt identity verification without closing the draft

Run the following separately in the disposable lab. Allow at least six minutes.
It never connects to a site identity service. The test stops only its temporary
Keycloak container and keeps the database, Studio, signed-in browser and
product draft running.

```bash
python deploy/studio/qa/identity_outage.py --image supplier-studio:review \
  --output "$work/identity-outage.json"
```

A successful review can still use a valid access token and a cached signing
key immediately after disconnection. The test waits for real cache expiry
without changing the clock or token. It checks liveness and readiness every
five seconds until the latter returns 503. It rejects early expiry and a late
transition, allowing for the measured startup interval, polling and response
time. Liveness must stay 200 at every sample.

Two attempts after expiry must withhold the package, report and ready
indicator. A locally saved draft backup must retain the exact bytes and
both attachments. After restarting the identity service from its existing
database, retry in the same tab and compare the actual AASX download to the
first review digest. Both refusals and all three successful review responses
must match the server audit trail. The observed sequence applies to one
container behind a direct TLS connection. Check actual probe routing, user
messaging, sign-in, session expiry and recovery with the site's own gateway
and identity service before setting an outage target.

## Recover restricted request records

The web process emits one `studio.request` event per API or operations
request. The site owns the collector, transport, storage and retention.
Use the following drill on a private host separate from the primary collector.
Agree on the interval, routes, clock source and incident time with the operator.
Retain two independent streams for the same traffic, including refusals.

1. Export newline-delimited UTF-8 JSON from the **backup** of the application
   event store. Each line contains exactly `event`, `request`, `time`, `method`,
   `route`, `status`, `actor` and `milliseconds`. Strip the collector envelope.
   Keep the route template, including placeholders. Never include a URL,
   query string, token, body or username.
2. Independently export the **gateway or client** observations. Each line
   contains only `request` (the `X-Request-ID` response header), `time` (response
   Unix seconds), `method`, `route` and `status`. Use the same route templates and
   the same handling of unknown methods and routes. A response without a
   request ID is a discrepancy. Keep it in the incident record and investigate.
   Do not generate this second export from the first.
3. At capture time, retain SHA-256 digests of both exact exports and the
   interval boundaries in a separately protected record. Verify its issuer
   and access controls before using it. Recover both exports using the site's
   backup process. Keep the primary store offline for the drill.
4. Fill the variables below from the protected record. Use a fresh output
   name inside an access-controlled directory on an encrypted filesystem
   with hard links. The program uses only the Python standard library.

```sh
umask 077
python deploy/studio/qa/recover_audit.py \
  --events "$private/events.jsonl" --events-sha256 "$events_digest" \
  --witness "$private/gateway.jsonl" --witness-sha256 "$gateway_digest" \
  --incident "$cutoff_epoch_seconds" --max-age 900 \
  --output "$private/recovered.sqlite"
```

The program requires a unique, matching request ID on both sides. It compares
the method, route and status and permits at most 30 seconds between completion
observations. It rejects records after the cutoff, changed bytes, unknown
fields, incomplete lines and a stale last observation. Before exposing the
index it reopens it and runs SQLite's integrity check. A successful report
contains aggregate counts and timestamps. Keep the index private. To find an
incident, look up the request ID in the `requests` table with a parameterised
query. Apply the approved deletion schedule to every copy.

A quiet service may fail the freshness check. Include an agreed, authenticated
monitor probe in the interval so the last observation is meaningful. Confirm
coverage at both ends of the interval independently. A matching pair of
incomplete exports cannot reveal an omission shared by both sources. Measure
the full outage from loss of service through retrieval and verification.
Record missing events, the newest recoverable point and any recovery gaps for
the identity service, configuration, customer backups and log store separately.
The script times only the local rebuild. Its freshness check alone cannot
establish an operational recovery point.

### How the disposable trial checks recovery

The upgrade rehearsal compares Chromium response IDs with the Studio event
stream before the update, on the candidate and after rollback. The service
trial separately saves only review events and browser observations in private
temporary files. It copies new records to a second directory every ten waves
and at shutdown, flushes both files and closes the primary journal. It removes
that primary directory before rebuilding into an empty directory. The report
checks every response and the per-account counts. An incomplete collector,
a checkpoint gap above 15 minutes or a verification time above four hours
cannot pass. Raw request IDs and pseudonyms are excluded from the retained
samples and reports. The process uses one host and controlled shutdown.
Test abrupt host loss and independent backups separately at the site.

## Test a local cluster and recover the service

Use the preceding browser setup with an isolated local Docker engine,
[kind v0.31.0](https://github.com/kubernetes-sigs/kind/releases/tag/v0.31.0)
and a kubectl client compatible with Kubernetes 1.35. This exercise runs
a control plane, two workers, a synthetic identity service and two installations
with two replicas each. Ensure the workstation has space for the node images
and capacity for the whole test. The browser uses a local port forward. Four
separate test pods check the
[network policy](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
from inside the cluster.

Run at the repository root. Supply the verified local image digest for a
candidate exercise. The example uses the development tag built above.

```sh
docker pull "$(PYTHONPATH=deploy/studio/qa python -c 'from local_cluster import NODE; print(NODE)')"
python deploy/studio/qa/cluster.py --image supplier-studio:review \
  --output "$work/cluster.json"
```

The exercise creates a dedicated bridge and cluster name. It passes a new
temporary kubeconfig to the client and confirms the local endpoint and all
three node names before installing resources. The only change to the rendered
pod spec is an entry for the synthetic identity hostname. The deployment uses
the loaded image digest, private test CA, TLS and client roles. The test removes
its own resources at exit. Keep the redacted report outside the cluster.

* **Placement and policy.** Confirm the runtime digest on both workers in each
  installation. Each application pod resolves the service through cluster DNS.
  A matching gateway completes TLS and reads readiness. Clients with the wrong
  label or namespace must fail. Both service pods must fail to reach an
  unrelated test listener. Successful controls before and after each group
  distinguish a blocked path from a stopped service.
* **Business recovery.** Run the issuer, author and inspector journeys. Inspect
  the first installation's delivery against the original request in the second
  installation. Use a new browser and recover an exported draft. Check role
  refusals and audit redaction before changing the deployment.
* **Continuity.** Replace one replica and then submit an invalid identity
  configuration. Require both previous pods to remain ready during the rejected
  rollout. Undo it. Check the gateway with fresh TLS connections during both
  operations. Review the sample count and largest interval, including periods
  between samples.
* **Cold recovery.** Stop all primary replicas. Restore the reviewed manifest
  with a new audit key. Verify the gateway and inspect the retained and
  regenerated deliveries. The same test accounts must receive new audit
  pseudonyms. Record time to readiness and time to verified business recovery.

Run the suite again after changing the node image, policy or identity
configuration. On the target installation, check the actual gateway, DNS,
issuer, audit sink, backup restore, retention and available failure domains.
The two local installations share a host, control plane, CA and identity
service. A rehearsal cannot establish site availability or a recovery point
for independently operated systems.

## Check large and mixed catalogues

The catalogue check exercises the signed-in author and a separate installation
of the [offline verifier](offline-inspection.md). Use a test image whose digest
you have verified and the wheel from the same commit. A fresh buyer environment
is important because the import check must run against the installed package.

```sh
python3 -m venv "$work/buyer"
buyer="$work/buyer/bin/python"
"$buyer" -m pip install --only-binary=:all: --require-hashes -r deploy/studio/buyer.lock
"$buyer" -m pip install --no-index --no-deps "$BUNDLE"/idta_smt-*.whl
"$buyer" -m pip check
python deploy/studio/qa/catalogue.py --image "$IMAGE" --buyer-python "$buyer" \
  --output "$work/catalogue.json"
```

This imports 100 synthetic CSV rows, with Unicode, quoted manufacturer names,
leading zeroes and two real attachments per product. It cancels a second
preview, reloads the browser, signs in again and downloads the ZIP. A separate
buyer process matches every file, language, identifier, serial, link, postal
code and attachment to the source spreadsheet. The summary records digests,
row order and elapsed times, with sign-in outside the review time.

An eight-row Excel sheet has three valid products. The check expects refusal
of a missing serial number, both occurrences of a duplicate asset identifier,
an unknown asset kind and a missing logo. Every row must appear once in the
manifest. A blocked row must have an explanation and no associated file.
This uses the synthetic Buyer A version 1 profile for Digital Nameplate.
V2 orders, migrations, different templates and other spreadsheet sizes need
their own results.

### Undo a spreadsheet import

Cancelling a preview leaves storage unchanged. After a successful import,
open **Products → Undo last import…**. Check the source file and the counts
of products to remove and restore. Cancel to leave the workspace untouched,
or confirm to remove all new rows and restore each updated draft with its
previous files. Restoring advances its revision and records the action in
the product history. Saved column mappings, unrelated products and
already downloaded packages are unaffected.

Only the latest import in this browser workspace has an undo record. The
record survives reload. It keeps earlier versions and their file references
locally until another spreadsheet import, an edit or deletion of any affected
product, undo, or **Keep products and discard undo data…**. This last option
has a separate confirmation and leaves the imported products in place.
Export backups before closing a temporary profile or transferring work.

The storage transaction checks the import token and every affected revision
together. If another tab changed the import, no part of the undo is applied.
Reload and compare the latest versions. The browser test checks this with
two tabs, a replaced pair of attachments and fresh sign-ins. It also undoes
all 100 CSV rows and all eight workbook rows, then reopens the workspace to
check for orphaned files.
