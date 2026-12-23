# ECLASS and IEC CDD qualification

## Decision

We implement ECLASS and IEC CDD support in both Studio and the Classic Editor. Both editors use the shared semantic service in `backend/app/services/semantic/` and the routes in `backend/app/routers/semantic.py`. Dictionary work is tracked and estimated separately from the dataspace stages DS0–DS6. The two workstreams are qualified together at each Q stage.

## Boundaries and architecture

- **Local first.** Versioned, validated releases are imported offline into an immutable per-organisation store. Operators can activate, pin and roll back releases. Local lookups work offline.
- **Optional authorised online resolution.** Online resolution is a separate adapter. It is disabled by default and needs organisation credentials, a cache policy and a spending cap.
- **ECLASS.** The adapter targets captured ECLASS JSON v1 GET responses. Online use through the [ECLASS Webservice](https://eclass.eu/en/eclass-standard/eclass-webservice) needs a licensed client certificate. This qualification used no live certificate.
- **IEC CDD.** No direct IEC API has been confirmed. Use authorised exports or a documented, site-operated gateway to an authorised release. Rights follow [IEC copyright](https://webstore.iec.ch/copyright) and the [TC3 CDD](https://tc3.iec.ch/tc-activity/common-data-dictionary-cdd/) terms.

## Project facts and licensed releases

| Class | Source | Storage | Export |
|---|---|---|---|
| Project facts | ConceptDescriptions in the organisation's own AAS or AASX | Project index | Preserve original IDs, types, languages and reference kinds within approved sharing rights |
| Licensed releases | Operator imports under the [ECLASS licensing](https://eclass.eu/en/eclass-standard/licenses) or IEC terms | Private store outside the repository | Never embedded. Responses carry `internalUseOnly: true` and `embeddable: false` |
| Synthetic fixtures | Fictional IDs marked as demo data | Repository | Tests only |

## Privacy and rights

- Each organisation holds its own rights to store, cache and redistribute data. Holding a token or a release implies no other permission.
- The verified organisation claim selects the store scope after permission checks. Queries, headers and request bodies cannot widen it.
- Caches follow the licence of the source release. They expire with that release and are deleted on revocation.
- Equivalence is never inferred from labels. Cross-dictionary links need a reviewed mapping.
- Licensed content and credentials never enter the repository, logs, fixtures or error messages.

## Current state (evidence)

These rows are recorded results from [qualification evidence](09-qualification-evidence.md).

| Stage | State |
|---|---|
| SEM1–SEM4b | FTS5 import, local sources, project concepts, release store and private lookup are verified locally with synthetic and project data |
| SEM5a | The ECLASS JSON v1 envelope adapter is verified with synthetic fixtures only |
| SEM5b1 | IEC identifier handling is implemented and tested offline only |
| SEM5b2 | The TSTM import subset passed with synthetic BIFF8 fixtures only |
| SEM7 | Product checks and reviewed mappings are verified locally with synthetic releases |
| SEM8 | Both editors are verified locally with synthetic releases in a real browser. Import and online settings have no screen |
| SEM9 | Meaning is verified in the lab from the dictionary to the buyer's receipt for five product classes with synthetic releases. Three of the classes are guides filled with placeholders |

No authoritative release, live access or external IdP has been tested.

## Engineering backlog (targets)

| Phase | Owner | Depends on | Scope | Fail rule | Days |
|---|---|---|---|---|---:|
| SEM5b2 | Semantic lead | SEM5b1 | Test the IEC CDD adapter against a licensed release with digest binding, loss counters and contract tests | Unparsed field without a loss count | 5–10 |
| SEM6 | Semantic and platform | SEM5b2, local quota store and DS4 for shared operations | Authorised online resolution. Per-organisation credentials, rate and cost caps, cache TTL bound to the licence, health checks and an audited kill switch | Any call over budget, cross-organisation cache hit or uncredentialed call | 15–30 |
| SEM7 | Semantic lead and reviewer | SEM5b2 | Validation of deprecated IDs, types, units and conflicting values. Reviewed cross-dictionary mappings with two approvers and history | Unreviewed mapping used or a silent type or unit change | 20–35 |
| SEM8 | Studio and Classic leads | SEM7, DS2 | Definitions, units, allowed values and class-based suggestions in both editors. The chosen IDTA template is preserved | Template altered, a private value embedded or a demo fallback in production | 20–40 |
| SEM9 | Interop lead | SEM8, DS3 | Integrated receiver evidence. Meaning and values are checked after export, repository import and dataspace transfer | Changed ID, type, language or reference kind | 15–30 |

**Total incremental effort is 75–145 engineer-days** including a 5–10 day licensed-export check. It excludes core platform work and the 173–325 days in [DS0–DS6](08-dataspace-qualification.md). Budget shared platform services once within the core, and profile-specific operations under DS4. The combined incremental range is 248–470 days. Re-estimate after SEM6.

### External dates and risks

- ECLASS licence and certificate. Allow 4–12 weeks. Without them SEM6 stays synthetic.
- An authorised IEC CDD export. No API is confirmed. Allow 4–12 weeks, with format drift possible.
- Partner releases and IdP onboarding share the DS allowances and can overlap with them.
- Costs exclude licence fees, assessor time and partner staffing.

## Pump and battery witnesses

- **P-402 witness.** `backend/tests/fixtures/p402/five-json.aasx` contains 130 ConceptDescriptions and 54 ECLASS IDs. Pin it by SHA-256 together with the dictionary release digest. `0173-1#02-AAO677#004` must stay a Property and `0112//2///61360_7#CBA031#001` must stay a MultiLanguageProperty through every hop.
- **Product classes.** Use five proposed product categories covering pumps, battery systems, electric drives, valves and controllers. Include the P-402 pump and eight-guide Loopline battery as regression controls alongside authorised industrial models. It uses at least 20 real or authorised models per class from Q5 onward.
- **Versioning.** Each qualification run records the release IDs, both digests, the adapter version and the build digest.

## Coverage and failure rules

| Measure | Threshold |
|---|---|
| Exact resolution | At least 98% of dictionary IDs in each class resolve against the pinned release. Each miss is listed with its cause |
| ID preservation | 100% of IDs, types, units, languages and reference kinds survive the round trip |
| Inferred equivalence | Zero |
| Licensed content in exports | Zero |
| Deprecated or conflicting values | 100% flagged before approval |
| Rollback | Restores the previous release within 15 minutes with identical lookup digests |

A missing class, digest or log counts as a failure. One class cannot offset another.

## Joint qualification gates

| Gate | Dictionary criteria | DS pairing |
|---|---|---|
| Q4 · TRL 4 | Laboratory import, search, resolve and AAS round trip on synthetic data and the P-402 witness | Sandbox |
| Q5 · TRL 5 | Authorised ECLASS and IEC releases with at least 100 authorised industrial models. Online access is tested only if licensed | DS1 |
| Q6 · TRL 6 | Both editors and an independent AAS repository across all five classes | DS3 |
| Q7 · TRL 7 | The receiver verifies meaning and values on real orders at two sites | DS5 |
| Q8 · TRL 8 | Signed release with N−1 upgrade, rollback, recovery, access-rights review and documented acceptance | DS6 |

The joint gate requires dictionary and exchange evidence for the same build. Keep the two individual assessments separate. A missing licence holds the affected joint gate. No access is assumed.

## Operating observations (target)

Each DS5 site window also records resolution misses, stale-release hits, budget-cap events, rejected mappings and receiver meaning mismatches. Any receiver mismatch, cross-organisation read or embedded licensed value suspends the route. Results are kept per site.
