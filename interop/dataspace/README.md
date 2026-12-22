# Isolated dataspace lab

**Decision.** Keep the Policy Builder, the isolated sandbox and the two-site onboarding plan. Use this lab for local operator engineering evidence. It makes no partner, TRL, onboarding or ecosystem certification claim. It grants no access, rollout or publication authority.

See the [sandbox guide](../../docs/features/dataspace-publishing.md) and the [offline verifier](../../docs/reference/offline-inspection.md) for product boundaries.

## Scope

DS0 checks connectivity with empty catalogues. P-402 is the first DS1 exchange fixture. The lab starts two actual Eclipse EDC 0.18.2 participants, `supplier` and `buyer`, each with a control plane and a data plane. A third participant, `denied`, authenticates with its own identity and must be refused by policy.

Each run creates fresh signed local identities and a fresh per-lab allowlist in [keys.py](keys.py). These identities are distinct from Studio OIDC users and from production DCP credentials. They never leave the lab directory.

[runtime.py](runtime.py) isolates the lab as follows.

- An `--internal` Docker network with zero published ports. Publish, host network and privileged options are refused.
- Images pinned by digest and started with `--pull never`.
- Read-only root, `noexec` tmpfs, all capabilities dropped and `no-new-privileges`.
- A local `unix://` Docker endpoint only. `DOCKER_HOST` overrides are refused.
- Removal only of containers carrying this run's label. Incomplete cleanup is reported as a failure.

## Identity and trust

Identity uses an explicit EDC identity SPI extension that verifies signed tokens against the per-lab allowlist. No mock identity service is loaded. Management APIs require a per-participant key.

| Role | Holds | Must never stand in for |
|---|---|---|
| Supplier | Assets, policies, contract definitions, data plane | Buyer acceptance |
| Buyer | Allowlisted identity, negotiation, HTTP pull | Supplier approval |
| Denied | Valid signature, absent from access policy | A successful consumer |
| Operator | Lab keys, Docker host, evidence file | Participant identity or certification body |

[preflight.py](preflight.py) proves the starting state before any exchange.

- All three runtimes report healthy.
- Management v3 rejects missing and foreign keys, and every asset store is empty.
- Buyer and denied each receive a genuine, empty catalogue from `supplier`.
- Unauthenticated DSP catalogue requests are rejected.
- The public data plane rejects requests without a bearer token.

## Adapter options

A narrow direct adapter is the DS0 candidate. Tractus-X Industry Core Hub remains untested. Compare both at DS1 on the same identifiers, denial tests and failure scenarios. Select by demonstrated compatibility, operational cost and observability.

## Pinned matrix

| Area | Pin | Result |
|---|---|---|
| EDC source | `e1b8a9c03c9c738f826e9c2ad487c10fcac67bdf`, release 0.18.2 | Maven binaries, local extensions |
| Runtime classpath | 233 jars verified by SHA-256 | Tested |
| Protocol | DSP 2025-1 | Tested locally |
| Management API | v3 | Tested locally |
| JRE and helper images | Digests in [runtime.py](runtime.py) | Tested |
| BaSyx, MongoDB, Tractus-X DTR and PostgreSQL | Digests in [storage.py](storage.py) | DS1a storage and discovery passed locally |
| Industry Core Hub | Not selected | Untested |

Record a new row for any changed build, identity policy or mapping. Mark each row untested, failed, inconclusive or passed.

## Reproduce

These steps require macOS or another Unix host with Docker on a local socket, JDK 21 or newer, Maven and Python. Preload both pinned images because the lab never pulls. Run the commands from the repository root.

```sh
python -m pip install -r backend/requirements.txt
mvn -f interop/dataspace/connector/pom.xml clean package
python -m pytest interop/dataspace
python interop/dataspace/qualify.py --output /absolute/physical/path/new.json
```

The output path must be absolute, contain no symlinks and not yet exist. The evidence file contains no key material. A failed check exits non-zero and removes the lab.

## DS1a local storage and discovery

