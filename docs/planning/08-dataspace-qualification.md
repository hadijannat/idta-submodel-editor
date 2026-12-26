# 8. Dataspace exchange through TRL 8

**Decision · 20 December 2026.** Keep dataspace integration, the Policy
Builder and the isolated sandbox. Develop an optional, supported Supplier
Studio workflow for exchanging reviewed product revisions. The design and
gates below are proposals. External publication and withdrawal stay disabled
for any provider that cannot prove the requested operation. This plan grants
no access, rollout or publication authority.

[ADR-006](03-architecture-decisions.md#adr-006-publishing-and-samm) records the
product boundary. [DS-R1 to DS-R5](02-core-requirements.md#optional-dataspace-exchange)
specify acceptance. The core editor and offline inspection remain usable
without any connector.

## Starting evidence and gaps

The December code review includes [queue and withdrawal changes](https://github.com/hadijannat/idta-submodel-editor/pull/449)
and [the optional Kubernetes component](https://github.com/hadijannat/idta-submodel-editor/pull/462).
The working estimate for **local integration is TRL 4–5**. End-to-end partner
exchange is unproven. Assign no level to a partner path from local tests alone.

| What exists | Boundary to preserve or close |
|---|---|
| Classic wizard, Policy Builder, real endpoint checks, registry operations and restricted catalogue and negotiation requests | The regression peer was simulated. Capture an independent partner's discovery, policy and agreement evidence. |
| Isolated Celery and Redis queue, retained withdrawals, operation IDs and outage handling | Queue acceptance cannot confirm a remote effect. Exercise reconciliation after an ambiguous response. |
| The router and worker refuse unverified external publication and withdrawal. Transfer progression is simulated only in the sandbox | Preserve these guards. Require positive provider evidence for each new action. Quarantine unknown providers and uncertain outcomes. |
| The publishing helper can overwrite identifiers and select the first submodel. The BaSyx registry client writes descriptors | Preserve every identifier and verify actual stored content, attachments and references. Test more than one submodel. |
| Local Compose uses EDC 0.7.3, placeholder identity, a local unauthenticated DTR, development Vault and in-memory BaSyx. Kubernetes configuration checks render manifests | Keep synthetic data on an isolated network. Create a distinct operational profile. Require a live, authorised installation test before any deployment claim. |

Source locations at `c2a816b` are `backend/app/routers/dataspace.py`,
`backend/app/services/dataspace/{tasks,publisher,registry/basyx_client}.py`
and `docker-compose.yaml`. See the [sandbox guide](../features/dataspace-publishing.md).
The [private verifier](../reference/offline-inspection.md) checks content
locally. Its current report is unsigned. A release signature authenticates
software and cannot stand in for a buyer receipt.

## Boundaries and responsibilities

| Owner | Responsibility | Must never stand in for |
|---|---|---|
| Supplier author and distinct approver | Freeze source, buyer request, selected recipients, exceptions, policy and intended use in a workspace | A participant identity or buyer acceptance |
| Studio and shared inspection library | Reuse deterministic checks, preserve the revision and original request, present state and evidence | A connector, identity issuer or repository |
| Customer or managed operator | Persistent AAS and submodel services, binary storage, Digital Twin Registry (DTR), connector control and data planes, participant credentials | Business approval by an author or approver |
| Independent buyer | Pull the dataset, compare content, inspect against its retained request and sign a receipt | A supplier's report about its own upload |
| Site operations and release board | Access reviews, incident response, backup, evidence retention, version and support decisions | An ecosystem certification body |

The application checks the human user's issuer, audience, session, role and
workspace. The connector separately verifies the participant, credential
issuer, validity, revocation status and agreement. Neither can bypass the
other. Keep management APIs private and secrets in an operator-managed
store. Never put tokens, raw orders or attachment content in telemetry.

Use narrow adapters for repository content, registry, policy, offers,
negotiation, transfer and receipt verification. Compare direct adapters with
[Tractus-X Industry Core Hub](https://eclipse-tractusx.github.io/industry-core-hub/docs/architecture/)
on the same identifiers, access tests and failure scenarios. Select by
demonstrated compatibility, operational cost, observability and ability to
replace a provider without changing buyer terms.

## Evidence for each transition

| State | Evidence required to enter it | If evidence is missing |
|---|---|---|
| Reviewed | Immutable revision, original request, guide pins, validation results, approved exceptions, recipient and policy version | Block. A change to any input requires a new approval |
| Stored | Read back shell, every submodel, cross-reference, concept and attachment from persistent services. Compare exact opaque bytes and agreed structure, values, units, identifiers and order | Keep the prior revision. Report mismatches by path |
| Discoverable | A separate consumer resolves the correct DTR descriptor and endpoint for the approved revision | No offer. A descriptor alone cannot establish storage |
| Offered | Read back asset, access policy, usage terms and contract definition. The intended participant sees the offer and the denied identity cannot use it | Suppress the offer and investigate leakage |
| Agreed | Both parties report the same parties, terms, dataset and agreement ID. Credentials are valid | Hold. An issued token alone proves no agreement |
| Transferred | Real HTTP pull through the data plane. Record transfer ID and compare received digest and size with the approved representation | A connector completion message or endpoint reference is insufficient |
| Recipient-verified | Independent inspector uses the buyer's original request and verifies the revision. Verify the signed receipt, trust chain, party, freshness and linkage | Remain transferred or disputed. Block replay, changed terms and wrong recipients |
| Withdrawn for new access | Confirm remote deactivation and probe discovery, negotiation and a new pull after withdrawal. Record what earlier agreements and active tokens still permit | Keep withdrawal pending or partial. Escalate unresolved rights. Never promise recall of downloaded bytes |

A receipt binds the request digest, source revision and product digest,
template versions and digests, attachment manifest, representation and
mapping digests, party IDs, policy version and digest, agreement and transfer
IDs, inspection version and results, exceptions, times, signer and signature.
Compute the request digest from the original held by the buyer. The buyer or
its independent verifier must control the signing key. Reject supplier-held
receipt keys. Verify against a separately provisioned trust policy. Resend
an unacknowledged receipt with the same ID and digests. Changed bytes require
a new inspection and receipt. Preserve earlier evidence when an offer is
withdrawn. Restrict its use and retention to the agreed scope.

For a mapped payload, retain source and derived hashes separately. A buyer
receiving only a derived aspect can attest to that aspect and its mapping
profile. Full product verification requires the full approved package.
Record source path, target property, units, conversion, provenance, cardinality,
unresolved terms and permitted loss. Reject missing mandatory values and
unapproved loss. Never infer ecosystem conformance from an IDTA guide number.

For every remote effect, commit a stable operation ID, desired revision and
outbox record atomically. After a lost acknowledgement, query the provider
by expected ID and compare the stored content. Adopt a matching effect once,
retry a proven absence with the same operation ID, or isolate a conflict for
an operator. A timeout alone never authorises another asset. Preserve previous
revisions, decisions and remote IDs across restart and rollback.

## DS0 compatibility record

The reference below follows the **CX-Neptune** edition displayed by the
Catena-X library at review. Check the partner's applicable release at DS0
and again before each supported upgrade. These are candidate references.
No implementation combination has passed yet.

| Area | Candidate basis | Evidence to pin before support |
|---|---|---|
| Content and discovery | [CX-0002 v2.4.0](https://catenax-ev.github.io/docs/standards/CX-0002-DigitalTwinsInCatenaX) and the agreed AAS Part 2 API profile | Exact repository, API, metamodel, DTR and extension versions, image digests, paths, authentication, read-back and independent resolution |
| Connectivity and identity | [CX-0018 v4.3.0](https://catenax-ev.github.io/docs/standards/CX-0018-DataspaceConnectivity) references DSP 2025-01 and DCP 1.0 | Both connector builds and configuration digests, protocol negotiation, credential and trust profiles, revocation, positive and denied pulls |
| Access and use | [CX-0152 v1.2.0](https://catenax-ev.github.io/docs/standards/CX-0152-PolicyConstrainsForDataExchange) | Versioned Policy Builder output, access and usage rules, accepted constraint set, provider decisions and contractual obligations requiring human oversight |
| First mapped profile | [CX-0126 v3.0.1](https://catenax-ev.github.io/docs/standards/CX-0126-IndustryCorePartType) with `PartTypeInformation` v2.0.0 | Exact schema and mapping hashes, independently validated examples and negative controls. Check the whole selected profile, including other applicable aspects |
| Product and buyer | Named signed Studio and verifier versions, original buyer request and pinned templates | Release, deployment and dataset digests, independent operator, date, evidence reference, explicit result and expiry per combination |

Record the matrix result as untested, failed, inconclusive or passed for each
combination. A changed build, credential policy or mapping needs a new row.

Plan [participant onboarding](https://catena-x.net/ecosystem/onboarding/) and
[applicable certification](https://catena-x.net/ecosystem/certification/)
separately. Record the responsible organisation and assessment scope. A TRL
review cannot award certification or authorise participation.

## Work packages and stop rules

The technology readiness levels follow the [Horizon Europe general annexes](https://ec.europa.eu/info/funding-tenders/opportunities/docs/2021-2027/horizon/wp-call/2026-2027/wp-15-general-annexes_horizon-2026-2027_en.pdf#page=16).
The following test counts, sites and thresholds are proposed internal gates.
Require a documented decision, evidence links and an accountable owner at
each stage. Keep the last proven scope available if a new stage fails.

Before DS1, bring forward a narrow implementation of the shared durable
store, outbox and file service as well as EXP-7. Use isolated lab identities
and synthetic orders. Before DS3 and again before DS5, obtain written
authorisation from the site and buyer for the specific data, participants,
environments, denied-identity tests, withdrawal probes and incident drills.
DS3 uses an isolated partner test tenancy under its own access controls.
DS4 can run alongside DS2 and DS3 after DS1. Real orders wait for both
DS3 and DS4.

| Stage and lead | Work and exit evidence | Stop condition | Extra engineering days |
|---|---|---|---:|
| DS0 · architect and operators | Choose operators, data rights, trust boundaries, support scope, connectors, candidate matrix and two-site onboarding plan. Compare adapter options in an isolated environment | Missing roles, test tenancy, compatibility commitments or approval for the next environment | 8–15 |
| DS1 · integration lead · TRL 5 target | After DS0, validate in a representative lab with two separate real connectors and a third denied participant. Use reviewed P-402, EXP-7 read-back, discovery, offer, agreement, HTTP pull and receipt. Kill a worker, lose an acknowledgement, restart, change revision and withdraw | Simulated peer, missing denial, duplicate effect, erased history or unverifiable content | 30–55 |
| DS2 · Studio lead | After DS1, implement FE-DS-1 to FE-DS-5. Connect approval, Policy Builder, state history, reconciliation and the independent receipt. Test reload, expiry and changed terms | Stale approval, role bypass, silent fallback to sandbox or an inferred success | 25–45 |
| DS3 · interoperability lead · TRL 6 target | After DS2, repeat with an independently operated partner test environment. Exercise the eight-guide Loopline battery with all four attachments and a separate CX-0126 example. Validate permitted transformations and report losses | Missing partner record, unsupported constraint, changed units or unexplained mapping loss | 35–65 |
| DS4 · platform and security | After DS1 integrate the exchange with shared services. Exercise separate approvers, private administration, credential rotation, PostgreSQL outbox recovery, blob restore, queue isolation, protected audit and tracing. Close the independent pre-pilot review | Open critical findings, failed restore, missing reconciliation or unresolved participant access | 30–55 |
| DS5 · site and buyer leads · TRL 7 target | After DS3 and DS4, demonstrate the authorised prototype on real orders at two manufacturers with independent operators. Freeze a signed candidate before starting the observation protocol | Incident, unapproved change, missing consent, volume or site evidence | 25–50 |
| DS6 · release board · TRL 8 target | After DS5, qualify one signed release and profile. Link independent security retest, site results, N−1 upgrade and rollback, clean disaster recovery, supported versions and incident ownership | Missing evidence or unsupported version. Hold the claim and document the narrower capability | 20–40 |

## Capacity and dependencies

The **173–325 engineering days** above cover incremental exchange work. They
assume the core team already funds the product kernel, authenticated
workspaces, common persistence and job services, attestation, repository
client and release process. The exchange team adds the connector integrations,
mappings, recovery exercises, partner work and profile-specific assessments.
Budget shared work once. Re-estimate after DS0 and the DS1 failure tests.

A provisional **9–15 month** programme assumes **3–5 engineers** covering
Studio, AAS and connector integration, platform operations and test automation,
with named security, site and buyer contacts. Reuse managed or customer
infrastructure. Begin partner discussions at DS0. Plan for 4–12 weeks for
agreements, 2–6 for credentials and provisioning, 3–8 for security review
scheduling and 2–8 for site change windows. These are unconfirmed allowances
that may overlap. Add delays on the critical path and any separate assessment
booking. Costs exclude external operator fees, licences, assessor time,
customer staffing and ongoing support. A solo maintainer should preserve the
sandbox and pursue DS0–DS1 before committing to a field date.

## Site qualification and retest

Before entry, name the build, profile, volume, deadline for a verified receipt,
operating schedule, telemetry sources, maintenance exclusions, rights to test
and signatories. Record deployment and configuration digests. The clock
starts only when the approved candidate, independent receiver and monitors
are all active. Use the later site's completion date. Keep results separate.

| Measure per site | Proposed acceptance rule |
|---|---|
| Window and volume | At least 90 consecutive elapsed days and 200 distinct authorised real orders per site for this profile. Agree a higher minimum if needed. Extend the window for low volume. Probes and retries add no orders |
| Service availability | At least 99.5% of scheduled minutes available. Exclude only pre-agreed maintenance. Count outages and missing probes as unavailable, once per minute. Zero scheduled minutes gives no result |
| Authorised exchange success | At least 99.5% of all eligible orders have an independently verified receipt by the agreed deadline. Include timeouts, missing receipts and late receipts as failures. Count once from the original start, even after retry. Reconcile against the independent order register |
| Safety and completeness | Zero unauthorised retrievals, false approvals, unapproved losses or duplicate assets. Exercise denied identities and post-withdrawal access. Each order and action needs a complete audit trail. Each completed transfer needs a linked signed receipt or signed rejection. Record failed attempts and unresolved cases explicitly |
| Resilience | Demonstrate a clean restore with measured data loss of at most 15 minutes (RPO) and restored service within 4 hours (RTO) in every scheduled drill. Missing drills block review. Test N−1 upgrade and rollback with database state, pending operations, credentials, blobs, rights and receipts |
| Support | Name on-call ownership, supported versions, review and end-of-support dates, incident response and escalation. Obtain site, buyer, security and release-board sign-off against the exact release and matrix |

At exactly 200 orders, 199 on time meets the rate threshold. A single
unauthorised retrieval or an unaudited transfer still blocks the decision.
No site can compensate for another. Missing evidence is a hold. On a safety
incident suspend the affected route, preserve evidence and investigate.
Requalify changed components and restart the affected observation window
after a material change. Record the scope and expiry of the resulting decision.

Use the [offline site review](13-site-review.md) to check the signed exports,
one site at a time and then jointly. Evidence from exercises stays separate
from field results. The same procedure covers additional routine operation
after a joint qualification decision.

## Joint qualification

Dictionary and DS evidence are reviewed together at each Q stage. A gate passes only when both refer to the same build. Q4 pairs with the sandbox, Q5 with DS1, Q6 with DS3, Q7 with DS5 and Q8 with DS6. A missing licence holds the gate and no access is assumed. See the [joint plan](10-dictionary-qualification.md) for criteria and failure rules.
