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

## Terms of access

The connectors know exactly two forms of the policy. Every other form is refused when it is created or shown to nobody.

| Name | Rule |
|---|---|
| `recipient-equality/1` | The buyer is the named recipient |
| `recipient-until/1` | The same, and the time is not after `until`, one UTC time to the second |

`LabExtension` checks the end for the catalogue, the contract and the transfer. Access from an earlier transfer would outlive it, so the end is also part of the address of the file, and `PullExtension` refuses downloads afterwards. The receipt names the form, and a transfer that began after the end gets no receipt.

```
python qualify_terms.py --output /absolute/new.json
```

The script offers the P-402 product until a time shortly ahead. Before the end the buyer negotiates and downloads, and the third participant is refused. After the end it repeats every step with the same contract and the same access. It also tries policies that resemble the two forms.

- The clock of the supplier's connector counts. The worker compares with its own clock. After the end it starts no offer, negotiation, transfer or download. Listing, inspection and withdrawal still run. A clock that differs can cause a refusal, never longer access.
- An end is fixed for a revision once an approval was handed over to the worker.
- The registry entry stays until the revision is withdrawn.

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

- Probe exit 0 means success and exit 3 means a refusal. The qualification controls require specific reasons (`received-digest`, `pins-mismatch` or `order-not-held`). Any other exit fails the run.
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
| superseded | A withdrawal or a newer approval closed the step. This does not prove that an offer was never published |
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

## DS1f.3 durable connector workers

Supplier and buyer each have a worker with its own connector, store, keys and settings. [worker.py](worker.py) holds what both share, [supplier.py](supplier.py) and [buyer.py](buyer.py) the steps of each side. [exchange_worker.py](exchange_worker.py) is the command that runs one of them. The [guide](../../docs/reference/exchange-worker.md) explains its settings.

A worker claims one due step, does it, and records what it observed. Any worker of the same side can take over after a crash.

### Who does what

A worker calls the management address of its own connector only. It learns what the partner did from that connector, the registry, the catalogue and the receipt.

| Step | Supplier | Buyer |
|---|---|---|
| `store`, `discover`, `offer` | Stores, registers and offers the approved revision | Records the revision that the registry and the catalogue show, once a person has ordered it |
| `negotiate`, `transfer` | Records the request that its connector received | Sends the request and records the answer |
| `receive` | Records which transfer the receipt names | Downloads the file and compares its digest |
| `inspect` | Compares the receipt with its own records and accepts it | Has the file inspected, sends the signed receipt and waits until it is accepted |
| `withdraw` | Closes every way to the file | Ends its own transfers and removes their addresses |

### Taking over

| Lost at | What the next worker does |
|---|---|
| Before the request was recorded | Runs the step |
| After it was recorded, before a reply | Lists the objects on its own connector and adopts the one it finds. It never sends the request again |
| After the remote identity was recorded | Reads that object and continues |
| After the result was recorded | Nothing. The next step was scheduled in the same transaction |

- Every remote change first checks that at least 60 seconds of the lease remain. So does storing received bytes or a receipt. A lease cannot recall a request that was already sent.
- A step that fails is put back with a fixed reason code. If the answer to a change in the repository or the registry was lost, it keeps its lease instead, and no reason is recorded. A change on the connector is repeated or looked up, so its lease is given back. Remote text, tokens and keys are never stored.
- A negotiation or transfer whose request left no trace stays open. It is given up only when a withdrawal needs it, five minutes have passed and the buyer's connector does not list it.
- The access token is read again by the step that downloads the product. It is never stored.

### One request, several supplier items

The buyer's connector sends a request again when it gets no answer. If the supplier was silent for a while, it may then process several copies and start one negotiation or transfer for each. The lab showed this on EDC 0.18.2 after 60 to 90 seconds of silence. The outcome differs from run to run.