`qualify_storage.py` checks P-402 storage and discovery against local PostgreSQL, Tractus-X DTR, BaSyx AAS Environment and MongoDB. Images are identified only by the exact digests in the evidence `images` field. Each run uses its own `--internal` network with no published ports.

Run `python interop/dataspace/qualify_storage.py` after preloading the four pinned service images and the Python helper. The script writes JSON evidence to standard output.

- After a simulated lost acknowledgement, two reconcile runs and a post-restart run all reported `newlyStored` false and read back exact product bytes.
- Out of 37 records and 2 files, there were 36 raw exact records and 37 restored exact records. The nameplate submodel contains both changed file paths.
- Both moved files matched as bare UUIDv4 names with the original extension, verified media and identical bytes. That recovery rule is opt-in.
- BUYER discovered one shell, DENIED was refused, conflicts were refused, and withdrawal returned true and then false.
- All 3 anonymous volumes were removed after teardown.
- 139 tests passed on Python 3.11 and on Python 3.14. 14 fresh BaSyx tests passed on the old default backend.

### Limits

- The initial strict read-back failed. It passed only after the discovery projection deliberately excluded missing administration and labels and descriptions. The complete package retains these fields.
- The BUYER `Edc-Bpn` header is a lab test header. A real participant must authenticate separately.
- This gate covers storage and discovery only. The DTR role owns its own PostgreSQL database without superuser rights. MongoDB has no authentication in this disposable private network.

## DS1b restricted offer

DS1b publishes one buyer-restricted offer inside the isolated network on EDC 0.18.2 and verifies who can see it. Run it from `interop/dataspace` with a fresh lab.

```sh
python qualify_offers.py
```

The script prints one JSON line and exits non-zero on any failed check. A passing run shows `ok` true, buyer visibility 1, denied visibility 0 and a single `HttpData-PULL` distribution. It also proves lost-ACK reconciliation with one POST per resource, idempotent withdrawal and an empty-policy negative control with no residual catalog entries. Capture stdout to reproduce `ds1b-offer-2.json`.

Limits apply to this stage. The lab is pull-only and serves one offer per revision across the fixed hosts supplier, buyer and denied. The supplier public endpoint remains custom. See DS1c for contract negotiation and agreement. This check transfers no product bytes.

## DS1c agreement and reconciliation

This check qualifies contract negotiation between buyer and supplier on a fresh lab. It runs in `interop/dataspace` for one local operator in an isolated lab. That operator must hold exclusive ownership of the journal.

Run the lost acknowledgement path first.

```
cd interop/dataspace
python qualify_agreements.py
```

Then run the direct path.

```
python qualify_agreements.py --direct
```

Each run prints one JSON line and ends with `"ok":true` on success. The default run drops the first acknowledgement and expects an unknown outcome error. Reconciliation then binds the listed negotiation without a second POST. The direct run keeps the acknowledgement and checks that replay matches the first result.

Both runs also check denial of a known offer for the denied participant. They refuse a changed offer and confirm one negotiation and one agreement per side. They withdraw the offer and confirm that a later request terminates without an agreement.

The policy `@id` is a UUIDv4 that changes with each serialization. The result omits it. Compare `policySha256` across runs.

This check covers lab qualification only. It carries no external certification and no production approval.

## DS1d verified HTTP pull

DS1d is local operator engineering evidence. It uses only the synthetic P-402 fixtures in `backend/tests/fixtures/p402`. Do not run it with real supplier, buyer, product or order data.

Run each fixture from the repository root. The output directory must not exist yet.

~~~sh
set -e
out=$(mktemp -d)
for f in one-json one-xml five-json five-xml; do
  python3 interop/dataspace/qualify_pull.py --fixture "$f" --output-dir "$out/$f" > "$out/ds1d-final-$f.json"
done
~~~

| Fixture | Product bytes |
|---|---|
| `one-json` | 7982 |
| `one-xml` | 9484 |
| `five-json` | 20476 |
| `five-xml` | 22585 |

Each passing run prints one JSON line with `"ok":true`. A run proves the following in the lab.

