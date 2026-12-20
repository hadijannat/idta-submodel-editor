# DS0 dataspace lab

**Decision.** Keep the Policy Builder, the isolated sandbox and the two-site onboarding plan. Use this lab as DS0 operator engineering evidence only. It makes no partner, TRL, onboarding or ecosystem certification claim. It grants no access, rollout or publication authority.

See the [sandbox guide](../../docs/features/dataspace-publishing.md) and the [offline verifier](../../docs/reference/offline-inspection.md) for product boundaries.

## Scope

DS0 checks connectivity with empty catalogues. P-402 is the first planned DS1 exchange. It starts two actual Eclipse EDC 0.18.2 participants, `supplier` and `buyer`, each with a control plane and a data plane. A third participant, `denied`, authenticates with its own identity and must be refused by policy.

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
| Runtime classpath | 238 jars verified by SHA-256 | Tested |
| Protocol | DSP 2025-1 | Tested locally |
| Management API | v3 | Tested locally |
| JRE and helper images | Digests in [runtime.py](runtime.py) | Tested |
| BaSyx repository and DTR | Real services | Pending DS1 |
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
- Persistent storage or registry behaviour.
- Readiness for real orders.

Participant onboarding and certification are separate processes owned by the responsible organisations.

## Site entry

The plan has two sites, Site A and Site B, but no named partner organisation yet. No ecosystem qualification, membership or certification is claimed. Each site needs a named owner, an approved test tenancy and recorded roles for supplier, buyer and operator. Each site runs the pinned lab locally first and then the DS1 exchange with real BaSyx and DTR services. Participant onboarding and certification remain with the responsible organisations. Progress stops at any missing partner record, missing approval or unexplained mapping loss. The sandbox stays available throughout, and external publication stays disabled.