- **Negotiation.** The supplier's worker uses the finished agreement and ends the other copies. A finished agreement cannot be ended.
- **Transfer.** The supplier cannot know which copy the buyer uses. Its worker waits for the receipt, which names it, and only then ends the others. EDC passes that end on to the buyer's connector, which ends the buyer's transfer too. Ended earlier, it could cut off the download. A running transfer that began before a recorded one never takes its place. The connector shows only when a transfer last changed. Once one has ended, the worker no longer compares its age. A late copy of an older request looks newer than it is. Our buyer therefore waits before it asks again. The supplier does not rely on that: a receipt decides which transfer counted.

### Asking again

A connector can end a negotiation or transfer by itself. The buyer's worker then waits two minutes for late copies and checks again. Only then is the step `rejected`, and nothing repeats it. In this lab a signed connector request is refused after 65 seconds. The rest allows for 30 seconds between two clocks and a reserve.

`operations.retry` lets a person ask again, with a reason. The new request is a separate operation with the next attempt number, and the former one stays in the history. A request with an unknown outcome cannot be repeated. A transfer can also be repeated under a contract that still stands, for example when the download was refused for five minutes because the supplier has new keys. The supplier's worker sees the new request on its connector and follows it.

One cause is no refusal at all. EDC 0.18.2 answers 409 `already leased` if the buyer's message arrives while the supplier's connector still works on the same item. The buyer's connector takes that as final and ends the negotiation. It was seen in lab runs under heavy load. The error text on the buyer's connector shows it. The worker does not decide this by itself, because a text is no contract.

### Receipts

[receipts.py](receipts.py) is the only direct way between the two workers. The supplier opens one HTTPS address. It keeps a receipt if the pinned key of the buyer signed it just now, and its worker compares it with its own records before it accepts it. A refusal never says why. If the buyer's connector lost its records and the buyer fetches the product again, the supplier accepts the second receipt too, after it has compared it with the transfer and the agreement on its connector. The first record stays as it is. The same holds for a receipt that arrives after the records have moved on to a newer transfer. A receipt that nothing proves is kept, never accepted, and reported as `receipt-unmatched`. [inspector.py](inspector.py) runs the buyer's inspection as a service of its own, since the worker may start no container.

### Connector restarts

The worker leaves a mark on its own connector: an asset without an offer ([lifetime.py](lifetime.py)). The mark ends when the connector loses its state, and only then does the worker stop until a person runs `adopt`. That is refused while the connector still lists work of ours. The partner's worker does not notice any of this.

`Lab(root, databases=True)` gives each connector a PostgreSQL database. The mark, offers, contracts and transfers then survive a restart. [VaultExtension.java](connector/src/main/java/lab/exchange/VaultExtension.java) keeps the buyer's access tokens in a private file, because EDC otherwise holds them in memory and the transfer would be useless after a restart. After every start, the supplier's download refuses proofs that were issued before it, since the list of used ones was in memory.

The mark cannot show that an older copy of the database was put back. The worker therefore compares what the connector lists with its records: the supplier its offers and open contracts, the buyer its open contracts. It does nothing if one is missing, if an offer is there that should not be, or if they cannot be compared.

### Withdrawal

The supplier's withdrawal retires the delivery marker, withdraws the offer, ends the transfers and open negotiations of the revision and removes the registration. One part that fails does not keep another part open. It does not need the buyer's worker or connector. It is confirmed only when every part is verified, no earlier step is unreconciled and two minutes have passed since everything was closed. Access is closed at once, and the wait only delays the confirmation. It cannot recall bytes the buyer already has. The buyer cleans up its own connector when it gives a revision up.

### Verification

Run the tests with simulated services, then the qualification with real ones. The second needs the preloaded images, the kit from DS1e and macOS, whose `sandbox-exec` restricts each worker process.

    python -m pytest interop/dataspace
    PYTHONPATH=$PWD/backend python interop/dataspace/qualify_durable.py --kit /path/to/kit --output /absolute/new.json

[bench.py](bench.py) sets up the two companies. Each worker process can open neither the other company's folder nor Docker, and can use only its own port. Behind that port, a list says which services this company may reach, and every change is counted there. The first plan tries the forbidden ways and records each refusal. `--only` runs one plan.