- Storage readback, DTR registration and DTR denial pass before exchange.
- Preflight passes. The denied participant ends `TERMINATED` with zero agreements.
- A simulated lost transfer ACK surfaces as `OfferError`. Reconciliation finds the accepted transfer with exactly one POST.
- Buyer and supplier each hold exactly one agreement and one transfer process of type `HttpData-PULL`.
- Missing auth returns 401. Token-only, denied key, wrong digest, other revision, other token, future issue, expired proof, unmarked staging, replay and tombstone with marker each return 403.
- A strict receive and a fresh proof return 200 with the exact product bytes.
- After withdrawal, fresh proofs and token-only requests return 403. A new negotiation ends `TERMINATED`.
- Termination survives a lost reply with one terminate POST. The EDR is absent afterwards.
- Registry withdrawal and agreement counts hold.

Final inspected aggregate is 4/4 matching original orders on macOS ARM64 and offline Linux amd64 with idta-smt 1.0.0.

## DS1e signed buyer receipt

Run from `interop/dataspace` with an offline kit directory.

    python qualify_receipt.py --fixture one-xml --kit /path/to/kit --output receipt-one-xml.json

Fixtures are `one-json`, `one-xml`, `five-json` and `five-xml`. The output path must not exist. It is written once with mode 0600.

The kit holds `SHA256SUMS`, `requirements.txt` and a `wheelhouse` with `idta-smt==1.0.0` for linux amd64 cp311. The probe checks the `SHA256SUMS` digest against the external pin `3173cfa8…77227ab` before `sha256sum --check` and a hash-required offline `pip install`.

The buyer probe runs in the digest-pinned Python image with `--network=none`, a read-only root, all capabilities dropped and no-new-privileges. It uses an owned labelled volume that is removed on exit.

### Exit codes

- Probe exit 0 means success and exit 3 means a refusal. The qualification controls require specific reasons (`received-digest` or `pins-mismatch`). Any other exit fails the run.
- The script prints `{"ok": true, "output": …}` on success. Any failed check stops the run with a named reason.

### Checks

- Candidate pins match the readback snapshot. The buyer key equals its pinned SHA-256 and differs from the supplier key.
- The received product, revision and policy match the order and agreement.
- A one-byte product change and a changed order digest are both refused.
- The Ed25519 envelope is canonical and domain-separated. It binds pins, parties, agreement, transfer and policy within a 600 s lifetime and 30 s skew.
- The ledger survives a lost ack, adoption after reopen and replay. A wrong binding, altered bytes and a forbidden signer are denied.
- Exactly one row per ledger is preserved after withdrawal.

## DS1f.1 durable local records

### Behaviour

- `Store` keeps revisions, operations, outbox and events in an owner-only SQLite database with WAL, synchronous FULL, foreign keys and append-only triggers on revisions and events.
- A separate `exchange.lock` file coordinates setup. Initialization takes an exclusive lock, checks file safety, runs quick_check, migrates schema version 1 and then writes an init marker.
- Each `tx()` holds a shared lock across the whole transaction and connection close.
- `Blobs` stores org-isolated, content-addressed, immutable material. Every read verifies SHA-256 and an existing digest is never overwritten.
- Canonical JSON rejects floats, duplicate keys and non-canonical text.

### Boundaries

- This test covers local transactions and file persistence.
- Domain outbox handling, worker process with real remote crash, PostgreSQL and full restore are separate gates.

Run from the root of the checkout with the backend dependencies installed.

    python3.11 -m pytest -q backend/tests/exchange
    python3.14 -m pytest -q backend/tests/exchange
    for i in $(seq 15); do python3.11 -m pytest -q backend/tests/exchange || break; done
    for i in $(seq 15); do python3.14 -m pytest -q backend/tests/exchange || break; done

## DS1f.2 durable operation history

`app.services.exchange` records each exchange step before and after it touches a connector, so that work can continue after a process is lost.

### States

