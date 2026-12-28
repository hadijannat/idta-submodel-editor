# Managed Studio support and incident response

**Pilot proposal. No site has accepted these terms.** No production version,
staffed support hours or on-call contacts have been assigned here. Record the
agreement in the operator’s private service register before accepting orders.
A laboratory build can be evaluated only with authorised test data.

## Which combinations can enter the pilot?

Fill in one record for each site. A passing result applies only to the versions,
configuration and intended use in that record. Rehearse on isolated systems
before a change touches orders.

| Layer | Proposed profile | Record before opening |
|---|---|---|
| Product and data | Managed Supplier Studio in English or German. AAS 3.1, buyer schema 2, JSON or XML inside AASX, delivered in a ZIP. | [The three exact guide versions](../planning/11-phase-a.md#a1-release-boundary), release hashes, ordered language and fields, agreed quantities, attachment policy and approved examples |
| Application | One signed web image per platform. Two replicas behind a TLS gateway. Local browser drafts and backups. | Version, Git commit, image index and platform digest, signed inventory, verified fallback, permitted devices and storage policy |
| Operators | Kubernetes with enforced network policy. Keycloak with a separate PostgreSQL database. The lab baseline uses Kubernetes 1.35, Keycloak 26.5.3 and PostgreSQL 18.7. | Exact cluster, policy engine, gateway, identity provider and database versions and image digests, realm settings, service certificates and revocation procedure |
| User agents | Chromium, Firefox and WebKit automation exercises the application. Each supported product and device needs a separate real-user check. | Browser product and build, OS, locale, accessibility tools, storage policy and [first-use results](../planning/12-user-trial.md) |
| Receiving software | Separate offline verifier from the same signed candidate. Stock BaSyx Java 26.04 is a laboratory comparator. | [Buyer kit](buyer-kit.md) inventory digest, OS, CPU, Python build, signed verifier version, receiver and plug-in builds, writer settings, accepted transformations and independent retained request |
| Operations | Private monitoring and separate access and service response. Independent audit and identity backup. | Collector and alert router versions, routes, owners, escalation test, recovery evidence, retention period and disposal approval |

For each of Digital Nameplate 4.0, Technical Data 2.0.4 and Handover
Documentation 2.0.4, exercise required and expanded fields in both encodings.
Bare `02004` selects another version. The [receiver results](../planning/11-phase-a.md)
show why raw import, reconstruction and buyer acceptance are separate decisions.
If the buyer requires exact raw re-export, keep the Java baseline on hold. An
unexplained change, a missing attachment or a false acceptance stops the route.
For agreed quantities, check both the original order and the agreement.

Classic, desktop, connected equipment, dictionary licences, shared team
storage and dataspace exchange require separate support decisions. They
are outside this proposed handoff.

## Support window and interface changes

The proposed first window covers one approved installation for 90 consecutive
days. Agree the start, end, time zone, scheduled service minutes, planned
maintenance and out-of-hours cover in advance. Extend the agreement before
operating beyond it. Name a primary and a deputy who can respond whenever
real orders are accepted. A gap in cover puts new orders on hold. The
[operating evidence review](../planning/13-site-review.md) measures actual
orders and service over each agreed period.

* Pin the browser assets and the private `/api/studio` endpoints to the same
  build. Keep the prior complete build available for rollback. Test a browser
  that is still open during an upgrade. Require a saved, verified backup before
  a reload that might discard changes. Prevent mixed clients from making
  unverified submissions. Document the permitted client versions.
* Treat the request, quantity agreement, delivery, receipt and backup schemas
  as exchange contracts. Preserve exact original bytes. Test old and new
  readers with retained examples, altered inputs and missing files. For
  closed schemas even an additional field can break a reader. Version the
  contract when a deployed reader cannot safely accept the change. Reject
  unknown versions explicitly. Never silently reinterpret values or units.
* Document each interface change with the previous and proposed behaviour,
  affected integrations, migration, test vectors, known limitations and
  rollback constraints. Propose at least one supported transition release and
  90 days’ notice before withdrawing a deployed contract. Obtain the buyer’s
  agreement to the actual dates. For an urgent suspension, preserve affected
  data and notify owners immediately through the approved private route.
* Assign someone to review upstream notices on every supported service day.
  Triage urgent findings immediately. Rebuild from reviewed dependencies,
  verify the [signed candidate](studio-candidate.md), check notices and
  distribution rights, rerun the twelve deliveries, all negative controls,
  [permissions](managed-studio.md#verify-every-protected-operation),
  monitoring and restore. Test the previous version against retained data.
  Record service impact and obtain release and operator approval before
  rollout. Unresolved high or critical findings block admission. Escalate
  unavailable fixes and document containment, review date and owner.

## Who responds?

Keep personal details and contact addresses out of the public repository.
Fill every cell in an access-controlled copy. Confirm each route with a
two-way test and hand over open work at each shift change. Use an independent
fallback channel during an identity or messaging outage.

| Duty | Accountable for | Primary and deputy | Private route and fallback | Last successful acknowledgement in UTC |
|---|---|---|---|---|
| Service operator | Pause intake, restore, track availability and request IDs | Unassigned | Unassigned | Pending |
| Identity and security | Contain unintended access, reconcile grants and revoke sessions | Unassigned | Unassigned | Pending |
| Release lead | Verify digests, advise rollback and approve patch evidence | Unassigned | Unassigned | Pending |
| Buyer and supplier owners | Quarantine disputed orders, compare original evidence and sign off | Unassigned | Unassigned | Pending |
| Incident lead | Coordinate response, approve service resumption with owners and notify affected parties | Unassigned | Unassigned | Pending |

The project’s [private security reporting channel](https://github.com/hadijannat/idta-submodel-editor/security/advisories/new)
covers reports to the maintainers. It does not provide operational paging.
Follow the [repository security policy](https://github.com/hadijannat/idta-submodel-editor/blob/main/.github/SECURITY.md)
for disclosure. Never include customer files, tokens or private logs in public issues.

## Rehearse the escalation

These response times are proposals to negotiate. Use a disposable environment.
Do not interrupt a site or contact uninvolved staff.

| Event | First response | Proposed human acknowledgement | Next action if there is no acknowledgement |
|---|---|---|---|
| Incorrect approval, data loss, unintended access, or total loss of visibility | Stop affected intake, preserve evidence and involve the incident lead and appropriate owner | 5 minutes | Contact the deputy on the fallback channel at 5 minutes. Escalate to the site authority at 10 minutes. |
| One replica unavailable, sustained service errors or loss of redundancy | Check both workers, dependencies, error counts and backup freshness | 15 minutes | Contact the deputy at 15 minutes. Escalate at 30 minutes or immediately if integrity or access is uncertain. |
| Slow reviews or repeated permission refusals | Review operating conditions or role changes and correlate restricted request IDs | 30 minutes | Escalate to the relevant duty owner. Evidence of unintended access triggers immediate containment. |

1. Start a UTC incident log with an exercise ID, service window, candidate
   digest, owner and exact trigger. Rehearse a missed first delivery, a lost
   worker and an independent access alert. Observe the [private monitoring
   drill](studio-monitoring.md) and check each receiver separately.
2. With the assigned responders, exercise an unanswered primary call, record
   the fallback, verify human acknowledgement and state who may stop orders.
   An HTTP success records a queue receipt only. Track work still at risk
   even if the alert clears.
3. Restore the accepted configuration, reconcile revoked identities and
   [recover the audit](managed-studio.md#recover-restricted-request-records).
   Measure the interval from interruption through verified recovery and the
   age of the **oldest recovery point among required stores**. Proposed limits
   are four hours and fifteen minutes respectively. Reconcile every order,
   including retries, missing confirmations and drafts on affected devices.
4. Reopen an exported draft on a clean profile. Compare the delivery and
   attachments against the buyer’s original. Run the refusal cases. Keep
   intake closed until owners resolve differences and approve resumption.
5. Record the timeline, impact, decisions, customer communications, unresolved
   items, corrective owner, deadline and repeat test. Retain the protected
   evidence under the site’s retention and deletion policy. A failed exercise
   blocks the affected gate until the repeat succeeds.