- `crashes` kills the worker process at each point in the table on both sides and drops replies. The supplier withdraws while no process of the buyer runs.
- `lifetimes` uses connectors without a database. It races three workers on each side, lets a lease run out, ends a transfer on the supplier's side, and takes the records from the supplier's connector, from the buyer's and from both.
- `silences` pauses the supplier for 75 seconds during a negotiation and during a transfer.
- `restarts` uses connectors with a database and the installed command in real time. It kills connectors and workers during the negotiation, the transfer and before the download, finishes under the same contract, puts an older copy of the supplier's database back and shows the way out.
- `rotation` changes the database password of the registry and every key of both connectors while a contract is open. It then tries the old management keys, the buyer's old signing key and the supplier's old transfer key, and each is refused. The exchange is finished under the same contract with a new transfer.

Use `Lab.ready()` after restarting a connector container, before the first request. In 3 of 300 starts that were polled from the beginning, the polled health address kept answering 404 on a working connector. None of 300 starts showed this when the connector's own ready message came first. A container health check that polls during the start can meet the same problem.

### Limits

- The participants are named `supplier` and `buyer`, and their protocol addresses are the lab's. Both are part of the signed receipt and of the Java extensions. Only the addresses that a worker calls are settings.
- The worker reads its connector's list in one request and refuses 1,000 entries or more. A larger connector needs a filter by asset. A buyer with a valid contract can cause this too.
- The vault extension is for this lab. An installation needs a vault product.
- The address for receipts has no client certificates. It relies on the signature.
- Both companies ran on one host. The restrictions come from the operating system and not from separate machines.

## DS1g revisions of one product

A new revision has the same shell and submodel identifiers as the one before, but other bytes, another digest and another revision identity. The repository and the registry have one place per identifier, so only one revision can be there at a time. Offers, files, agreements and receipts belong to each revision and stay apart.

### Approval

An approval names who decided, when, the `shell` identifier of the product, the `revision` and the revision it `replaces`. It uses `null` for a new product.

- It is refused as out of date if another decision came in between. Two changes to the same revision can therefore not both win.
- `null` is refused if the shell is already known, and so is a replacement with another shell. It is also refused while a product from before this version has no approval that names its shell. Approve that product again first, with the right shell: while a wrong one waits for the worker, a new product could take the right one. If it was withdrawn, approve a new revision that replaces it.
- The worker compares the approved shell with the package before it changes anything. If they differ, the step ends as `conflict` and the approval can be repeated with the right shell. An approval that ended before anything was written, also through a newer approval or a restart, does not reserve the shell it named. A package approved as new by mistake cannot be linked to an existing product afterwards.
- The newest decision counts even if it failed. After a `conflict`, the next approval names the revision that failed.
- It counts once. After a connector restart, only the latest approval can be carried out again, unless another product has taken its shell since.
- To bring back an earlier revision, approve it as the replacement of the present one. It takes its places again, and its offer is not made twice.
- A withdrawn revision cannot be approved again. A withdrawal also stops a storage step that has not begun to write, and waits for one that has.
- An approval waits while a worker still writes for the revision being replaced. Steps that have not started are closed as `superseded`.

### What replacing does

| Place | How it changes | After a crash |
|---|---|---|
| Repository | BaSyx refuses to overwrite, so the shell and submodels are deleted and the new package is uploaded | The next worker finishes the change or gives the former package back. Until then a reader may find nothing |
| Registry | One request replaces the entry, and the old revision must no longer be found | Repeating it changes nothing |
| Offer | The new revision gets its own | As in DS1f.3 |