| State | Meaning |
|---|---|
| requested | Scheduled. No remote request is recorded |
| prepared | A negotiation or transfer request may have been sent. Its outcome is unknown |
| bound | The remote identity is recorded |
| confirmed | The result is recorded and the next step is scheduled in the same transaction |
| conflict, rejected | A worker stopped the step for review, or the provider refused it |
| superseded | Withdrawal closed the step. This does not prove that an offer was never published |
| remote_lost | The connector lost its state and a newer epoch was opened |

- A lease holds owner, fence and end time. Every update compares owner and fence, and an expired lease cannot act.
- A lease cannot recall a request that was already sent. Workers need a total request deadline shorter than the lease.
- A prepared step is reconciled by listing remote objects. It is never sent again.
- Times more than 30 seconds ahead of the host clock are refused.

### Connector lifetimes

An epoch is one lifetime of the connectors' state. `open_epoch` records a new one with its reason and closes older open work in the organisation. It is refused while a lease is live. The caller must first observe the change on the connectors and verify that no earlier offer is still live. Inspection of delivered bytes and requested withdrawals stay open.

### Withdrawal

- Withdrawal can be requested once a discovery operation exists, because the registry entry may already be visible. It is permanent for that revision, and it can be delayed but not abandoned.
- Each revision has one withdrawal. It stays open when a new epoch is opened and can be requested after one, because the registry entry and the delivery marker survive a connector restart.
- Steps with no recorded remote request are closed. Prepared and bound steps must be reconciled before withdrawal can be confirmed.
- Withdrawal must delete and verify the offer by its deterministic identity, whatever state is recorded here.
- Withdrawal stops future access. It does not recall delivered copies.

### Schema and reads

- Version 1 upgrades to version 2 in one transaction and keeps its rows.
- Opening a store compares every stored schema statement, including trigger bodies and the unique index on remote identities.
- Each read replays the event log against the operation row and refuses any difference.

### Verification

Run from the root of the checkout with the backend dependencies installed.

    export PYTHONPATH="$PWD/backend"
    python3.11 -m pytest -q backend/tests/exchange
    python3.14 -m pytest -q backend/tests/exchange

The full backend suite also needs DejaVu fonts for the PDF table tests, and a temporary directory outside the checkout for the private dictionary tests.

## DS1f.3 durable connector worker

[worker.py](worker.py) runs the recorded operations against the lab's real services. A worker claims one due step, does it, and records what it observed. Any worker can take over after a crash.

### Taking over

| Lost at | What the next worker does |
|---|---|
| Before the request was recorded | Runs the step |
| After it was recorded, before a reply | Lists the remote objects and adopts the one it finds. It never sends the request again |
| After the remote identity was recorded | Reads that object and continues |
| After the result was recorded | Nothing. The next step was scheduled in the same transaction |

- Every remote change first checks that at least 60 seconds of the lease remain. So does storing received bytes or a receipt. A lease cannot recall a request that was already sent.
- A step that fails is put back with a fixed reason code. Remote text, tokens and keys are never stored.
- A negotiation or transfer whose request left no trace stays open. It is given up only when a withdrawal needs it, five minutes have passed and neither connector lists it.
- The access token is read again by the step that downloads the product. It is never stored.

### One request, several supplier items

The buyer's connector sends a request again when it gets no answer. If the supplier was silent for a while, it may then process several copies and start one negotiation or transfer for each. The lab showed this on EDC 0.18.2 after 60 to 90 seconds of silence. The outcome differs from run to run.

- The real item is the one whose identity the buyer's connector names. The worker uses it only when every other item for that request has ended.
- The worker asks the supplier's connector to end the others, and reads them back.
- A finished agreement or transfer cannot be ended. The worker counts it as over and does not use it.
- If the supplier's connector keeps refusing to end an item, the step waits and says `ended`. Restart both connectors and use `adopt`.

### Asking again

A connector can end a negotiation or transfer by itself. The worker then ends what the supplier still runs for that request, waits two minutes for late copies and checks again. Only then is the step `rejected`, and nothing repeats it. In this lab a signed connector request is refused after 65 seconds. The rest allows for 30 seconds between two workers' clocks and a reserve.