- Only a revision that this store knows for the same shell is replaced. Anything else under those identifiers is refused.
- Two products may contain the same submodel identifier. An identifier belongs to the product that is stored with it or has begun to write it, also after a crash and while the place is empty for a moment. The other product waits with the message that another product has these identifiers. If the identifier was taken in the last moment before the step began to write, the step ends as `conflict` and needs a new approval. If an earlier write for the same product was never finished, the step waits instead, because that write has to stay on record. The other product can then not store its next revision until a person approves a revision of the waiting one again.
- One package is written at a time in each organisation. Otherwise another worker could take an identifier between the check and the deletion.
- Concepts are shared between products and never deleted. BaSyx keeps its own version of a concept and still reports success, so a package with a differing concept is refused before anything changes.
- If the repository refuses the new package or cannot return it exactly, the former one is uploaded again and the step ends as `conflict`. Any answer except 408, 429, 502, 503 and 504 counts as a refusal. This also holds if the worker dies in between, because the store records that a change has begun and which package was there. If nothing was there before, the unusable package is removed.
- An answer such as 503, or none at all, proves no difference. The step waits and tries again. After an internal error of the server, the package is read a second time. A difference that was read without any error counts at once, because a second full read could outlast the lease. In simulations the former package came back as long as one full read took at most 120 seconds. How long a full repository needs has not been measured.
- If the answer to a change is lost, the step keeps its lease until it runs out. No other worker can then act on the same place while the first request may still be carried out.

### Agreements that already exist

Replacing a revision does not end its offer, agreements or transfers. A buyer still gets the bytes that were agreed, and the receipt names that revision. Withdraw the old revision to end them. That does not touch the entry of the present one. Neither can recall bytes the buyer already has.

Measured with new transfers under an agreement that was already finished:

| Asked after | Transfer | Bytes |
|---|---|---|
| The revision was replaced | Starts | 200, the agreed bytes |
| The revision was withdrawn | Starts, because the connector cannot end a finished agreement | 403, none |

So access ends at the supplier's file, not at the connector. A connector that says `STARTED` does not prove access.

### Verification

`qualify_durable.py --only revisions` replaces a revision while its contract is being fulfilled and kills the worker during the deletion, after the upload and after the registry change. It then brings the first revision back, withdraws the second, restarts all four storage services and both connectors, and exchanges the first revision again.

### Limits

- The repository has a short gap between deletion and upload. Readers that need no gap must use the package itself.
- Records that belong to no known revision are refused. After an unfinished change, records under the identifiers of the packages it wrote are taken for its leftovers. The worker cannot tell them from records that a system outside this store put there in the meantime. Use one repository per organisation.
- A product keeps its identifiers as long as its package may be in the repository, also after it was withdrawn, and after a write that was begun and given up. To free one, approve a revision of that product without it. A product whose revisions are all withdrawn needs a new revision for this.
- If the successor of a withdrawn revision cannot be held, the withdrawn package is put back into the repository. Its registration and offer stay withdrawn.
- If a revision is withdrawn while it is being brought back, the place may stay empty or half filled. Approve the revision that should stand there once more.
- The service may carry out a request after the lease has run out. The worker then finds the difference at its next check, but not before.
- The worker trusts the approval it finds in the store. Studio signs people in and requires a second person (see DS2). Anyone who can write to the private folder can bypass that.

## DS2 Studio workflow

Studio records proposals and decisions in the same private folder the worker uses. It never contacts a connector. A decision becomes an approved `store` operation, and the worker carries it out.

- The proposal binds the product, the order, the shell, the revision it replaces, the parties and the [terms](#terms-of-access). The worker refuses an approval for other parties or other terms, before it stores and before it offers. After the end of access it offers and delivers nothing more. A replacement in the repository that has begun is still finished, because the former package may be gone already.
- An approval that was recorded but not handed over, for example after a crash, can be carried out again without a new decision.
- The first start of the supplier's worker registers its connector. Until then approvals wait.

### Verification

`studio_stand.py` serves the built Studio, the application and a small sign-in service with three made-up people. Its simulated worker reports each step as done, so it tests the workflow and not the exchange:

    cd frontend && npm ci && npm run build
    PYTHON=/path/to/python npx playwright test -c playwright.exchange.config.ts

`qualify_studio.py` runs the same browser scenario against the real connectors, repository and registry of this lab, with both workers and a script in place of the buyer's person:

    PYTHONPATH=$PWD/backend python interop/dataspace/qualify_studio.py --kit /path/to/kit --output /absolute/new.json

The sign-in service is for these tests only. It has no passwords.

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