The two connectors can disagree, because an end that one of them reports may not reach the other. If the supplier ended the item, the step is `rejected` too, and the worker also ends the buyer's transfer. A finished agreement stays with the buyer. Asking again then creates a second agreement, which is one reason why only a person can do it.

`operations.retry` lets a person ask again, with a reason. The new request is a separate operation with the next attempt number, and the ended one stays in the history. A request with an unknown outcome cannot be retried.

### Connector restarts

The epoch is the digest of the container identities and start times of both connectors. `adopt` opens a new one after a restart. It is refused while either connector still holds work of ours, so a pair with only one restarted connector is not used.

### Withdrawal

Withdrawal retires the delivery marker, withdraws the offer, ends the transfers and removes the registration. One part that fails does not keep another part open. It ends every transfer and open negotiation of the revision, including any the store has no record of. It also ends the buyer's transfers and removes their addresses when the supplier no longer knows them, for example after only the supplier restarted. It is confirmed only when every part is verified, no earlier step is unreconciled and two minutes have passed since the last connector request was answered. Access is closed at once, and the wait only delays the confirmation. It cannot recall bytes the buyer already has.

### Verification

Run the tests with simulated services, then the qualification with real ones. The second needs the preloaded images and the kit from DS1e.

    python -m pytest interop/dataspace
    PYTHONPATH=$PWD/backend python interop/dataspace/qualify_durable.py --kit /path/to/kit --output /absolute/new.json

The qualification starts three labs at the same time.

- `crashes` kills the worker process at each point in the table and drops replies.
- `lifetimes` races three workers, lets a lease run out, ends a transfer on the supplier's side, restarts one connector and then both, repeats a complete exchange after another restart, and withdraws after only the supplier restarted.
- `silences` pauses the supplier for 75 seconds during a negotiation and during a transfer.

Use `Lab.ready()` after restarting a connector container, before the first request. In 3 of 300 starts that were polled from the beginning, the polled health address kept answering 404 on a working connector. None of 300 starts showed this when the connector's own ready message came first. A container health check that polls during the start can meet the same problem.

### Limits

- The worker reads each connector's list in one request and refuses 1,000 entries or more. A larger connector needs a filter by asset.
- The offer check accepts only one offer in the supplier's catalogue at a time.
- One worker acts for both lab participants. A real supplier and buyer each run their own.
- The connectors keep their state in memory, so a restart loses it.
- SQLite on one host. PostgreSQL and several hosts belong to DS4.

## Named gates

| Gate | Exit evidence | Stop condition |
|---|---|---|
| DS0 | This lab, matrix, operators, trust boundaries and two-site onboarding plan | Missing roles, test tenancy or approval for the next environment |
| DS1 | Real BaSyx and DTR read-back, offer, agreement, HTTP pull, receipt, denial and crash recovery | Simulated peer, missing denial or duplicate effect |
| DS2 | Studio workflow with Policy Builder and independent receipt | Silent fallback to sandbox or inferred success |
| DS3 | Independent partner test environment | Missing partner record or unexplained mapping loss |
| DS4 | Platform and security integration | Open critical findings or failed restore |
| DS5 and DS6 | Two-site field and release qualification | Missing evidence or unsupported version |

The sandbox remains available at every gate. External publication and withdrawal stay disabled for any provider that cannot prove the requested operation.

## What this lab does not show

- Interoperability with any partner connector.
- Production DCP or credential revocation.
- Site recovery from a lost storage volume.
- Readiness for real orders.

Participant onboarding and certification are separate processes owned by the responsible organisations.

## Site entry

The plan has two sites, Site A and Site B, but no named partner organisation yet. No ecosystem qualification, membership or certification is claimed. Each site needs a named owner, an approved test tenancy and recorded roles for supplier, buyer and operator. Each site runs the pinned lab locally first and then the DS1 exchange with real BaSyx and DTR services. Participant onboarding and certification remain with the responsible organisations. Progress stops at any missing partner record, missing approval or unexplained mapping loss. The sandbox stays available throughout, and external publication stays disabled.
