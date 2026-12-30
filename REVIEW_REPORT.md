# REVIEW_REPORT

Use this file to record prioritized review findings and remediation status for each review cycle.

## How To Use

- Add one entry per review cycle.
- Prioritize findings with the playbook severity model (`P0`-`P3`).
- Include file paths, impact, and verification evidence.
- Mark findings as resolved only after tests and docs updates are complete.

### Classic template exports and draft recovery · 2026-12-29

The [version matrix](docs/reference/conformance.md) covers the pinned public
catalogue and synthetic values. The [operator guide](docs/features/template-ops.md)
keeps the cases that need supplier decisions separate. A passed matrix row
does not establish the meaning of a code or acceptance by another receiver.

- **P1 · Mixed deployments.** A previous service accepted event changes
  and returned the original direction and state without the submitted
  topic or intervals. Check `Classic-Form-Version` on each successful
  form response before using it. Block missing, unknown or ambiguous
  versions and preserve validation errors. The service exposes the header
  to permitted browser origins. Upgrade browser and API together. Old tabs
  and clients that ignore the header still require an operator check.
- **P1 · Field preservation.** An omitted optional list could hide required
  fields on rows restored from the source. `backend/app/services/draft_lists.py`
  and the validation service now follow the same source positions as hydration.
  Explicit removal stays distinct from omission. In `classic_alternatives.py`,
  reject competing steel shapes and refuse to remove a branch with changed
  metadata or an incoming model link. Preserve false and numeric zero in
  typed metadata. Keep repeated description text in the published order.
  In `backend/app/services/hydrator.py`, use the original annotation positions
  even if editing a semantic ID moves a member in the SDK. Preserve the order
  of fields when a user clears a competing shape and restores a saved draft.
  Reject a request to clear a primary semantic ID when supplemental IDs
  require it. Keep omitted edits distinct from explicit nulls.
- **P1 · Coded properties.** The previous export could retain the ID for
  `PCN` after a change to `PDN`. For a property with a verified one-to-one
  dictionary, check the effective ID in both validation and hydration.
  Require a matching ID or a deliberate removal when changing the code.
  In two documentation templates, changing `en` to `de` carried a
  disputed identifier into JSON and both packages. Retain the original
  pair for review and block reuse of that ID on changed text, including
  new rows. An operator must decide how to resolve the conflict.
- **P2 · Translation comparison.** The checker treated blank language
  controls as lost text after a browser edit. Compare every populated
  translation exactly and check the output for repeated or extra languages.
  Preserve the type of existing references and use the dictionary type for
  replacements. The source warnings for unchanged key types still apply.
- **P1 · Published counts.** The former fallback treated `TwoToMany` as one
  and accepted an incomplete orientation list. Check the relationship
  minimum per composition and the exact row count per populated vector
  list in the editor and API. Omit a cleared optional container from a
  new instance when its prototype requires rows. Keep empty containers
  with no such requirement. Check outgoing semantic edits and incoming
  model links before removal. Compare descriptions at the positions of
  the submitted rows. An omitted row should leave no description to check,
  while a moved or duplicated row keeps its original description.
  A structural check cannot confirm the engineering intent of a link or
  the direction of a vector.
- **P1 · Incomplete measurements.** Reject a measure that requires a unit
  but supplies neither a unit nor a unit ID. Keep the four incomplete
  definitions in `02021@1.0` visible as a source issue. That older release
  previously exported and reopened even though its model failed validation.
  Require a reviewed replacement before restoring that export.
- **P2 · Simulation evidence.** The quality file example conflicts with its
  AML description. Two initial-state options appear as one suggestion.
  Report these conflicts only on the matching 1.1 template and field
  references. Keep the original declarations and all submitted values.
- **P1 · Input changes during export.** Check the source digest on submissions
  from the editor. `frontend/src/hooks/useSubmodelForm.ts` ignores stale
  validation and conformance results. `frontend/src/services/api.ts` checks
  freshness again after receiving file bytes. Invalidate prior checks as
  soon as an attachment changes, including while a response is pending.
  A prior client can omit the
  digest, so this check does not provide universal version pinning.
- **P1 · Package contents and declarations.** Exercise the actual JSON and
  XML writers with absent Blob values, editable Capability and BasicEventElement
  declarations, attachments and thumbnail types. Check that the Time
  Series operation variables stay visible and read-only. Replaying a
  form with replacement variables must fail. `classic_mtp_package.py`
  supports one bounded, reviewed transport layout. The inline and linked
  choices have separate tests. A receiver must agree to a linked delivery.
- **P2 · Template identity.** The configuration step proposed a fresh
  identifier in template mode and could list a parentless template as
  its own parent. Activating a second draft with the same schema could
  leave old values or file handles in the form. Recheck transfers on
  every activation and consume the verified selection once.
  Respect explicit template mode when opening and
  resetting a form. Reopen saved IDs for review without replacing them.
  Check the export mode on browser saves and migration copies. Keep
  instance-only identifiers out of template forms and retain the saved
  values when the mode changes. In `02060`, a requested ID can equal a
  concept ID that ends in a space. The earlier submodel-only path silently
  removed that space. Reject ambiguous renames, and preserve a source ID
  verbatim when retaining it.
- **P2 · Value lists.** A single menu option hid a repeated reference
  in `02049`. Show entries 14 and 18 in the source value list beside
  the two disputed definitions. Keep both entries when exporting and
  leave the selection to the operator.
- **P2 · Row controls.** Use the labelled move and remove buttons with a
  keyboard. Check focus, boundaries and contrast at narrow widths. Test
  both list members and repeated named elements.
- **P2 · Source decisions.** Check concept selections against the exact
  source. `backend/scripts/review_classic_choices.py` compares the delivered
  definitions and detects mismatched receipts. The receipt is unsigned.
  Unit gaps, code inconsistencies and local reference conflicts still require
  publisher review. The separate AAS 3.0 results stay visible.

**Local verification.** The Classic audit ran three profiles in three
formats on 75 published and nine deprecated versions. Python 3.11 and
3.14 agreed on 756 outcomes, including the 461 comparable model digests.
For the published required and expanded forms, 380 of 450 checks passed.
All 54 previously complete versions still passed and six more completed
all six checks. Requesting the explicit 3.1 checks stopped 16 additional
outputs, including ten on deprecated versions. No previously clean
combination failed under that option.

On the revised examples, restoring lists in 252 forms caused no further
refusals. A separate comparison sent the same 90 sample requests to the
earlier and revised services. The revised service rejected 34 of the 45
earlier requests, including all 26 with missing retained answers. The
earlier service rejected two revised requests. Five of the 54 accepted
pairs changed content, including the notification with five missed edits.

A browser trial sent one edited notification to the earlier service with
the common JSON option. The service returned success without applying
five edits. The editor stopped this response and a simulated unknown
version before download. Three retries with the matching service kept
all five edits. The service contract checks passed 222 tests on each
Python version and 212 in the editor.

With the optional container fix, 263 checks passed on each Python version.
In a separate local Studio exercise, keeping the disputed language ID held
all 32 documentation cases. Removing it on synthetic copies allowed all
32 deliveries, up from two. The 12 technical data and nameplate controls
still reopened with the same model and files. Source approval stays open.

All 45 saved inputs retained their validation results. On synthetic copies
of 26 of them, clearing 125 lists changed 13 of the 25 successful models.
Removing exactly 53 empty optional containers from the earlier versions
reproduced the revised models. The disputed language identifier still
blocked the remaining request. The description checks passed 284 tests
on each Python version, including retained rows in different positions.

The two Time Series variants with operations now show all eight declared
variables, up from three. The 12 comparison downloads stayed byte-identical.
All 18 requests to change the read-only variables failed. No operation ran.

A further 52 template requests exercised shared IDs and source decisions.
The revised service blocked all four previously silent ID rewrites and
four attempts to reuse a padded ID without the space. Eight fresh copies
retained the original concepts and their shell links. The 312 focused
identity and export tests passed on each Python version.

The count checks reopened 20 exports and refused 85 requests
on each Python version. Across 22 synthetic pilot choices, 66 downloads
reopened and 30 requests missing a required answer failed. These checks
cover local behavior. External acceptance and source decisions remain open.

Keep the published template inputs unchanged. Recheck the intended receiver
and local reference warnings before using these examples in an exchange.

### Classic batch export · 2026-12-26

`POST /api/export/batch` matched the single-template handler before it reached the ZIP route. The static route now comes first. The single and batch paths share validation and rendering. Filenames are preflighted as a set, output has a byte budget and the first failed row cancels the archive. PDF availability is checked explicitly. The response never omits a requested format. Studio continues to use its separate manifest and partial-success contract.

The HTTP regression submits 100 mixed JSON and AASX exports, checks every instance with the AAS 3.0 test engine and confirms identifiers, shell links and integers beyond the JavaScript safe range. Additional cases cover invalid input, duplicate file names, limits, disabled PDF creation and upstream failures. The 100-row fixture is one synthetic Classic template.

### Catalogue continuity under reload · 2026-12-26

IndexedDB returns drafts by primary key. Many imports share a millisecond and therefore appeared in random order after a reload. Imports now use one transaction timestamp. Recovery breaks ties by source digest and numeric row. Later manual changes keep their position ahead of older batches.

The authenticated lab rechecked 100 valid CSV products and a mixed Excel sheet through the browser. The previous image presented a different row order, though all 103 accepted product digests were correct. On the changed image the row order survived both reloads, a cancelled preview left no extra draft, all 206 files matched and each of the five blocked rows had the expected issue. The separate buyer uses the new hash-locked dependency list. This exercise covers the example Buyer A profile and synthetic nameplates. It does not qualify batch migration or undo after import.

### Phase A · Coordinated Kubernetes version changes · 2026-12-26

The first staged candidate exposed two failures in the component tests. The base and development API moved to the candidate while the optional dataspace initializer, worker and scheduler kept the previous tag. The version command now checks and updates all three image references. The regression changes versions, deliberately leaves each manifest inconsistent and requires the check to fail. Rehearse on an isolated candidate checkout, since the four processes all use matching tags on the default branch.

### Phase A · Private release verification · 2026-12-26

The public release workflow retains its existing eight artifacts and registry policy. The separate `deploy/studio/candidate.py` path verifies a fixed private file set, an independently supplied approved signing identity, full Git revision and platform, the exact source archive, both Python distributions, runtime application files, notices and image attestations. The shared registry reader also checks statement subjects. Only the private rehearsal uses an ephemeral test key. No keys, release tags, uploads or approved trust roots are supplied by the code.

All 46 release helper tests and eight deployment and receipt tests passed, including a real detached OpenSSH test signature. A local ARM64 rehearsal checked the complete package, refused eight negative controls and loaded the expected index digest. The image now omits installer code from its runtime virtual environment. The full regression at the dependency refresh passed 6,931 backend tests and 2,280 frontend tests. The release owner still needs to approve notices, distribution, a protected signer, the exact target architecture, independent installation and rollback.

### Phase A · Runtime and test dependency refresh · 2026-12-26

The managed lock audit identified 43 reports against Pillow 12.3.0. The backend, managed image, private Python verifier and desktop build now require [Pillow 13](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html). The 39-package managed lock still reports one [moderate ImageMath advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9). As of this check, no fixed version is listed. Studio opens PNG and JPEG through Pillow and the product code has no direct ImageMath calls. Track the upstream fix and review any new image processing before release. No risk acceptance is implied.

The frontend lock now selects [parse5 8.1.1](https://github.com/advisories/GHSA-wp8c-jm64-5g84) through jsdom and its required entities version. The npm audit reported zero advisories. The focused Python suite passed 378 checks with Pillow 13. Re-audit on the deployment date and review the base image and operational controls independently.

### Phase A · Managed web installation and service checks · 2026-12-26

The new web entry point serves only a marked Studio build and the authenticated Studio router. Production settings, an HTTPS Keycloak realm, exact client and audience, signature validation and client roles are mandatory. The default editor and desktop entry points retain their existing behaviour. Locking a workspace hides the editor and drops the token. Users still need a private device profile and off-device backups. A new session cannot take over an open draft under a different subject or role set. Unexpected exceptions use a correlation ID. Worker admission now budgets uploads separately from idle connections.

Two restricted namespaces on one disposable Kubernetes 1.35 node each reached two ready pods. A rejected replacement stayed unavailable while the earlier pods served a handoff. After rollback, a scale-to-zero exercise and audit-secret change reached two available pods in 9.5 seconds and verified both retained and regenerated deliveries in 17.6 seconds. A separate two-image Docker exercise verified sign-in against a replacement Keycloak key, rejection of the old token after refresh, backup exchange in both directions and eleven screens in each language with no detected axe violations. The first 25-account preflight reached Uvicorn’s connection limit. The revised service processed 75 of 75 overlapping reviews with 25 distinct signed-in accounts and a p95 of 1.341 seconds. No digest differed.

These are isolated laboratory results using a development realm, test certificates and fictional orders. The Kubernetes port-forward bypassed the public gateway. Actual network policy enforcement, identity backups, independent installation, human accessibility review, licensed content, site recovery and operating acceptance remain separate checks. Follow [the deployment guide](docs/reference/managed-studio.md).

### Phase A · Buyer quantities and receipt matrix · 2026-12-26

**P1 · An agreed unit can change outside a generic request.** With an otherwise valid P-402 package, changing bar to pascal at the same decimal value passed generic inspection. A buyer can now require the additional `check-quantities` command with an independently held agreement. It checks the original request digest, identity, exact decimal string, semantic reference and sole unit reference after a successful inspection and independent read. Existing requests and the inspection report schema are unchanged. Where quantities matter, both checks remain necessary.

The 26 matrix and boundary tests passed, including wrong original, reserved ID, missing file, old patch, changed unit and unavailable reader in both encodings. The 322 verifier and dependency-boundary tests passed. A clean wheel verified 12 pilot and three battery cases. Twelve isolated BaSyx Java 26.04 imports returned 400 of 412 records unchanged. Verified recovery rebuilt every input byte for byte, including 16 attachments in total. These synthetic checks do not qualify an external buyer.

### Phase A · Catalogue reproducibility · 2026-12-26

**P2 · Stale handoff evidence.** Regenerating `backend/app/services/studio/resources/idta-catalogue.json` against IDTA commit `e629f8ecfa05253b0e3b3e9aa1e2307404855bdd` changed checks on 35 of 235 records. On the newest 75 published patches the synthetic buyer ZIP count moved from 19 to 22. The regenerated reference and README report the new results. No check was relaxed. The CI conformance job replays the pinned Git objects and compares the complete output and guide reference.

Local verification passed both generator checks, 38 catalogue tests, actionlint and strict documentation build. The new regression covers changed per-release outcomes even when totals agree. External CI and industrial acceptance are pending.

### Carbon footprint panel · 2026-12-23

**Verdict** Approved in the second independent review. The first approved the paths and found item 2. Item 3 comes from the second review and was corrected afterwards as the reviewer described.

1. **Values in the wrong place (high, on `main` before this branch)** Corrected. In IDTA 02023 the footprints are a list. The panel left out `elements` in the path of a list item, so CO2, unit, quantity and publication date never reached the form or the export. A unit test had stated the wrong path as correct.
2. **Hidden footprint (medium)** Corrected. The panel counted the footprints once. After the last one was removed in the form, typing in the panel added an incomplete one. It now follows the list and applies no result when the list is empty.
3. **Choice jumped to a new footprint (low)** Corrected. This happened after the chosen footprint was removed and another one added.
4. **Publication date with a time (found while testing)** Corrected. The panel uses the same input type as the form.

**Verification** The path tests failed on the old code. A run from template to export delivered the four values with the new code and none with the old. The panel was also used in Chromium with two footprints. Both runs used the repository's filled example, not the published template file.

**Open** A footprint that is a single collection does not follow later changes in the form. IDTA 02023 uses a list. Magic Import has its own fallback for paths with the same missing part. It is used when the schema does not name the field.

### Text pattern memory · 2026-12-22

**Verdict** Approved in an independent review.

1. **One small upload could exhaust the server (high, found while testing SEM7)** Corrected. Some text patterns of `aas-core` repeat a capturing group, and Python keeps a record for each character while such a pattern matches. An address of 400,000 characters needed 2.3 GB. The groups no longer capture, and the same text needs about 40 MB.
2. **Same answers as before** The tests compare the changed patterns with the originals. The date pattern keeps its groups because the library reads them.

**Scope** This changes loaded patterns of the library in memory, not the library itself. A new `aas-core` version needs the same tests. The file exists twice because Studio is shipped on its own, and a test keeps both copies equal.

### SEM7a · 2026-12-22

**Verdict** Approved in the second independent review. The first requested changes.

1. **Values with no rule (medium)** Corrected. A data type the validator has no rule for is reported as unknown, and a resolver that returns an empty record no longer raises an error.
2. **Comparison by text (medium)** Corrected. Numbers and booleans are compared by value. Dates, times and links have several valid spellings, so a difference there is reported as unknown.
3. **Published identifiers with stray spaces (low)** Corrected. Five bundled IDTA files contain them. They resolve, and the identifier is kept as published.
4. **Deep nesting (low)** Corrected. A fixed depth limit replaces dependence on the caller's stack.
5. **Findings in official templates (information)** 55 findings in the bundled IDTA files were checked by hand against their concept fields and are genuine. They stay advisory.

**Scope** A pure function with no route or user interface. It never changes an identifier and puts no dictionary text in a report.

### SEM7b · 2026-12-22

**Verdict** Approved in the fourth independent review. Its two low remarks were corrected afterwards as the reviewer described and were not reviewed again.

Three reviews requested changes. The first had 17 findings and one open question, the second 4 and the third 6. All were corrected.

1. **Small requests with large effects (critical and high, reviews 1 to 3)** Corrected. The public check needs no token. Repeated texts, many equal findings, long language tags and invalid characters could keep it busy for 45 seconds, use 280 MB for good or end in a server error. Reports, texts and tags now have limits, and repeated findings use up the same budget. The slowest request of the third review now takes under one second.
2. **`verified` although something was open (high, reviews 1 to 3)** Corrected. Units missing from a release, entries of a list, concepts for one value on a list or file, and a project's own data type beside a mapping now appear as unknown.
3. **False alarms (medium, first review)** Corrected. Another spelling of a value identifier, or a unit written as text, is no longer called a contradiction.
4. **Mappings that never took effect (medium, first review)** Corrected. A mapping names the releases of both ends, and the report says why an approved mapping was not used.
5. **Documentation claimed too much (medium, reviews 1, 3 and 4)** Corrected. The hash chain finds damage, not a deliberate rewrite by someone who can write the file. The text also names what `verified` does not cover.
6. **Smaller points (low, reviews 1, 2 and 4)** Corrected. They concerned status codes, control characters, names with surrounding spaces, the permission for the active release, and lists that name one concept twice.

**Scope** Fictional releases only. No licensed ECLASS or IEC CDD release has been checked. The software never derives a mapping, and it cannot tell whether two accounts belong to two people.

### DS2 · 2026-12-22

**Verdict** Approved in the second independent review. The same reviewer then approved the corrections to its remaining points. The approval covers the code and tests. The runs on real connectors were checked separately.

The first review requested changes with 17 findings (2 high, 7 medium, 8 low). The second had one medium and five low findings and one open question, the third three low findings. The check of their corrections found one medium regression.

1. **Approval lost through a short delay (high, first review)** Corrected. If a step of the former revision was still running, the new approval was recorded as refused for good. Only reasons that no repetition can change now end an approval.
2. **Withdrawn revision shown as replaced (high, first review)** Corrected. Open steps that a withdrawal ends are now shown as ended by withdrawal.
3. **Package shown as stored although it was gone (medium, open question of the second review)** Corrected. If the terms changed while a package was being replaced, the next attempt was refused before it touched the repository. The screen took this as proof that the former package was back. Only the attempt that wrote can now prove that.
4. **Data of the former person (medium and low, first and second review)** Corrected. After another person signed in, the former person's overview, open form, request file or last message could still be shown. The server had always checked each action.
5. **Registration shown as confirmed while a newer one was open (medium, first review)** Corrected.
6. **Stages that waited for good (medium, second review)** Corrected. In three sequences no step was left that could end the waiting. The screen now names the end or asks a person to act.
7. **Cost of the overview (medium, first review)** Corrected. It took 7.5 s for 200 revisions of one product and now takes 0.11 s. It is read in pages, and the browser waits for one answer before it asks again.
8. **Browser test without effect (medium, first review)** Corrected. The search for "Confirmed" also matched "was confirmed" in the text for a lost state. States are now compared exactly.
9. **Test stand on a real store (medium, first review)** Corrected. The simulated worker could end the steps of a real exchange. It now refuses a folder that is in use.
10. **Exchange half configured (medium, first review)** Corrected. Missing sign-in settings now switch it off.
11. **Keyboard focus and announcements (medium, first review)** Corrected.
12. **Damaged file (low, second and third review)** Corrected. The approval stayed open without a usable message. It now ends, and the text says that the operator has to act.
13. **Sign-in blocked by an unanswered action (low, second review)** Corrected. Leaving now ends the request, and every action has a limit of five minutes.
14. **Replaced although still in place (low, third review)** Corrected, with one accepted exception. After an interrupted write and a refused upload, the repository may hold a revision that is shown as replaced or failed. No success is claimed, and the next approval repairs it.
15. **Lost although put back (low, third review)** Accepted. If a worker dies after it has put a package back but before it records this, the screen says the package may be gone.
16. **Older confirmation shown after a refusal (medium, check of the corrections)** Corrected. The correction of item 14 passed over a later refusal of the same revision and showed an older confirmation. The package was gone. The newest step that ran now decides. The random histories had not found this, a directed test did.
17. **Smaller points (low, all reviews)** Corrected. They concerned German texts, late answers, answers that mixed two moments, a check in the qualification script and single lines without a test.

**Runs on real connectors** The Studio run and the revision run passed on the final sources. An earlier revision run on the same sources failed because the connectors ended a negotiation. It kept no connector log, so the cause is not proven. DS1g describes the message collision that it resembles.

**Not proven on real connectors** Items 3, 6, 14, 15 and 16. They were shown with the real worker and repository code against simulated services, among them more than 1,000 random histories.

**Gate** Partly met. The Policy Builder does not set the terms of the exchange, which are fixed in the lab. A buyer who is refused appears in the recorded evidence but not as a state of its own on the screen.

**Scope** Fictional participants, synthetic orders, a local sign-in service, SQLite on one host.

### DS1h, one worker for each side · 2026-12-22

**Verdict** Approved. The logic passed in the second independent review and the security in the third. Of its three low points one is corrected and two are open.

Two reviewers worked separately, one on the logic and one on security. Both refused the first version.

**Logic**

1. **Exchanges that stopped for good without a word (high, four findings)** Corrected. An old copy of a request that arrived after a newer one took its place. A receipt for an earlier transfer was never accepted. One product whose access had ended kept the supplier's worker from all others. A crash between two records left a step that nobody could finish. A signed receipt now decides which transfer counted, each product is handled on its own, and both records are written together.
2. **A connector that had lost a contract went unnoticed (medium)** Corrected. The worker compares its records with the connector before every step and does nothing while they differ.
3. **A transfer in use was ended (medium, second review)** Corrected. The connector shows only when a transfer last changed. An ended one therefore looked newer than it was, and the worker ended the one the buyer still needed.
4. **Tests that agreed with the fault (medium)** One old test had passed because of the faulty behaviour. It was replaced. The simulated connector now shows the time of the last change, as the real one does.

**Security**

1. **A flood of receipts could fill the disk (high)** Corrected. At most 100 receipts wait, and what is turned away is counted.
2. **The worker could use Docker and the signing key (high)** Corrected. The inspector is a program with a user of its own, and one group can reach it.
3. **The partner's certificate authority vouched for one's own services (medium)** Corrected. It counts for the partner's two addresses only.
4. **The receipt was said to prove more than it does (medium)** Corrected in the guide. The inspector checks the file against the order. What the receipt says about the agreement comes from the buyer's worker.
5. **Cost and wording (medium and low, second review)** Corrected. Many waiting receipts no longer read the connector's whole lists again. A file that fails its check ends the step instead of being inspected again and again. The guide names the group that both users need, and two limits that a partner can reach.

**Labs**

1. **Two lab scripts still assumed one worker for both sides (medium, found by running every lab)** Corrected. The receipt lab expected the former reason when the buyer never placed the order. The chain of meaning still used the shared store. The worker itself was right. In a separate review neither script tested materially less than before.
2. **A correct ending could fail the chain lab (low)** Corrected. The supplier may end a spare transfer before the count is taken. The lab now records it and checks that only the transfer in use is open.

**Open, low (third security review)**

1. If a list of the connector holds 1,000 entries or more, it is asked for once per waiting receipt, and the worker then names the wrong reason.
2. A certificate given as a link to another link is checked at both ends, but not in between. The guide asks for the file itself.

A third point is corrected: a false receipt that names a real transfer under another request no longer causes requests of its own. With the right request and other false content it still causes about three.

**Open, by design** Studio can go on waiting for a receipt although one for an earlier transfer was accepted. Whoever misuses the buyer's key can fill the 100 places for good. The worker stops at 1,000 entries in one list of its connector. A receipt that no record proves is reported and never accepted.

### DS4c, new keys and passwords · 2026-12-22

**Verdict** Approved in the second independent review. One low point is open: the search for tokens could miss a side file that is removed and created again between two reads.

The first review requested changes with 11 findings, one high and five medium. It found no leak and no fault in the new functions. Most findings said that the text claimed more than the run had shown.

1. **A connector that keeps its contracts stops the worker (high)** The guide said so, and the work went into the plan. DS1h has since solved it. The worker had treated every restart as a new lifetime and refused it while a connector still listed work of ours.
2. **Claims beyond the run (medium)** The run now tries the supplier's old transfer key too, changes the registry password again while a contract is open and checks that the entry stays.
3. **A check that accepted any failure (medium)** Only the refusal by the supplier counts now, and a participant with a known key has to get an answer in the same minute.
4. **The order with a partner (medium)** The guide asks for an agreed time. Requests are refused until both sides have started with the new key.
5. **Smaller points (low)** Corrected. A missing key is noticed before anything is replaced, and a killed run leaves nothing that blocks the next.

**Found in the lab** The second run failed in the test script, not in the worker. Its search for tokens read a side file that SQLite had just removed. It now reads everything again.

**Scope** One host, fictional participants, no partner.

### DS3b, part type in Supplier Studio · 2026-12-22

**Verdict** Approved in the third independent review. Its two low points are open: the limit counts characters, so a crafted file of 28 KB can still give an answer of 36 MB, and a package full of large pictures takes about five seconds on every upload route.

The first review requested changes with 12 findings, three of them high.

1. **A small file could keep the service busy for minutes (high)** Corrected. 1,000 sections and fields took 26 seconds. 5,000 now take 0.3 seconds.
2. **Long names made a huge answer (high, first and second review)** Corrected. A file of 0.4 MB gave 100 MB, and after the first correction 251 MB with many languages. All names in the list together now have a limit.
3. **The download could hold the language chosen before (high)** Corrected. Nothing can be saved until the answer for the chosen language is there.
4. **A server error for a field of the wrong kind (medium)** Corrected. The field stays unresolved with that reason.
5. **Two identifiers of one type (medium)** Corrected. A copy made as a product type has a new asset identifier beside the old type identifier. The part type stays unresolved until a person decides.
6. **Tests that passed without the rule (medium)** Corrected. 20 of 21 rules now make a test fail when they are removed. After the last correction two of them no longer did. A further test, not reviewed, closed that gap. The last one repeats a check of the request helper.
7. **Smaller points (low)** Corrected. They concerned names in the list, a lost `valueId`, an old error message, the keyboard focus, labels for screen readers and a size limit in the reference.

### DS4b, series of backups · 2026-12-22

**Verdict** Approved in the first independent review, and again after the corrections. The four low points of the second check concern the guide and one test. They were corrected and not reviewed again.

The first review found no way to lose a good backup or to publish a bad one. It killed a run and filled the disk at 42 points.

1. **Records left outside the protected folder (medium)** Corrected. A killed run left a readable copy of the records in the folder for temporary files. The copy now lies inside the unfinished backup, and the next run removes it.
2. **One old backup that cannot be removed stopped all later ones (medium)** Corrected. The new backup is written first. The command then ends with an error that names the old folder.
3. **Eleven safety rules without a test (medium)** Corrected. Each of 14 deliberate faults now makes a test fail.
4. **A damaged backup reported as a damaged exchange (low)** Corrected. The last backup is compared with its own digests first.
5. **Folders of others removed, folder open to others accepted (low)** Corrected. Only exact names are removed, and the folder must be private.
6. **Missing advice (low)** Added to the guide: a clock that ran ahead, the timer after a restore, a check of the copy on another host, one host for each folder, and the space for one more copy.

**Also found** The tests of the PostgreSQL store itself were skipped by the documented command and by the CI job. Both now run them in a second step.

### DS2b, terms of access · 2026-12-22

**Verdict** Approved in the second independent review. Its five low points were corrected afterwards as the reviewer described or more simply, and were not reviewed again.

The first review requested changes with nine findings (1 high, 3 medium, 5 low). It found no way to get a contract, a transfer or the file after the end, or for anyone but the recipient.

1. **Typing a date could blank the page (high)** Corrected. A browser gives a year with up to six digits while someone types. Studio converted it without a check, and the whole page disappeared. The field now takes four digits, and a unit test gives the longer years that caused it.
2. **Product missing after an interrupted replacement (medium)** Corrected. If a worker died while it replaced a package and the end passed before the next attempt, the repository kept neither package. A replacement that has begun is now finished. It is not offered.
3. **Statements about access that were not true (medium)** Corrected. The hint said that the recipient can get the file although no offer was live, or that a product is listed although a newer one was. It now follows the recorded stages.
4. **Approval offered after the end (medium)** Corrected. The server refused it, but the screen did not say how to go on.
5. **Delivery shown as failed although the buyer has the file (low)** Accepted, and now said on screen. It needs a worker that dies between receiving and recording just before the end.
6. **"Ask again" announced where nobody can (low)** Corrected.
7. **Times without a zone, and a past time in the form (low)** Corrected.
8. **Numbers and fractions read as a time (low)** Corrected. Only whole seconds with a time zone are accepted.
9. **Rules without a test (low)** Corrected. The exact second, the name of the policy and each condition on screen have a test that fails without them.

10. **Remaining points of the second review (low)** Corrected. Three sentences in the documentation described behaviour that the code does not have. The screen suggested a delivery that had not begun, and an approval that ran out stayed on screen as valid.

**Scope** That the connector calls the check of the end before each download is shown by the runs on real connectors, not by a unit test.

### SEM8 · 2026-12-22

**Verdict** Approved in the second independent review. Its ten remaining points were corrected afterwards as the reviewer described, each with a test where one was possible. Those corrections were not reviewed again.

The first review requested changes with 22 findings. The second confirmed 20 as closed, found one still open and accepted one as documented.

1. **Licensed text after signing out (first review)** Corrected. While a source was slow, the text of the former person could stay on the screen. Each answer now belongs to the exact sources that gave it, so signing out, expiry and a change of person all remove it at once.
2. **A damaged release blocked the way back (first review)** Corrected. The healthy releases are listed, and a person can switch to one of them.
3. **Unusable and not found were the same (first review)** Corrected, from the store up to the screen.
4. **Money (first review)** Corrected. A request to the web service needs a confirmation for exactly this identifier. The confirmation ends with the request, and a double click sends one.
5. **Given identifiers (first review)** Corrected. A reference with several parts is shown whole before it is replaced, and the text no longer claims that a template gave what a person may have chosen.
6. **One badly kept folder hid both dictionaries (medium, second review)** Corrected. It came with the correction of item 2.
7. **The browser job in CI could not pass (medium, both reviews)** Corrected. The runner built the pages for another server. The exchange job had the same fault. Both commands passed locally with the settings of the runner. The workflow itself has not run on GitHub.
8. **A paid answer could vanish (low, second review)** Corrected. It stays readable if the service stops.
9. **Smaller points (low, second review)** Corrected. They concerned the keyboard focus, a message when a sign-in ends, the version beside a source, texts with a zero byte, a readable log beside a damaged pointer, the search text of the former person and two rules without a test.

**Accepted** The older public ECLASS route has no confirmation and no budget. It works only in development with its own switch, no editor names it, and the documentation says so.

**Scope** Fictional releases, a local sign-in and a local web service. No licensed dictionary, no live request and no screen reader.

### DS4a · 2026-12-22

**Verdict** Approved in the second independent review. Its nine remaining points were corrected afterwards as the reviewer described, each with a test where one was possible. Those corrections were not reviewed again.

The first review requested changes with 20 findings (3 high, 7 medium, 10 low). The second confirmed all high ones as closed and named 2 medium and 7 low points, some of them left over from the first.

1. **A refused restore changed a live exchange (high, first review)** Corrected. The target is now checked before anything is written.
2. **An empty backup was reported as good (high, first review)** Corrected. A folder without an exchange, or files without records, is refused. A backup replays its own history before it gets its name.
3. **A silent database blocked all metrics (high, first review)** Corrected. The exchange values give up after three seconds, and the end of the process no longer waits for the database either.
4. **Server settings could weaken a decision (medium, first review)** Corrected. Each transaction sets its own isolation level, so a read cannot be older than its lock.
5. **A changed table could go unnoticed (medium, both reviews)** Corrected. Defaults, rules, functions, row security, changed columns and doubled constraints are compared.
6. **The service could have more rights than intended (medium, both reviews)** Corrected. Rights through a group, `PUBLIC` or a role it can take on now stop the service, and `prepare` names them.
7. **Temporary faults looked final (medium and low, both reviews)** Corrected for a settings file being replaced, a refused sign-in, a missing database and a standby server.
8. **Backups said too little (low, second review)** Corrected. A damaged file or history is named, reading creates no file, and a folder of a former SQLite exchange is not reused.
9. **Documentation, paths and tests (medium and low, both reviews)** Corrected. Of 23 deliberate faults in the corrected places, the tests catch all.

**Found in the lab** A worker ended with an error instead of waiting while the password was being changed. It waits now, and a test covers it.

**Gate** Partly met. Still missing are the independent security assessment, a restore on an operator's own systems, tracing across the connectors and an audit copy outside the operator's reach.

**Scope** PostgreSQL 16 on one host, fictional participants, a local sign-in service. A real failover was not run.

### DS3a · 2026-12-22

**Verdict** Approved in the second independent review. Its six low points were corrected afterwards, each with a test. Those corrections were not reviewed again.

The first review requested changes with 11 findings, two of them high.

1. **The second package was never stored (high, first review)** Corrected. The XML package had the same content as the JSON one, so nothing was sent to BaSyx and the XML path was not proven. The XML package is now a changed second issue, and the lab counts one upload and nine removals.
2. **The list of values left out was incomplete (high, first review)** Corrected. It now names all 28 values of the pump, and tests cover each kind of element.
3. **A badly stored registry entry stayed (first and second review)** Corrected. An entry that cannot be read back is removed, but only if this run created it. An answer that the entry already exists removes nothing.
4. **An ambiguous source (second review)** Corrected. More than one general section is refused with that reason, and nothing is picked.
5. **The replaced offer (second review)** Corrected in the lab and the text. The offer of the first package stays open after the replacement and after the withdrawal of the second. The lab checks both.
6. **Smaller points (low, both reviews)** Corrected. They concerned exact counts instead of lower limits, values with surrounding spaces, the text of the reference page and tests that would have missed six deliberate faults.

**Found in the lab** BaSyx fills in list order flags that a package leaves out. The registry adds a creation time and returns identifiers in its own order. Both are handled, and the first is refused unless the package states the flags.

**Gate** The local part only. The gate of DS3 needs a partner who operates the other side.

**Scope** Fictional participants, one host. Schema, example and model come from the official Tractus-X repository, unchanged and with their licence.

### SEM9 · 2026-12-22

**Verdict** Approved in the third independent review. The approval covers the code, the tests and the recorded lab result. The reviewer did not repeat the run.

The first review requested changes with 11 findings, four of them high. The second closed ten and named one medium and four low points. The third found only five sentences in the records to tighten.

1. **Products refused by the exchange (high, first review)** Corrected. The drive, valve and controller shared one identity, and guides define some concepts differently. Each now has its own identifiers and its own lab.
2. **Definitions not stored twice (high, first review)** Corrected. The definitions of the first package stayed in BaSyx, so the second format was compared with them. BaSyx is now emptied in between.
3. **Misused field not reported (high, first review)** Corrected. One of two misused fields was not reported, and the check hid that. Each is now tried alone with its exact place and reason.
4. **Changes that could be missed (high, first review)** Corrected. The comparison read a chosen list of properties. It now reads all of them, reports a second record at the same place, and requires the exact order as well.
5. **A check that could not fail (medium, second review)** Corrected. It asked whether a release holds an identifier but knew only one of the two answers for "no". A version that the release does not hold now has to be reported.
6. **Smaller points (medium and low, both reviews)** Corrected. They concerned the pump's own comparison, attachment paths, units, the dictionary release, digests in the result, wording and the position of a step in CI.

**Found in the lab** BaSyx writes out the default kind of a qualifier. This is counted and not hidden. That stopped the first run. The next two stopped because of errors in the script itself, and a fourth was ended by hand when the first review asked for changes. The fifth passed before the last corrections, and the sixth is the evidence.

**Gate** Q4 in the lab. Q5 needs licensed releases and at least 100 authorised models.

**Scope** Fictional releases and participants on one host. The new CI step has not run on GitHub.

### DS1g · 2026-12-22

**Verdict** Approved in the fourth independent review. The same reviewer then confirmed one addition to the last correction. The approval covers the code and tests. The run on real connectors was checked separately.

Three reviews requested changes. The first had 12 findings, the second 8 and the third 10. The fourth had one medium finding and four remarks, and the confirmation two remarks.

1. **Former package lost (high, first review)** Corrected. A replacement that turned out to be unusable and was then interrupted left neither package. The store now records that a change has begun and which package was there, and the next worker brings it back.
2. **Withdrawn revision still written (high, first and second review)** Corrected. A step that a worker had already claimed could write after a withdrawal request. The start of a write is now refused in the same transaction that checks for a withdrawal.
3. **Approval without the revision it replaces (high, first review)** Corrected. Such an approval for an existing product waited and later took the free place. It now ends as `conflict` at once, also for products approved before this version.
4. **Another product's submodel deleted (high, second review)** Corrected. Two products may contain the same submodel identifier. A repeated step could delete the one of the other product. An identifier now belongs to the product that is stored with it or has begun to write it, and one package is written at a time in each organisation.
5. **Identifiers checked too late (high, third review)** Corrected. The check came after the first change, so a package could be lost or two products could block each other. It now comes before the first change and again when the write begins.
6. **Unfinished write forgotten (medium, third review)** Corrected. A later step that never wrote anything erased the record of an earlier unfinished write.
7. **Wrong product name locks out others (medium, second and third review)** Corrected. An approval with a mistyped shell reserved it for good. An approval that ended before anything was written now reserves nothing.
8. **Read-back errors (medium, all reviews)** Corrected. One lost answer rejected a correct package. A second full read for every difference could outlast the lease. The second read now happens only after an internal error of the server.
9. **Unknown outcome (medium, first review)** Corrected. The step gave up its lease at once although its request could still be carried out. It now keeps the lease until it runs out.
10. **Registry entry of an invalid former package (medium, first review)** Corrected. It prevented the corrected revision from being registered.
11. **Checks lost on a second attempt (medium, first review)** Corrected. The worker now also checks after a restart that the replaced revision can no longer be found, and replayed events are checked as strictly as before.
12. **Revision that waits for good (high, found while correcting the third review)** Corrected. If any earlier revision had ever wanted an identifier of another product, all later ones waited. Only what the new revision itself needs counts now.
13. **Limits stated in the documentation (medium, second and third review)** Corrected. Three remedies did not work as described.
14. **Withdrawn product keeps its identifiers (low, third review)** Accepted and documented.
15. **Cost of the check for other products (low, third review)** Accepted for the lab. It took 0.13 s with 300 products and 1.9 s with 1,000.
16. **Busy connector in the qualification script (found in a failed run)** Corrected. The supplier's connector answered 409 to a request to end a transfer. The script now repeats the request for up to 30 seconds and still requires the end. The product code already did.

17. **Slip in two revisions (medium, fourth review)** Corrected. An approval that ended before anything was written, through a newer approval or a restart, still reserved the shell it named. It no longer does.
18. **Repeated approval after a restart (found while correcting the fourth review)** Corrected. With correction 17 alone, an old approval could be repeated after another product had taken its shell. Two products would then have shared one shell. The repetition is now refused.
19. **Older product and a wrong shell (low, confirmation)** Accepted and documented. This concerns products approved before this version. While a wrong shell waits for the worker, a new product can take the right one. The reviewer expects no loss, because the identifiers stay reserved, but did not test it with the worker.

**Not proven on real connectors** The repeated request after a busy connector. No connector was busy in the final run.

**Scope** Synthetic orders, SQLite on one host and one repository for each organisation. A withdrawal or replacement never recalls bytes that a buyer already has.

### DS1f.3 · 2026-12-22

**Verdict** Approved on 2026-12-22 by the third independent review. The first two requested changes. The approval covers the code and tests. The run on real connectors was checked separately.

1. **Several supplier items for one request (high, found on real connectors)** Corrected. After about a minute of silence the buyer's connector sends its request again, and the supplier can start one negotiation or transfer for each copy. The worker uses only the item the buyer's connector names and ends the others.
2. **Withdrawal left access behind (high, first review)** Corrected. A transfer the store did not know, for example one from an earlier connector lifetime, stayed open. Withdrawal now ends every transfer and open negotiation of the revision on the connectors themselves.
3. **One failing part stopped the others (medium, first review)** Corrected. A full disk could keep the offer open, and a crowded queue could starve a withdrawal.
4. **Replaced workers (medium, first review)** Corrected. A worker whose lease was taken over can no longer store received bytes or a receipt.
5. **Connectors that disagree (high, second review)** Corrected. An end known to only one connector left the step waiting for good. It now becomes `rejected`, and only a person can ask again.
6. **Limit of 50 list entries (medium, second review)** Corrected. The worker reads up to 1,000 entries and refuses more. A real connector returned 120.
7. **Withdrawal confirmed too early (medium, second review)** Corrected. A late copy of a request could open a transfer afterwards. Confirmation now waits two minutes after the last answer. Access is closed at once.
8. **Untested guards (medium, second and third review)** Corrected. Mutations that no test noticed now fail a test. Changing only the order in which withdrawal ends items on the two connectors is still not noticed.
9. **Qualification may refuse a correct result (low, third review)** Corrected in DS1g. After a one-sided agreement and a retry the buyer holds two finished agreements, but the script expects one.
10. **Transfer completed only on the supplier's side (low, third review)** Corrected in DS1g. The step would wait without end. Withdrawal still works. The lab has not shown this state.

**Scope** One worker acts for both lab participants. Synthetic orders, SQLite on one host. The supplier can have one offer at a time in this version.

### DS1f.2 · 2026-12-21

**Verdict** Approved on 2026-12-22 by the third independent review. The first two requested changes. Items 14 and 15 come from the approving review and were corrected afterwards. They are covered by tests and were not reviewed again.

1. **Withdrawal before inspection (high)** Corrected. A live offer could not be withdrawn until the buyer's inspection was confirmed. Withdrawal now needs only a registration that may exist, binds the revision permanently, and cannot be confirmed while a negotiation or transfer is unreconciled.
2. **Connector state loss (medium)** Corrected. One lost connector retired a revision for good. Each connector lifetime is now a recorded epoch. Opening a new one closes older work in the organisation with a reason and lets an approved revision start again.
3. **Clock values (medium)** Corrected. A time more than 30 seconds ahead of the host is refused, because an append-only log cannot be repaired afterwards.
4. **Hidden causes (medium)** Corrected. A busy database raises `Unavailable`, a duplicate remote identity is named, and defects keep their cause.
5. **Ended operations reported as scheduled (medium)** Corrected. Resubmission raises `operation ended`.
6. **Provider rejection and trigger bodies (low)** Corrected. `rejected` is a terminal reason. The schema check compares every stored statement.
7. **Abandoned withdrawal (high, second review)** Corrected. A worker could end a withdrawal as refused, after which it could never be requested again. A withdrawal can now be delayed but not abandoned.
8. **Lease renewal (medium, second review)** Corrected. A hung worker can no longer hold back a requested withdrawal by renewing its lease.
9. **Error reporting (low, second review)** Corrected. Only a busy or locked database counts as retryable, decoder errors no longer carry stored text, and a withdrawn revision is refused on resubmission.
10. **Accepted (low, second review)** A refused submission can leave its content-addressed bytes in the store. A corrupted record stops withdrawal for its revision and epoch changes for its organisation until an operator intervenes.
11. **Withdrawal after a connector restart (high, found before commit)** Corrected. Opening a new epoch ended a pending withdrawal for good, although the registry entry and the delivery marker survive a connector restart. A withdrawal now belongs to the revision, stays open across epochs and can be requested in a later one.
12. **Withdrawal after failed discovery (medium, found before commit)** Corrected. A registry entry whose check failed could not be withdrawn, because no offer step existed.
13. **Replay cost (low)** Accepted. The review measured about 24 ms per read after 6,001 events. Workers must limit polling.
14. **One withdrawal per revision (low, third review)** Corrected. The database now enforces it with a unique index.
15. **Decoder error still reachable (low, third review)** Corrected. The new error no longer carries the decoder error, or the stored text, as its context.
16. **Slow download during withdrawal (accepted, third review)** A receive step that outlasts its lease is superseded when a withdrawal is claimed, and its bytes are not recorded.

**Scope** Trusted adapters supply approved pins in an isolated lab. No real connector uses this store yet.

### SEM6d · 2026-12-20

- Independent re-review passed after the stale purge issue was corrected.
- Purge now logs a `purge` record, advances the generation and preserves the enable flag.
- Disable clears the cache, succeeds after clock steps back and fails in-flight requests at the generation check.
- 465 semantic tests in 773 selected pass on Python 3.11 and 3.14 including failure controls.
- Clean backend run for SEM6d passed 5,799 tests with 23 skips.
- Documented limitations cover the managed host UID only, no secure erase, no distributed guarantee and possible upstream charges.

### SEM6c · 2026-12-20

- Added 62 new tests.
- 455 semantic tests pass.
- 763 selected tests pass on Python 3.11 and on Python 3.14.
- Clean SEM6c backend suite passed 5,698 with 23 skips on the tested SEM6b base.
- Both providers were exercised with an actual local signed OIDC token and JWKS.
- Both providers were exercised with local mTLS.
- Strict `confirm: true` handling now resolves the Pydantic `Literal[True]` ambiguity.
- A missing permission produces no outbound request.
- A wrong org produces no outbound request.
- No vendor access was used.

### DS1f.1 · 2026-12-20

- 91 tests pass, including 2 SIGKILL process deaths before and after commit. A kill before commit leaves zero rows. A kill after commit leaves one complete row set. Integrity and foreign key checks stay clean and staged blobs remain readable.
- An earlier flaky concurrency failure on Mac with Python 3.14 came from the sidecar check refusing a safe file as unsafe. The fix adds a separate lock file with exclusive init and a shared lock held across the whole transaction.
- 15 full repeats each on Python 3.11 and 3.14 passed, including 4 concurrent processes and 4 threads.
- These checks cover the database and file store. Domain outbox handling, worker process with real remote crash, PostgreSQL and full restore remain separate gates.

### SEM6b · 2026-12-20

#### Scope

Single-property HTTPS adapters for `eclass` and `iec_cdd`. Each lookup is org-scoped and authorised, with one GET per uncached identifier at a pinned release. IEC CDD goes through a site-managed gateway using `studio-iec-cdd-property/1`.

#### Risk

- DNS resolution may block past the deadline.
- The gateway contract is site-defined.
- Provider payload drift is caught by projection and validation.
- Response and exception tests check that credentials stay private.

#### Corrections

- Release mismatch, expired rights and malformed identifiers are refused before any GET and without charge.
- Invalid wire data is charged and never cached.
- Config and rights are rechecked after fetch and after store.
- Reconnects, compression, ranges and ambiguous framing are refused.

#### Evidence

- 61 new tests.
- Real local mTLS end to end for both providers, using only a test CA and loopback.
- Delayed handshake and slow body cases end in timeout.
- A cached lookup preserves the source digest and makes no additional GET.
- 393 semantic tests in 701 selected, run on Python 3.11 and 3.14.
- Clean backend run on Python 3.11 with 5,636 passed and 23 skipped.

#### Status

There is no actual live authoritative use yet and no route at this stage.

### DS1e · 2026-12-20

**Scope.** Signed buyer inspection receipts for P-402 over the EDC lab. This covers the probe container, the outbox and inbox ledgers, refusal codes and withdrawal preservation.

**High priority checks**

- Malformed-order init is refused with exit 3 and leaves no owned volume.
- Guard-cause injection now covers every probe command.
- The buyer signer is checked against the supplier key in DER and PEM forms.
- The ledger is verified after withdrawal for identical bytes, one row each and the delivery mark.

**Results**

- 4 real P-402 EDC lab runs (one-xml, one-json, five-xml, five-json) all passed with 29 true flags each.
- The offline historical consistency re-check passed 46 assertions across 4 distinct signer keys at recorded time.
- 564 tests passed on each of Python 3.11 and 3.14. These include actual guard-cause injection for every probe command.
- A real malformed-order init was refused with exit 3.
- 0 owned volumes were left after the runs.

**Limits.** Pins and controls are ephemeral and come from the same host. No independent external trust anchor is involved.

### SEM6a · 2026-12-20

**P1 · Init lock loss.** First-run database creation opened and closed `online.sqlite3` directly. Closing any descriptor on that file drops every POSIX record lock the process holds. A concurrent thread could then lose its sqlite lock and overspend the budget.

**Fix.** `_check` now creates a private temp file and hard-links it into place. It never opens the live database. All transactions also run under an exclusive `flock` on `.online.lock`. Sidecar files are re-verified after commit.

**Tests.** There are 48 new tests. 332 semantic tests passed within 640 selected on Python 3.11 and 3.14. Each version ran 5 additional paired subprocess and thread repeats with 20 threads and 10 processes against a cap of 5 each. No run exceeded the cap.

The full backend run passed 5,575 tests with 23 skips.

### DS1d · 2026-12-20

**Scope.** Buyer transfer and withdrawal over EDC HTTP pull on the four synthetic P-402 fixtures. Product sizes were 7982, 9484, 20476 and 22585 bytes. The final inspected aggregate is 4/4 matching original orders on macOS ARM64 and offline Linux amd64 with idta-smt 1.0.0.

**P1 findings.** The 7,982-byte package passed while the larger packages lacked a declared length and failed verification. The original error response also failed the no-store check.

**Fix.** The supplier explicitly declares the byte length. The receiver rejects conflicting framing, transformations or a length mismatch. Every denial is now checked against a 4096-byte response threshold. The body must equal `denied\n` as `text/plain` with `no-store` and `nosniff`. The token, proof, alternate token, ZIP header and leading product bytes must be absent.

**Withdrawal model.** Retirement publishes a tombstone under lock and then removes the delivery marker. The offer is withdrawn. The supplier transfer is terminated with one terminate POST. A repeated stop reports `TERMINATED` with `terminatedNow` false and no EDR present. Fresh proofs stay refused after termination and the DTR entry disappears. This evidence makes no claim of standalone token revocation or recall of bytes already delivered.

**Checks.** 413 pytest checks passed on each of Python 3.11 and 3.14. 18 Java checks passed.

**Status.** Passed locally. A signed receipt follows separately.

### SEM5b2 · 2026-12-20

Added the `iec_cdd` adapter for operator `.cdd.zip` archives with strict ZIP checks, a BIFF8 preflight and class and property projection with a loss report. The dialect is narrow and covers only layout notes from the pinned AASX Package Explorer parser and the xlrd cached formula limitation. This work has no IEC endorsement.

Evidence covers 51 new tests, 284 semantic tests and 592 selected tests passing on Python 3.11 and 3.14. Full local pytest counts are 5,527 passed and 23 skipped. CLI publish, activate and status verified 4 records. A formula archive was rejected and the previous release was retained.

**P1** The adapter has only been checked against a synthetic fixture. Real TSTM exports may use columns, encodings or formulas that cause rejection or silent field loss.

**Remedy** A licensed admin validates one authorized real export in a private environment, reviews the loss counts and records the outcome before any production activation.

### SEM5b1 · 2026-12-20

**P1 resolved.** The importer rejected the IEC TC3 example form `0112/2///61360_7#CAA000#001`. `normalize.py` and `prepare.py` now accept it. They also preserve the two-slash project spelling (`0112//2///61360_7#CBA031#001`), keep the version and treat the two spellings as independent identities. Separate test data covers both spellings with the same code. Coverage is 233 semantic tests within 541 targeted, on Python 3.11 and 3.14. A clean backend run passed 5,476 tests with 23 skips.

Live licensed validation remains open.

### SEM5a ECLASS GET imports · 2026-12-20

The adapter imports captured ECLASS JSON v1 single GET responses from an operator envelope into a private digest-bound release. Scope follows ECLASS_Download_JSON 1.4.2 and ECLASS_JSON 1.0.9, with the units link through 1.0.7 confirmed identical. The adapter makes no network calls and keeps no raw source copy.

**P1 resolved.** `backend/app/services/semantic/eclass_get.py` refuses to treat open suggestions as closed lists. It rejects unsupported class restrictions. The two-entry CLI example ran locally. A fresh backend run passed 5,448 tests and skipped 23 optional checks.

Verified limits

- 205 semantic checks within 513 targeted checks pass on Python 3.11 and on Python 3.14
- All tests use synthetic fixtures with fictional IRDIs
- Release mismatch, IEC CDD identifiers, foreign endpoints, duplicate IRDIs and unknown fields fail closed
- Publish failures leave the active release unchanged, and rollback restores earlier content

Risks

- Coverage is a narrow subset, so real responses may use fields the adapter rejects
- Behaviour against licensed production responses remains unverified
- Projection drops omitted fields, and the counters report how many without detail
- Capture correctness and licence compliance rest with the operator

### DS1c agreement · 2026-12-20

Both live runs passed. The lost ACK run surfaced an unknown outcome and reconciled to a single negotiation. The direct run finalized and replay matched its result. Each run recorded one POST to initiate the approved negotiation and one negotiation and one agreement on each side. The denied participant reached TERMINATED with zero agreements. A changed offer was refused. After withdrawal a fresh request terminated with no new agreement. The policy digest matched across both runs.

Each side read its own agreement independently by id and by negotiation. This evidence stops at agreement. Buyer inspection and transfer remain outstanding.

**P1 resolved** in `interop/dataspace/agreements.py` and its qualification script.

1. The initial gate failed because the verifier received agreement reads in swapped order. The call now passes each read by keyword binding. Both live runs passed after this change.
2. The ODRL policy `@id` is a UUIDv4 that changes with each serialization. The verifier checks its form and drops it from the result. The runner asserts its absence.

Verification used 294 checks on Python 3.11 and 294 checks on Python 3.14. The journal crash test terminated its child with `os._exit(9)` and recovery held.

This DS1c result assumes one operator in an isolated lab with exclusive journal ownership. It carries no external certification and no production approval.

### SEM4b private reads · 2026-12-20

SEM4b adds authenticated private lookup over releases published with the SEM4a CLI. The routes live in `backend/app/routers/private_semantic.py` and the lookup logic in `backend/app/services/semantic/private_service.py`. Body limits come from `backend/app/routers/semantic_body.py` and store checks from `backend/app/services/semantic/releases.py`.

**Resolved P1 cross-org exposure.** The org comes only from the validated `org` claim. Query parameters return 400. `X-Org` headers and `org` body fields are ignored or rejected. A release ID from another org returns 404 and is never echoed. `test_two_orgs_isolated_no_store`, `test_cross_org_controls_ignored` and `test_lookup_wrong_org_release_denied` cover this.

**Resolved P1 auth bypass.** The routes return 404 unless OIDC, semantic lookup and releases are all enabled and a root is set. A relative path yields 503. Missing `sub`, `exp` or `semantic:private:read` returns 403. Wrong issuer, audience, signature or expiry returns 401. `test_claim_failures`, `test_disabled_fails_closed` and `test_oidc_disabled_404` cover this.

**Resolved P2 history leakage.** Older releases are listed or pinned only with `semantic:private:history`. They are served with status `readonly`. `test_history_permission` and `test_lookup_exact_pin_requires_history` cover this.

**Resolved P2 data and error leakage.** Errors are generic, logs stay clean and responses carry `no-store, private` with `Vary: Authorization`. SQLite opens with `mode=ro&immutable=1` after digest, count and FTS checks. Malformed details are dropped, and deprecated entries are left out of suggestions. `test_failed_lookup_logs_clean`, `test_lookup_auth_no_echo`, `test_lookup_invalid_requests` and `test_class_properties_exclude_deprecated` cover this.

**Evidence.** `backend/tests/semantic/test_private_auth.py` uses real RS256 tokens with a pinned JWKS and no network. 192 semantic tests pass on Python 3.11 and on Python 3.14, as part of 500 targeted tests per version. A fresh checkout of the backend with the six SEM4b changes passed 5,435 tests and skipped 23 optional cases on Python 3.11.

**Open.** No authoritative ECLASS or IEC CDD release has been loaded. No external IDP has been tested. All tokens are signed locally.

### DS1b restricted offer · 2026-12-20

**P1 resolved.** In the first live EDC 0.18.2 test the denied participant wrongly saw the offer. The USE action had no binding, so EDC removed the permission and left an open policy. The fix binds USE and the custom `urn:studio:recipient` operand to the catalog, negotiation and transfer scopes. A pre-validator checks the exact policy before EDC filters it and confirms the buyer identity.

Competing data plane controllers first produced no distributions and then produced both PUSH and PULL. The runtime now uses only embedded signalling v1 and excludes the two conflicting v2 modules. `PullRegistration` replaces the default registration and advertises HttpData-PULL alone. The build pins 233 jars. The supplier public endpoint remains custom.

Files are `offers.py`, `qualify_offers.py`, `LabExtension.java`, `PullRegistration.java` and `transport.py`.

151 pytest checks passed on each of Python 3.11 and 3.14 and 18 Java checks passed. These counts cover the targeted checks for this stage and make no full suite claim. Agreement and byte transfer are still open.

### Private dictionary releases · 2026-12-20

**P1 · Resolved** Local dictionary changes could replace a source without a recorded rollback point. The SEM4a operator CLI publishes vetted local files into a private release store and supports activation and rollback. 157 semantic checks pass on Python 3.11 and on Python 3.14. Synthetic tests cover both the ECLASS and IEC CDD dictionaries. They exercise publish, list, activate, rollback, tamper detection and rejections that do not leak paths or licence text. A real CLI run with the fictional CSV example rolls back to the earlier version and reports status `ready`. No live ECLASS or IEC CDD releases were published or tested.

### DS1a storage and discovery

DS1a passed in strict rerun `ds1a-storage-3` (product and revision `2ff98749…0f4`, order `4d827d55…04da`). Images are identified by exact digest only. After a lost acknowledgement, no later store uploaded again and every read-back was byte-exact. Raw exact records were 36 against 37 restored exact records, with both changed file paths on the nameplate. Both moved files matched as bare UUIDs, and all 3 anonymous volumes were removed. Strict read-back first failed and passed only after the discovery projection deliberately excluded missing administration and labels and descriptions. The BUYER header is a lab test value. It provides no independent evidence of participant authentication. 139 tests passed on each of Python 3.11 and 3.14, and 14 fresh BaSyx tests passed on the old default.

### Project dictionary lookup · 2026-12-20

**P1 · Resolved** The semantic router imported Studio directly. The application now supplies a file reader through the existing Studio router. All 417 semantic and dependency checks passed on Python 3.14. The Python 3.11 backend suite passed 5,352 checks with 23 skips. The project index is local and per request with exact-ID matching only. Its provenance is marked unverified. The 109 semantic tests pass on Python 3.11 and on Python 3.14. The P-402 fixture yields 130 concepts (54 ECLASS, 32 IEC CDD, 44 other) with matching digests across the JSON and XML variants. The two cited IDs are distinct and exact. This evidence makes no production or readiness claim.

### Local connector qualification · 2026-12-20

**P1 · interop/dataspace.** The DS0 local gate passed. Buyer and denied each authenticated and received the supplier’s empty catalogue. Unauthenticated and foreign-key requests to private APIs were refused. 238 jars matched SHA-256 pins and 18 Java checks passed. This is local operator engineering evidence only. It shows no partner interoperability, production DCP behaviour or certification. It grants no access, rollout or publication authority. Do not cite it as TRL, onboarding or ecosystem readiness.

### Dictionary source isolation · 2026-12-20

**P1** Missing sources in `backend/app/services/semantic/service.py` previously selected sample data. The two misleading samples have been removed. Only an explicit development provider can resolve fictional examples. Direct JSON, CSV and SQLite read UTF-8 data with shared validation. Each language map contributes text values to the search index. Regression coverage includes identifier collisions, absent and malformed sources, punctuation, and the risk of returning “Torque” for a real manufacturer identifier. All 60 semantic tests passed on Python 3.11 and 3.14. Six API tests passed with demo mode off and again with it on.

### Dictionary index repair · 2026-12-20

**P1** Reproduced the `T.preferred_name` error during the FTS5 rebuild and verified 32 semantic tests passing on Python 3.11 and 3.14. Direct offline CSV handling outside this index and replacing misleading samples are separate next changes.

Fixed the external-content columns in `backend/scripts/semantic_import.py`. Literal terms and IRDIs now work in `sqlite_provider.py`. Replacement preserves existing user, group and read/write permissions on POSIX. New indexes are private to the importer by default. Run the import as the service user or explicitly grant the service access. The full backend run passed 5,257 tests with 23 skips.

### Receiver verification · 2026-12-20

**P1** The modified AASX Server returned all 17,967 records unchanged across 295 local SQLite imports. These included 200 distinct binaries and 22 attachment comparisons. All rebuilt packages matched the original bytes. Standalone idta-smt 1.0.0 offline inspections matched on macOS and on disconnected Linux. BaSyx Java reached 151/151 exact after checked recovery, including 89 before recovery. The backend suite passed 5,235 tests with 23 skipped on Python 3.11. Studio passed 1,937 on Python 3.14.

**P2** Both receiver paths cross-check 130 P-402 concept descriptions and two selected IRDIs, including reference types. No live dictionary service or partner system took part. These results therefore show local consistency only and make no claim about external resolution or partner acceptance. See `interop/aasx-server/qualify_corpus.py` and [the qualification evidence](docs/planning/09-qualification-evidence.md).

### Missing submodel kind · 2026-12-20

**P1** Prior code filled a missing kind with Template, the first enum member. A new checked parser preserves absence, explicit Template and Instance. On a local isolated AASX Server derivative with fresh SQLite startup and read only GET, HTTP regression on 3.11 and 3.14 confirmed the fix. A separate SQLite snapshot integrity check confirmed one NULL and both exact unquoted enum values. All 220/220 header fields across 28 pump and battery submodels were exact.

### Entity identifiers · 2026-12-20

**P1** The SQLite receiver turned an omitted globalAssetId into an empty string in 56 entities over 12 of 144 guide packages from the explicit BaSyx writer, with 8 more failures among 50 distinct default exports. EntityType is now stored separately from the optional ID. In a local isolated AASX Server derivative with fresh SQLite startup and read-only GET, all six affected guides pass in JSON and XML with both writer profiles. Real checks cover a specific ID without global ID and nested entities on 3.11 and 3.14.

### Optional child arrays on read-back · 2026-12-20

**P1** In a local isolated AASX Server derivative with fresh SQLite startup and read-only GET, 4 packages gained synthetic empty arrays. After the fix, absent optional arrays remain omitted after tree building. The real regression covers submodel, collection, list, entity, annotation and operation. JSON and XML across both pump variants and Loopline returned 744 of 744 records unchanged with 18 attachment checks. All six packages rebuilt byte-for-byte without receiver-specific adjustments. The offline buyer passed on macOS and disconnected Linux for all seven orders, including Loopline’s separate 3.0 request. The wider guide checks still identified entities with extra empty global asset identifiers.

### SQLite import order · 2026-12-20

**P1** In a local isolated AASX Server derivative, equal timestamps had let mixed children change order. A new import ordinal now preserves sibling order separately from list paths. The direct regression failed before the fix and passed three fresh SQLite launches with read only GET across Python 3.11 and 3.14. Two standard pump products rebuilt byte-for-byte, but four larger products were rejected because omitted collections became empty.

### Submodel reference fidelity · 2026-12-20

**P1** A prior test converted a ModelReference to a generic reference. A new SQLite column now stores the complete top-level reference, checked against the lookup key. It needs a fresh database, with no migration and no other providers covered. Checks on a local isolated AASX Server derivative used fresh SQLite startup and read-only GET. Four dedicated cases covered omitted, external, multi-key and concept description with supplemental IDs. All 220/220 header fields across 28 submodels from six pump and battery JSON/XML imports were exact.

### Element reference fidelity · 2026-12-20

**P1** The isolated AASX Server derivative showed 44 changes in Property semanticId type and key across six pump and battery JSON and XML packages. The fix stores the full semantic reference as metadata beside the lookup key and rejects mismatches. Verification used fresh SQLite startup and read-only GET. All 660 elements matched exact semanticId and supplementalSemanticIds, including absence. Five extra reference cases passed on Python 3.11 and 3.14, including distinct key types with an identical identifier and a multi-key nested reference.

### Optional File and Blob fields · 2026-12-20

**P1** The previous expanded P402 GET fabricated empty fields twice per encoding, and Blob lost bytes through ASCII. The fix stores the actual optional media and Base64 payload in separate fields, so omitted File and Blob value and contentType stay independent. Verification ran on a local isolated AASX Server derivative with fresh SQLite startup and read only GET. This is model field evidence only.

### SQLite translations · 2026-12-20

**P1** In a local isolated AASX Server derivative with fresh SQLite startup and read-only GET, 26 of 68 MultiLanguageProperty values differed across six pump and battery JSON and XML packages. A missing value produced an invented empty-language entry, and empty translations were dropped. 05-translations now stores every real translation and reads them in insertion ID order. All 68 values and valueIds now match. The 5 extra cases cover whitespace, ordered Arabic, Chinese, accents and missing versus empty text. Ordering is only proven empirically on the pinned profile.

### SQLite property precision · 2026-12-20

**P1** Evidence comes only from a local demo AASX Receiver with SQLite startup. The prior 16-case input failed at import. After the patch, all 16 cases passed, and 388 properties across six JSON/XML package imports matched value, valueType and valueId exactly. These imports included expanded P402 and Loopline. A separate SQLite snapshot confirmed distinct empty and missing values and exact number and date strings alongside the typed query columns. Earlier databases require a fresh import.

### SQLite range precision · 2026-12-20

**P1** Range elements in 02060@1.0.2 caused the original server to return 400 for the submodel in both encodings. `interop/aasx-server/patches/03-range-values.patch` stores each Range bound as its original lexical SValue and rebuilds min and max from those values on read. Both encodings returned 42/42 IDs after the fix. We verified all 492 ranges in 34 packages and 11 boundary cases. A separate SQLite snapshot passed its integrity check and held both exact timestamps in the value table. Whole-model output still differs from the source, so the fix is verified only locally.

### SQLite list fields · 2026-12-20

**P1** RX5b verified. Patch `interop/aasx-server/patches/02-list-presence.patch` passes admin regression and preserves explicit true and false `orderRelevant` plus absent `valueTypeListElement` in local AASX Server SQLite profile. All 304 exact comparisons match across 76 lists, 6 packages, JSON and XML. Earlier reads supplied defaults of `true` or `xs:anyURI`. Other submodel differences remain.

### SQLite administration · 2026-12-20

**P1** The lab uses a fresh SQLite receiver database. Omitted administration and an explicitly present empty `{}` remain distinct. The value `[]` serves as an internal reserved marker in `AEmbeddedDataSpecifications` only for present empty administration, since embedded data specification lists require at least one entry. When all administration fields are SQL `NULL`, administration is absent and other fields stay untouched. Creator-only administration is preserved on submodel import. Validation covered a dedicated 37-record control, including `{}` and creator-only cases. The old database is not reusable. Measurements for P-402 standard and extended and for Loopline cover both formats.

The importer and API reconstruction changes live in `interop/aasx-server/patches/01-administration.patch`. We checked all 744 returned records in six fresh imports after removing the source packages from the containers.

### SQLite provider for the isolated receiver · 2026-12-20

**P1** In this local derivative only, stock NuGet restore flagged [GHSA-2m69-gcr7-jv3q](https://github.com/advisories/GHSA-2m69-gcr7-jv3q) for SQLitePCLRaw.lib.e_sqlite3 2.1.10. We replaced both Linux arm64 and x64 native libraries with those from [SourceGear.sqlite3 3.55.0](https://www.nuget.org/packages/SourceGear.sqlite3/3.55.0). The builder checks both SHA-256 digests. The process reported 3.55.0 on all three launches. The stock deps manifest and inactive runtime files remain in the base. This change makes no wider security claims.

Docker labels the stock image `linux/arm64`. Its .NET process reported `linux-x64` and mapped the x64 library under emulation. The original process selected system SQLite 3.45.1. The derivative explicitly selects the embedded provider. Only x64 has runtime evidence, and this lab requires x64 emulation on ARM hosts.

### AASX Server JSON save · 2026-12-20

**P1** RX4a fixes how the local derivative writes AAS files. Earlier builds emitted internal serializer `$id` references on save, which produced malformed AAS JSON. Saves now go through the native AAS serializer instead. Any file written by an earlier build should be re-exported from the original reviewed input. Never repair such files by only stripping the `$id` references.

The .NET tests in `interop/aasx-server/Program.cs` compared all fields in 75 saved JSON models, checked both standard pump SVGs and the MIME types of new JSON and XML parts, and confirmed rejection of the old malformed output.

### AASX Server JSON loader · 2026-12-20

**P1** Rebuilt library for local derivative on Linux x64 under emulation at `interop/aasx-server`. Fixed JSON load into SQLite. Stock JSON fails with 37×404 and does not open. Fixed JSON loads in derivative. Stock XML control returns data identical to fixed JSON.

GET by correct ID 37/37, 136/136 and 199/199 for standard, five-guide P402 and Loopline. Tested attachments 2/2 standard and 4/4 Loopline. Raw exact 35/37, 35/136 and 14/199. Five build tests passed on 3.11 and 3.14. C# direct and indirect passed for both file encodings, thumbnail and malformed JSON.

Extended attachments still return invalid media. Unchanged no-db GET always returns 500. RX5 to address model fidelity.

### Local receiver output · 2026-12-20

**P2** `backend/scripts/studio_readback.py` now writes through `NamedTemporaryFile` and performs an atomic hard link that refuses existing destinations. The error message excludes the exception text. Three new failure cases cover temporary file creation errors, memory exhaustion and integer overflow. Each case exits with status 2 and leaves no partial output on disk.

### Local BaSyx receiver qualification · 2026-12-20

**Priority P1**

The isolated command-line run recovered 151 synthetic order and package combinations from a local BaSyx Java receiver and checked each against its original buyer terms. Every rebuilt file matched the reviewed bytes. Raw and restored counts are reported separately. The [opt-in suite](backend/tests/qualify_basyx.py) passed a separate 22-case selection including both negative controls. The buyer wheel verified all 151 cases on macOS and disconnected Linux.

**Caveat** These results cover synthetic fixtures on a local receiver only. They do not measure external servers, do not show identical raw output and do not establish general interoperability.

### P-402 qualifier recovery · 2026-12-20

**P1** · [backend/scripts/studio_readback.py](backend/scripts/studio_readback.py)

The expanded five-guide pump uses a new synthetic product reviewed with the original nameplate and four extra guides with 3 attachments and 20 default fields. Raw counts were 134/136 for JSON and 132/136 for XML. Restored counts reached 136/136 in both formats. The standard P-402 single model restored 37/37 in both formats.

### BaSyx Java internal hyphens · 2026-12-20

**P1** · [backend/scripts/studio_readback.py](backend/scripts/studio_readback.py)

- Preserve unambiguous element paths and list indices.
- Reject raw dots, brackets, slashes and trailing hyphens.
- JSON and XML for 02062@1.0 each returned 94/94 exact records and passed offline buyer inspection. The focused suites passed 462 cases each on Python 3.11 and 3.14.

### BaSyx Java large guides · 2026-12-20

**P1** · [backend/scripts/studio_interop.py](backend/scripts/studio_interop.py) accepts three previously refused guides, 02017 1.1.2, 02017 1.2.2 and 02050 1.0.1. The measured maximum was 4,452,856 path characters. All 14 boundary and guide tests passed. The live run recorded 6 passes. All six packages also passed offline inspection against their original requirements. The focused suites passed 432 cases on each of Python 3.11 and 3.14.

### BaSyx Java XML entity statements · 2026-12-20

**P1** [backend/scripts/studio_readback.py](backend/scripts/studio_readback.py) restores XML entity statements during readback. Entity identities are preserved. Each statement needs a unique idShort, and only named statements are restored. Changed values still fail.

Focused tests passed 337 on Python 3.11 and 373 on 3.14. Real packages passed 6/6 for 02011@1.0.3, 02021@1.0.3 and 02037-1@1.0. Each XML response differed in one record. All recovered packages matched the original bytes and passed offline buyer inspection.

### BaSyx Java XML read-back · 2026-12-20

**P1** · [`backend/scripts/studio_readback.py`](backend/scripts/studio_readback.py)

- The XML read-back passed with 7 aligned named groups and 4 attachments moved and verified.
- XML matched 193 of 199 records raw and restored all 199.
- JSON matched 196 of 199 records raw and restored all 199.
- The rebuilt XML SHA-256 equals the reference digest `a21d9701…e8fa`.
- The independent buyer CLI produced 3 matches.
- The script refused all 3 unprofiled negative cases.

### BaSyx Java attachment recovery · 2026-12-20

Priority P1. [backend/scripts/studio_readback.py](backend/scripts/studio_readback.py) uses GET requests to reconstruct a reviewed AASX from loopback BaSyx Java receivers. Scope covers attachment recovery for Loopline JSON and XML buyer orders. No uploads, writes to receivers or non-loopback addresses are in scope. Evidence includes 43 focused tests. Both Loopline JSON buyer orders succeeded with all four attachments verified, 199/199 records restored and 196/199 matching raw. XML files were retrieved and 193/199 matched exactly, so no output was written and XML moves to the next stage. All original unprofiled negative controls were refused. Output is written once the rebuilt package matches the reference byte for byte.

### BaSyx Java list order · 2026-12-20

**P1.** Covers the writer [profile](backend/app/services/studio/writer_profiles.py) and Studio [review](frontend/src/studio/Review.tsx). Results were confirmed against a fresh isolated BaSyx Java instance pinned to `eclipsebasyx/aas-environment@sha256:8b4dcb8a5d1652185fb230a052a5cacd4eea58e4c79ab145e21352afe89f00b3`.

- Comparing Loopline original and opted-in output cut false list default diagnostics from 15 to 0 in both JSON and XML.
- Opted-in exact matches reached 196 of 199 records in JSON and 193 of 199 in XML. Remaining raw differences are 4 file locations and XML named child positions.
- Six live controls across 02046, 02099-1 and 02102 in JSON and XML returned the intended flags with zero diagnostics.
- 144 separate synthetic guide outputs passed the Python reader.
- Local `pytest backend/tests` reported 5097 passed and 23 skipped before the extra guide negative tests were added. Vitest reported 2079 passed and 1 skipped.
- Chromium Supplier Studio reported 133 passed plus 44 overlapping Compose checks.
- Nothing was published externally.
- The final 45 writer and delivery checks passed on Python 3.11 and 3.14. Repeating all three exports reproduced the exact AASX bytes. The earlier offline verifier accepted all six product and ZIP inputs.

### Offline buyer inspection · 2026-12-20

**P1 · Shared receipt checks.** The [private wheel](pyproject.toml) maps
the existing Studio sources into `idta_smt`. The [file API](backend/app/services/studio/verifier.py)
bounds reads. [ZIP reading](backend/app/services/studio/received.py) is
separate from supplier delivery. The earlier imports still work. A test
checks the shipped Python modules against the command's import graph.
The measured verdict excludes clock and scope text. An explicit registry
can narrow the pinned guides, and a missing independent reader fails a
required check. An optional reader failure remains a visible warning.
Reader findings count toward the 150-item cap.

**Verification.** The [installed comparison](backend/scripts/check_installed_verifier.py)
matched nine ZIPs and their nine bare products with the HTTP endpoint,
apart from the timestamp, under Python 3.11 and 3.14. Six examples were
retained from the assessment and three came from the battery fixture.
Changed orders failed. Orders requiring conflicting original definitions
were refused. A separate environment without BaSyx exercised both buyer
policies. Thirty additional cases per interpreter covered v1 and v2
orders, XML, JSON, both AASX encodings, ZIPs and invalid inputs.
The [installation guide](docs/reference/offline-inspection.md) describes
the private distribution and limits.

**Distribution.** Two local builds produced identical wheel and source
archive hashes. A Python 3.11 installation from a local wheelhouse passed
on Apple Silicon macOS and Linux AMD64. The Linux container had networking
disabled. The frozen macOS validator independently matched all three Loopline
receipt reports apart from time. All 110 packaged source and resource files
matched the checkout.
The tests establish local receipt behavior. They do not authenticate the
supplier or establish acceptance by an external buyer.

### Signed release pipeline · 2026-12-20

**P1 · Local verification passed.** The
[release workflow](.github/workflows/release.yml) builds by digest. The
[guard](.github/scripts/release_guard.py) checks the upstream protected tag,
commit on main, version, notes and remote state. Both target digests must
match the signed download. Retries reuse identical digests and refuse
conflicts. The [recipient](.github/scripts/verify_release.py) verifies the
complete file set, both signatures, source revision and the evidence
inside each signed image. All external workflow actions have commit pins.

**Verification.** All 45 release tests passed, including annotated tags,
drafts, network errors, partial retries, missing files and changed evidence.
Two Linux AMD64 rehearsal builds used a private registry, BuildKit 0.34.2,
Cosign 3.1.6 test keys and Crane 0.22.1. One pushed by digest through a
separate container builder. A fresh copy of the eight assets verified
with the local test key. Wrong keys, changed bytes, missing files, swapped
inventories and a different source failed. The production verifier refused
the offline signature. A public Sigstore bundle verified only with the
expected identity and issuer, and failed with an unrelated workflow SHA.
Starting the baseline, a temporary candidate and the baseline again by
digest restored both the health version and frontend JavaScript hash.

**P1 · Production evidence outstanding.** GitHub event and release lookups
were simulated in the rehearsal. Repository settings on the review date
reported no rulesets and disabled release immutability. Follow the
[maintainer and rollback checks](docs/reference/releasing.md) before the
first release. A real protected candidate tag, GitHub OIDC identity, GHCR
access from another account and a site recovery exercise remain open.
No tag was pushed and no release was created.

### Eight-guide battery delivery · 2026-12-20

**P1 · Covered for the fictional example.** The seven battery guides
and passport metadata now travel together under a separately retained
[order with 18 field rules](backend/tests/fixtures/battery/buyer.request.json).
The fixture selects two conflicting definitions by guide and hash. It
keeps the warnings for the two excluded definitions. An order requiring
all originals still fails. The [example instructions](backend/tests/fixtures/battery/README.md)
describe the limits and the four local attachments.

**Verification.** All 36 battery tests passed. They read the physical XML
or JSON, compare hashes for the four files and reopen the ZIP, then check
the original terms independently. Controls cover every missing guide and
attachment, invalid pins, incompatible originals, a stale review, a changed
serial and a changed order. Buyer inspection also detected missing or
invalid media and a changed serial after the sender recalculated the product
and attachment records. Reversing guide order with the same definition
choices retained all 190 descriptions and all 18 passing rules. This checks
the specified terms and file integrity. The test makes no claim about
signatures or business acceptance.

**Reader scope.** BaSyx 2.1 read AAS 3.1 JSON and XML and 3.0 JSON.
The required 3.0 XML read remained blocked. CI regenerates the examples
and runs `aas-test-engines` against the 3.0 JSON package. In a separate
diagnostic run version 1.0.3 accepted the JSON with warnings and rejected
the 3.1 XML namespace. The browser downloaded both successful and blocked
reports using the same ZIP.

### Guide identity and buyer issuance · 2026-12-20

**P1 · Resolved for the pinned guides.** The same semantic reference is used
for general Carbon Footprint and battery Part 3. The general validator
demanded a field the battery guide does not contain. The parser and PDF
service now use `backend/app/services/template_profiles.py` to look up
the original AASX in the release catalogue. The two handover guides are
also distinguished. Identical 02023 archives retain both release labels.
The explicit PCF API keeps its 02023 rules even when the submitted schema
claims to be Part 3. Unknown carbon archives retain the legacy checks.

**P1 · Resolved for new requests.** The designer now submits a new order
to `/requirements/issue`. The server verifies all pins and rules and rejects
AAS 3.0 XML in AASX when the order requires this independent reader.
`/requirements/validate` and file import still accept existing orders.
The original reader requirement continues to block delivery on failure.
See [API contracts](docs/reference/api-endpoints.md#author-a-buyer-request)
and [profile selection](docs/features/pcf-calculator.md).

**Verification.** All 17 published and deprecated releases across the four
guide numbers returned the correct identity from the pinned mirror.
All seven published carbon releases produced AASX, JSON and PDF exports.
Removing PublicationDate from 02023 or either required battery-specific
field from Part 3 yielded HTTP 422 on export and form conformance checks.
Only six decisions changed in the 317-case migration audit. Both Part 3
transitions passed for required, populated and repeated inputs. All 16
target, format and reader combinations were exercised in the designer
and API tests. The PDF report also loads outside the backend directory.

### Classic draft migration · 2026-12-20

**P1 · Resolved for the checked paths.** Scalar rows were written below an
extra field and nested rows could lose their indices. Empty collections
and Range rows could disappear. The form projection now keeps named
children and ordered rows separate. It reports every submitted node and
holds changed meanings, shapes and unresolved attachments for review.
The API withholds `migrated_form_data` on all blocked previews, including
requests from older tabs without a source fingerprint.

**P1 · Resolved for explicit release changes.** The previous wrapper reset
the draft against the old schema. The editor now checks source and target
bytes, verifies an AASX export, saves both revisions and switches schema
and data together. A storage failure, a closed wizard or a changed draft
prevents the switch. See the [operator instructions](docs/features/template-ops.md#form-data-migration)
for local retention and restore.

**Verification.** `backend/scripts/audit_draft_migrations.py` exercised
151 consecutive pairs in both required and populated profiles plus 15
multi-row battery and passport cases. The local mirror matched the catalogue
at `e629f8ecfa05253b0e3b3e9aa1e2307404855bdd`. Of the 317 requests, 91
were eligible for application and reopened without a detected value
difference. Another 222 required review and four received a structured
422 for unreadable input. The migration and re-export probes had zero
server errors. A separate path comparison found zero changed values
reported as mapped. These results describe synthetic drafts at this change.
The two Part 3 examples still require a validation profile correction.
The Chromium scenarios cover two declaration IDs, retained versions,
restoration after reload, stale packages and cancellation. Five browser tests
passed three times in isolation. The backend suite passed 4,970 tests with
23 skipped. The frontend passed 2,053 with one skipped. Ruff, configured
mypy, ESLint, TypeScript, Vite and strict documentation builds passed.

### Kubernetes dataspace integration · 2026-12-20

**P1 · Resolved for the sandbox.** Enabling the component changed all four
editor Deployment and Service selectors. Existing deployments could reject
the update while Services lost their endpoints. Component labels now stay
on component resources. Existing installations with the former selectors
still need the [migration procedure](docs/features/dataspace-publishing.md#overlay-compatibility-and-recovery).

**P1 · Resolved.** A worker with no queue filter read the default, PDF and
dataspace queues. It also read a test file under the editor's settings
directory. The worker now subscribes only to `dataspace` and mounts its own
subdirectory after API readiness. It receives the same EDC management URL
as the API so the endpoint-scoped key works on prefixed Services. The
scheduler omits PDF cleanup when Magic Import is disabled.

**P2 · Resolved for the sandbox.** A Redis failure could fail both worker
probes and interrupt in-flight work. Only readiness uses a broker ping now.
The worker runs in the foreground and container restarts follow process
exit. Upgrade instructions keep workers and Beat stopped until the API
rollout and saved switch verification finish.

**P2 · Resolved.** A bare Redis ping returned exit status zero during a slow
append-only recovery even though the reply said `LOADING`. Readiness now
uses `redis-cli -e ping` and liveness stays independent. A local Redis 7
reload rejected readiness until all 400 synthetic keys were available.

**P2 · Resolved.** The old address check accepted a misspelled Service,
a wrong namespace and an unserved port. The checker now rejects each one,
checks required references including `envFrom`, and redacts Secret-derived
diagnostics. The existing overlay prefixes and host name references remain.
The registry and connector now use the expected database roles, startup
dependencies and probes. PostgreSQL logged failed column conversions when
Hibernate attempted to rewrite the registry's Liquibase schema. The
Kubernetes component lets Liquibase own the DTR schema.

**P2 · Resolved.** The new component supplies a management key to the API.
The existing catalog path paired that key with a saved URL, then called
the real Tractus-X client with obsolete arguments and failed before sending
a request. The client now uses the configured management base and shares
the health check’s endpoint and key checks. Only operator-approved provider
addresses can start catalog or negotiation traffic. The default list is
empty. HTTP transport tests cover key scope, rotation, refused redirects,
malformed response bodies, negotiation persistence and closure of client
sessions. The client no longer logs full provider URLs for these operations.

**P2 · Resolved.** A malformed or late EDC status reply could replace a
valid agreement. The service validates the state, agreement ID and any
returned negotiation ID before writing a separate copy. A revision check
keeps newer records intact. Failed writes leave the previous result visible.
Catalog readers validate the dataset list once and reject unusable offers
instead of generating IDs or omitting records. The regression tests use
a mock HTTP transport and read saved negotiations from a temporary store.

**Evidence.** The workflow helper tests cover addresses and redaction.
`.github/scripts/verify_kubernetes_component.py` checks the actual base and both
overlays with the sandbox off and on. The Celery routing test covers both
Magic Import settings. With the local stock images, direct DTR create, update
and delete returned 201, 204 and 204. Separate reads returned 200, 200
and 404. The EDC asset query returned 401 without its key and 200 with it.
During a broker outage three original sandbox withdrawals survived restart
and completed before deletion.

**Limits.** Those service checks used Docker with rendered development
settings and disposable volumes. The DTR test used a synthetic descriptor
and an explicit tenant. The editor's sandbox does not write to the DTR.
Static checks do not prove cluster network enforcement, multi-node storage
semantics, authenticated exchange or safe migration of existing installations.

### Dataspace withdrawal and retries · 2026-12-20

**P1 · Resolved.** In `backend/app/routers/dataspace.py`, disconnect deleted
records immediately after dispatch. A late worker found no publication.
An unreachable broker also left nothing to retry. The API now keeps a
disconnecting connection until every withdrawal is confirmed. Only the
explicit local force option bypasses withdrawal. A failed cleanup keeps
the parent available. When the broker refuses a retry, the API counts
previously accepted withdrawals that can still finish as pending. The
browser can keep checking them without another submission.

**P1 · Resolved.** Requests and workers could overwrite a later operation
or report unsupported remote work as complete. The storage and task code in
`backend/app/services/dataspace/` checks operation IDs and revisions, uses
shared file locks and rejects placeholder providers. Authenticated users
need a matching owner. Current jobs disabled before execution record a
retryable failure without contacting the provider.

**P1 · Resolved.** An EDC health probe could send the deployment key to an
old URL after an endpoint change. Both modes now check the configured base
before any request with that key. The wizard also isolates the next
connection from an earlier cancellation, including late delete responses.

**P2 · Resolved.** Authentication can resume on redelivery only for the
same saved operation ID. A disabled worker records a retryable failure.
Policy dates now survive JSON storage, broker refusal, retry and worker
completion. The publications list applies owner and query filters before
limiting results and preserves forbidden responses. The task import guard
retains only the router syntax tree after collecting imports.

**P2 · Resolved.** The connector discarded failed submissions, including a
refusal with HTTP 200. The hooks in `frontend/src/components/DataspaceConnector/`
track the saved connection, check queue acceptance separately from status
and offer retries. Request and confirmation have distinct audit events.

**Evidence.** `backend/tests/dataspace/test_withdrawal.py` exercises the HTTP
routes, persisted records and task bodies, including rollback, a second
process, a disabled worker and incomplete storage. The connector tests cover
saved state, refusal, cancellation and pending, failed and confirmed jobs.
A local Chromium session with a real API, Redis and Celery kept one job
over a reload with the worker offline. Starting the worker allowed the
client to finish the disconnect. The registration was a synthetic sandbox
example. The HTTP 200 refusal in the browser was injected. No partner
exchange or multi-node filesystem has been verified.

**Follow-up review.** On the first local candidate, the following failures
were reproduced and covered with regression tests.

- **P1 · Resolved.** Directory enumeration could hide a permissions error.
  `connection_manager.py` now propagates failed scans, removes transfer records
  before the parent and preserves the parent if cleanup fails. Transfer,
  negotiation and audit detail handlers check ownership of the parent.
- **P1 · Resolved.** An AAS extension probe could redirect an API key.
  `health.py` accepts direct 2xx replies. Both management and extension tests
  exercise redirects. The optional Compose services bind to loopback by
  default. `.github/scripts/test_dataspace_compose.py` renders defaults and
  an explicit management binding without starting services.
- **P1 · Resolved.** A slow probe or lock wait could block unrelated API
  requests. Both routes run synchronous health probes in threads. Long
  storage operations and rollback run off the event loop. Tests issue
  concurrent requests while the other operation is still waiting.
- **P1 · Resolved.** A refused PUT could return the old published status.
  The response now reports the submission separately. The TypeScript
  client rejects a refused update even on HTTP 200. Tests cover refusal
  followed by retry and check that only the second payload is saved.
  A refused transfer start or termination now returns HTTP 503 and a failed
  audit event. Tests check that a refused stop preserves the prior state.
- **P2 · Resolved.** The Kubernetes address checker decodes Secret data
  before checking references. Tests cover encoded and literal values,
  precedence and redaction. Task tests resolve aliases and check dispatch
  ownership, arguments and awaiting without counting syntax occurrences.

**Second follow-up review.** Each case has a regression test.

- **P1 · Resolved.** A negotiation could start while disconnecting and a
  late response could recreate a deleted record. The API now serializes
  negotiation initiation with disconnect. The store verifies the parent
  under lock and refuses to restore deleted children on refresh.
- **P1 · Resolved.** Scrubbing old credentials could stall the event loop.
  Reads that may perform a locked migration run in a thread or inside an
  asynchronously acquired transaction. The list and detail tests hold the
  lock, make an unrelated request and verify a concurrent edit survives.
- **P1 · Resolved.** Onboarding could report success before a health probe
  ended, or leave the wizard busy after a refusal or degraded result.
  The API reports queue acceptance and the worker checks the attempt ID.
  UI tests exercise retry with the saved ID, reload, cancellation and
  success callbacks. The Docker job also checks loopback bindings when
  Compose changes without workflow changes.

**Final verification findings.**

- **P1 · Resolved.** A transport error could quote a malformed API key
  in a health response. Health probes and worker results now use safe
  messages. New state files and atomic replacements use private permissions.
  Tests verify response, log, persisted error and file mode behavior.
- **P1 · Resolved.** A late health result could overwrite newer onboarding.
  Both scheduled and targeted probes check revisions and skip active jobs.
  The panel resumes polling the saved ID after reload. Lifecycle and
  withdrawal tests share an isolated store and HTTP client.
- **P2 · Resolved.** Disconnect polls now count registrations one at a time.
  They retain the locked, complete check, with no form collection or sort.
  The scan still reads the full directory. Large shared stores need a
  representative filesystem benchmark.
- **P2 · Resolved.** Missing command and argument variables now fail the
  rendered manifest check. In the local Compose profile, Mnestix listened
  on IPv4 while BusyBox tried IPv6 for localhost. Its probe now uses the
  IPv4 loopback address. The Java bridge uses Spring's JSON mapper for
  the BaSyx scalar body. HTTP tests include Unicode and control characters.

- **P1 · Resolved.** A refused edit could restore a pending publication
  while the first submission also failed. The POST handler now reserves
  the publication lock before exposing the new row. The regression test
  overlaps two refusals and then completes a retry.
- **P1 · Resolved.** An empty audit filter could expose other connections.
  The API rejects it and applies the owner's scope before counting or paging.
- **P2 · Resolved.** A delayed sandbox transfer task could reverse a terminal
  result. Start and stop now share a record lock, preserve the first result
  and avoid duplicate terminal audit events.

- **P1 · Resolved.** A dataspace startup could consume stored Magic Import
  work from the default Celery queue. The API and Beat now route each family
  to a dedicated queue. Each Compose worker subscribes to its queue only.
  The dataspace worker mounts the dataspace cache subdirectory without
  stored AI credentials or PDF files. A disabled Magic Import job cannot
  open a PDF, resolve provider credentials or remove expired imports.
- **P2 · Resolved.** If the initial transfer dispatch failed while a stop
  was in flight, the API could still record a successful stop. A regression
  test overlaps the submissions and verifies the failure is the only event.

- **P1 · Resolved.** A first-run PDF volume was owned by root. The image
  seeds the directory for the application user. The Docker job checks a
  write into a fresh nested volume without elevated privileges.
- **P2 · Resolved.** A stored connection could accept a second spelling
  of its ID, so a child would escape a disconnect scan. The store now
  requires the exact persisted ID. Old onboarding jobs without a revision
  can resume only a connection still in the connecting state.

The following entry records the earlier review. This entry supersedes its
open findings on withdrawal order, competing writes, disabled publication
jobs, rejected transfer dispatch and placeholder success. The separate Kubernetes integration remains
outside this change.

### Dataspace background tasks · 2026-12-18

**P1 · Dataspace.** Creating or reconnecting a connection, publishing a
submodel and updating a publication queued tasks under names that
`backend/app/services/dataspace/tasks.py` does not define. The import error
was caught and logged as "Celery unavailable". The request returned 201 or
200, and the record stayed connecting, pending or updating. A local backend
with Redis and a running worker reproduced it on all four routes: the
worker received no task.
The routes now queue `onboard_to_dataspace`, `register_asset_task` and a new
`update_publication_task`. `publish_submodel` was not used for publishing. It
takes a connection ID and a configuration, creates a second registration,
and calls a fetcher method that does not exist, so it fails on every call.
The update route dropped the new form data. It now stores it with the
registration.
The eight places in the router that queue a dataspace task use one function.
It tolerates only a task queue that cannot be reached. The request then
still succeeds, and the answer to connecting, reconnecting and publishing
says that the work was not started. A wrong task name or wrong arguments
fail the request. With Redis as result store, as in Docker Compose, Celery
reports an unreachable Redis as a `RuntimeError` after about 19 seconds. The
function recognises it by its cause.
Tests fail if a module imports a name that the tasks module does not define
as a task, or if a route passes arguments its task does not take. Of the new
tests, 37 fail on the earlier code. With the same local backend, Redis and
worker, the four routes now end as connected and published.
**P2 · Open · Dataspace.** Nine findings are left as they are.
The tasks give the provider only the identifiers of a publication. The
stored form data is not turned into a submodel or sent, the sandbox provider
simulates the registration, and the Catena-X provider is a placeholder. The
status published therefore means that the provider call returned.
A provider has no operation to update an asset, so an update registers the
publication again. The sandbox provider then issues new asset IDs.
Docker Compose started its only Celery worker with the `magic-import`
profile. It now starts it with the `dataspace` profile as well, and the
worker gets `DATASPACE_ENABLED`, `VAULT_URL` and `VAULT_TOKEN` as the backend
does. The Kubernetes manifests have no worker. Without a worker the tasks
wait in Redis.
While Redis is unreachable, each request that queues a task waits about 19
seconds. Unpublishing and transfers queue in the same way.
A task that starts while dataspace is switched off returns without a change,
so a publication whose update was queued stays updating. The tasks of the
switch change do the same with their records.
An update task and an unpublish task of the same publication can finish in
either order, and the later write wins. The stored files have no lock, so
tasks and several backend processes write without one. The update route also
accepts a publication in any status.
Disconnecting with `unpublish_all` queues the unpublish tasks and deletes
the connection and its publications in the same request. A task that starts
after that finds no record and unpublishes nothing. The earlier code has the
same order.
The two transfer routes still answer as if the task was queued when the
queue is unreachable.
The dataspace component of the Kubernetes manifests is not switched on in
the base or in an overlay. Its addresses did not follow the `namePrefix` of
an overlay, and its Mnestix deployment named
`mnestix/mnestix-browser:3.2.1`, a tag the image registry does not list.
Both are fixed. The last two findings of this entry describe the changes.
Five other parts of the component do not work, with or without a prefix.
The two EDC deployments name images on `ghcr.io` that the registry refuses
without sign-in. Compose takes the same images from Docker Hub. Started
with those, both EDC containers stop on a missing
`edc.iam.sts.oauth.token.url`. The DTR reaches Postgres and is refused: the
init script of Postgres creates its user with the password `dtr_password`,
and `dataspace-secrets` holds another. The backend deployment has no
dataspace setting, so it would use its default addresses, which have no
prefix. And the component adds its label `app.kubernetes.io/part-of:
dataspace` to every resource of the overlay, also to the selectors of the
backend and frontend deployments. A selector cannot be changed, so
switching the component on where these deployments exist is refused. The
cluster refused it for the backend.
**P2 · Dataspace.** The EDC health checks asked for paths the EDC does not
serve. The EDC containers were started from the Compose file with further
fictional settings from a file outside the repository. The control plane
answered 404 to `/health`, `/actuator/health` and `/` on its management
port, with and without the API key, so the backend counted a running EDC as
unhealthy. The backend now sends one asset query to the management API with
the API key from Vault, or else `EDC_API_KEY`. Against that container it
reports healthy with the right key, and it names a missing or a rejected
key. The earlier code reports HTTP 404 in all three cases. With a local
backend and worker, that EDC and a stub for the DTR, a sandbox connection
ends as connected with the key and as degraded without it. Compose now gives
`EDC_API_KEY` to the backend and the worker, with the default of the EDC.
The Compose health checks of both EDC containers ran `curl`, which the
images do not contain, against paths that answer 404 and 401. They now run
`wget` against the readiness path on the default port, and both containers
become healthy. The two EDC addresses in the end-to-end helper answered 404.
The new ones answer 401, which the helper counts as running.
**P1 · Dataspace.** The reconnect route did not check the owner of the
connection. With sign-in on, a signed-in user could reconnect the connection
of another user. On the earlier code that reset its status. With the task
queued, it also ran onboarding with the credentials stored for that
connection. The route now answers 403, as the other connection routes do.
**P2 · Dataspace.** Four more findings of the review are fixed.
Queueing ran inside the event loop. With nothing listening on the Redis
port, a health request sent two seconds after a connection request waited
17.1 seconds. Queueing now runs in a thread, and the same health request is
answered in 4 milliseconds. The connection request still waits 19 seconds.
A test fails if a route does not await the call, which would queue nothing.
The connection manager ignored an error message of None, so an earlier error
stayed. A connection that was degraded and then reconnected showed connected
beside "Some health checks failed". None now clears the stored error of a
connection or a registration, and leaving the argument out keeps it. The
same run now ends as connected without an error, and a successful update
clears the error of a failed one.
The EDC check counted a redirect as healthy. It now counts only an answered
query, and it does not follow a redirect, which would carry the API key to
another address.
The connect step of the Catena-X provider ran the health checks without the
credentials of the connection, so the EDC check had only `EDC_API_KEY`. It
now passes them on.
**P2 · Dataspace.** With the queue unreachable, three routes still looked
successful. A published publication was used, and Redis was stopped.
The update route left the publication updating with the new form data, and
its response has no message. It now puts the earlier status and form data
back, so the response shows the publication as it was.
The unpublish route left the publication unpublishing and answered
"unpublish initiated". It now puts the earlier status back, says that
unpublishing was not started, and records the audit event as failed.
Disconnecting with `unpublish_all` counted every active publication as
unpublished. It now counts the tasks it queued and says for how many
publications unpublishing was not started. The connection is still removed.
Since queueing runs in a thread, a record can be deleted while a request
waits. Reconnecting and updating then answered 500. They now answer 404.
**P2 · Dataspace.** Putting the earlier status back could store the wrong
one. With Redis stopped, a second update was sent two seconds after the
first. The second request read the status the first had stored, which was
updating, and put that back after the first had put back published. The
publication stayed updating with the form data of the first request. The
update and unpublish routes now hold one lock for each publication from
reading it until the status is put back, so the second request waits for
the first. The same run now ends as published with the earlier form data,
and the second request waits 36 seconds, not 19.
A task queued earlier can end while a request waits. The routes then put
back the status from before that task ended. They now read the publication
again and keep a status that is no longer the one they stored.
The lock orders the requests of one backend process. Docker Compose starts
one. The Kubernetes manifests start three backend replicas, and requests
that reach different replicas are not ordered.
A reconnect that was not queued left the connection connecting, with its
earlier error cleared. The route now puts the earlier status and error
back in the same way. A new connection and a new publication have no
earlier status. They keep configuring and pending, and the response says
that the work was not started.
**P2 · Dataspace.** Four more findings of the review are fixed.
After an unpublish that was not queued, the editor still showed the
publication as unpublished, because it ignored the answer. It now keeps the
status the backend returns and shows the message.
Disconnecting read the newest 100 publications of a connection. An active
publication beyond those got no unpublish task, did not count for the
refusal without `force`, and was deleted with the connection. The route now
reads all of them.
The connection manager wrote a record by emptying its file and writing it
again. The backend and the worker read these files while the other writes
them, and a reader that found half a record failed. With the tasks queued,
the two now run at the same time. Connections and publications are written
to a second file that replaces the first in one step.
An unpublish that was not queued, for a publication deleted during the
wait, advised to try again. It now answers 404.
**P2 · Dataspace.** The DTR and the EDC of Docker Compose did not start, so
a sandbox connection could not become connected, and publishing needs a
connected connection. The services were started with Docker from the
Compose file alone.
The DTR stopped on a missing `JwtDecoder`. It now runs with the `local`
profile of its image, which needs no identity provider and accepts every
request. Its port is therefore published on `127.0.0.1` only. Its health
check ran `curl`, which the image does not contain, and now runs `wget`.
The EDC control plane and data plane (Tractus-X EDC 0.7.3) stopped on five
missing identity settings, one after the other. They now get placeholders
that can be set from the environment. With the placeholders the EDC serves
its management API and cannot get a token for another connector. The
control plane created no database tables, because each store needs a data
source of its own, and the data plane had no database and no address of
the control plane to register at. Both are set now, and four deprecated
settings that named a data plane address that does not exist are removed.
From empty volumes, Vault, Postgres, the DTR and both EDC containers become
healthy in 33 seconds, and again after a restart on the same volumes.
Neither EDC log has a line of level SEVERE, and the control plane lists the
data plane as available. With a local backend and worker against these
containers, a sandbox connection ends as connected and a publication as
published.
**P2 · Dataspace.** The BaSyx services of Docker Compose did not start.
The registry (`eclipsebasyx/aas-registry:1.5.1`) listened on port 4000 under
`/registry`, and Compose checked port 4002. It never became healthy, the
AAS server was not started, and `docker compose --profile dataspace up -d`
ended with an error. Both images ignore the names Compose set
(`SERVER_PORT`, `BASYX_...`).
With the names of BaSyx 1.5.1 both containers became healthy. The PLC bridge
and Mnestix still could not use them: the bridge and the policy builder of
the backend use the paths of AAS Part 2 version 3, Mnestix 2 reads that API,
and a 1.5.1 server stores the earlier metamodel. Compose therefore runs
BaSyx 2 now: `aas-environment` and `aas-registry-log-mem`, both
`2.0.0-milestone-17`, on the same ports and service names. The registry
path in its health check, in the end-to-end helper and in the CI wait
changed from `/api/v1/registry` to `/shell-descriptors`. A fictional shell
stored on the server appears in the registry with
`http://basyx-aas-server:4001`, and another container can open that address.
**P2 · PLC bridge.** The bridge could not write a value to either BaSyx
generation. It sent `PATCH
/shells/{id}/submodels/{id}/submodel-elements/{path}/$value` with the body
`{"value": 22.5}`. BaSyx 1.5.1 and BaSyx 2 answer 404 on that path, and
BaSyx 2 answers 500 to that body on the path it does serve. The bridge now
writes to `/submodels/{id}/submodel-elements/{path}/$value` and sends the
value as a JSON string, which BaSyx 2 answers with 204. The path comes from
`basyx.submodel-endpoint`, which the code read from the settings and did
not use. Four of the six new tests fail on the earlier code.
With BaSyx 2 from the Compose file, a simulated PLC and two mappings, the
values on the server changed within two seconds: 14 writes, none failed. The
same ran with the built bridge in its runtime image on the Compose network.
A mapping to a missing element is reported as not found.
**P2 · Dataspace.** Mnestix did not start. With BaSyx healthy, Compose got
as far as starting it, and the container (`mnestix/mnestix-browser:2.1.1`)
exited with `SECRET_ENC_KEY is required`. With a key it started, showed no
shell and logged `NO_SECRET` from `next-auth`. Its health check ran `curl`,
which the image does not contain. Compose now sets
a placeholder for the key and for the secret, each replaceable from the
environment (`MNESTIX_SECRET_ENC_KEY`, `MNESTIX_NEXTAUTH_SECRET`), names the
BaSyx server as submodel repository, and checks health with the `wget` of
the image. Both placeholders are readable in the repository, and the docs
say so. In a browser, Mnestix lists the fictional shell and shows its
submodel with the value of a property.
`docker compose --profile mnestix config` failed, because Mnestix depends
on the AAS server and that was not in the profile. Both BaSyx services are
now in it, and `config` is valid for each of the five profiles and without
one. From empty volumes, the nine services of the `dataspace` and `mnestix`
profiles that run from public images become healthy in 44 seconds, and the
BaSyx services through the `plc` profile in 27 seconds.
The Celery worker of Compose inherited the health check of the backend
image, which asks an HTTP port the worker does not open, so a working
worker would be reported as unhealthy. Compose now asks the worker with
`celery inspect ping`. Against a local worker and the Redis of Compose the
command exits with 0, and with 69 when no worker runs. It was not run inside
the worker container, because the image could not be built.
**P2 · Dataspace.** The BaSyx part of the Kubernetes manifests could not
start. The AAS server named `eclipsebasyx/aas-server:2.0.0-SNAPSHOT`, a tag
the image registry does not list, and both probes of the registry asked for
`/api/v1/registry`, which the BaSyx 2 registry answers with 500. The
manifests now name the two images Compose runs (`aas-environment` and
`aas-registry-log-mem`, both `2.0.0-milestone-17`) with the same settings,
three of them read from `dataspace-config`, and probe the registry on
`/shell-descriptors`.
The server mounted a claim of 5Gi at `/data`. The image has no such
directory and keeps its data in memory: after a restart the server had no
shell and the registry no descriptor. The mount and the claim are removed,
and so is the unused volume of the same kind in Compose. The docs say that
a restart empties both.
With the CPU limit of the manifest the registry needed 45 to 62 seconds to
answer in five local runs, and its liveness probe alone restarts a
container that does not answer by second 50. The registry has a startup
probe now.
No cluster was run. `kind` created its node, and the container runtime
inside the node could not start a pod in the sandbox. Instead, `kubectl
kustomize` renders the base, both overlays and, in a copy, the production
overlay with the component switched on, and every rendered resource is
valid for the schemas of Kubernetes 1.31. Both containers were started with
Docker from the rendered deployments, with the image, the settings and the
CPU and memory limits of the manifest, and the probes were replayed with
their timing: the server passed its startup probe after 30 seconds and the
registry after 45, and no probe would have restarted a container. A
fictional shell stored on the server appears in the registry with
`http://basyx-aas-server:4001`.
**P2 · Dataspace.** The Mnestix deployment of the Kubernetes manifests
could not start. It named `mnestix/mnestix-browser:3.2.1`, and `docker
manifest inspect` answers "no such manifest" for that tag and lists `2.1.1`.
It set neither `SECRET_ENC_KEY` nor `NEXTAUTH_SECRET`, it set no
`SUBMODEL_REPO_API_URL`, and it named the AAS registry as submodel registry.
The deployment now names `2.1.1` with the settings of Compose: the BaSyx
server as AAS repository and submodel repository, the BaSyx registry as AAS
registry, and no submodel registry. It reads the key and the session secret
from two new keys of the Secret `dataspace-secrets`
(`MNESTIX_SECRET_ENC_KEY`, `MNESTIX_NEXTAUTH_SECRET`). The file sets the two
placeholders of Compose. Both are readable in the repository, and the docs
say that every cluster other than a local test must replace them.
The probes are unchanged. They are `httpGet` probes on `/`, which need no
tool in the image. Mnestix answers `/` with a redirect to `/en`, and the
probe counts that as a success.
A cluster was run for this finding. `kind` had not started a pod because the
sandbox does not let a process lower its OOM score, which containerd does
for every pod. With `restrict_oom_score_adj` set for containerd in the
`kind` configuration, the node became ready. The three images were loaded
into the node. From the rendered base with the component switched on, the
BaSyx and Mnestix deployments and services, `dataspace-config` and
`dataspace-secrets` were applied.
With the earlier settings and only the tag corrected, the Mnestix pod
restarted three times in 90 seconds with `SECRET_ENC_KEY is required`.
With the changed manifests the three pods became ready within 71
seconds in two runs from an empty namespace, without a restart, and the
CPU and memory limits of the manifests applied to the containers. In five
further starts Mnestix listened after 11 to 12 seconds and was ready after
18 to 23. Its liveness probe allows 60, so it has no startup probe.
In a browser, Mnestix lists a fictional shell stored on the BaSyx server and
shows its submodel with the values of two properties. It did the same after
both values of the Secret had been replaced in the cluster with generated
ones.
Two counter-checks ran in the same cluster. Without `NEXTAUTH_SECRET`,
Mnestix lists no shell and logs `NO_SECRET`. With the earlier addresses, it
lists the shell and shows its submodel as a link it cannot resolve.
`kubectl kustomize` renders the base and both overlays, and in copies each
of the three with the component switched on. Every rendered resource is
valid for the schemas of Kubernetes 1.31, and each setting of the rendered
Mnestix deployment names a key that the rendered ConfigMap or Secret has.
**P2 · Dataspace.** With the dataspace component switched on in an
overlay, no address of the component followed the `namePrefix`. kustomize
renames a Service and each field that holds its name. It does not rename a
name inside a longer text such as `http://basyx-registry:4002`. The rendered
production and development overlays each held 29 such addresses: 16 in
`dataspace-config` and 13 in the settings of five deployments. In a `kind`
cluster with the production overlay all pods ran, storing a shell on the
BaSyx server answered 500 ("Unable to link the element ... with the
Registry"), and Mnestix listed nothing.
`dataspace-config` now holds one key for each Service of the component with
the name alone (`BASYX_REGISTRY_HOST` and seven more). A rule in
`kubernetes/base/dataspace/name-reference.yaml` tells kustomize that these
keys name Services, so it renames the values with the Services, for any
prefix or suffix. The five deployments read the keys and build their
addresses from them, as in `http://$(BASYX_REGISTRY_HOST):4002`. Kubernetes
fills in the name when it starts the container. The 15 keys that held a
whole address are removed. Four of them were read by a deployment, and
eleven by nothing in the manifests.
`.github/scripts/check_kubernetes_addresses.py` renders the base and both
overlays, as they are and with the component switched on in a copy. It
expands the settings of each rendered deployment as Kubernetes does and
compares every host with the rendered Services. It reports 29 wrong
addresses for each overlay before the change and none after. The CI job
`kubernetes-manifests` runs it on every pull request. The
renders without the component are unchanged byte for byte, and every
rendered resource is valid for the schemas of Kubernetes 1.31.
In the cluster, with the production overlay, a shell stored on the server
is registered under `http://prod-basyx-aas-server:4001`, and Mnestix lists
it and shows its submodel with the values of two properties. The same ran
with the development overlay (`dev-`) and with the base without a prefix.
The settings of the five deployments were also given to test pods, so that
Kubernetes filled them in: each of the 13 addresses named a Service with
the prefix and resolved to it. Postgres and Vault ran under their new
names, and the DTR reached Postgres there. The DTR and the EDC do not run,
for the reasons in the open finding above. For this run the EDC images
came from Docker Hub.
**P2 · CI.** The script that checks the Kubernetes addresses could show a
value of a Secret in the CI log. It reported a wrong address with the whole
setting, with every `$(NAME)` filled in, also from a Secret, and it listed a
host found in a Secret among the hosts outside the manifests. CodeQL
reported the line that prints the messages. The Secrets of the repository
hold placeholders, and the script renders only files of the repository, so
no log held more than the repository does.
A setting that reads a Secret is now reported by its deployment, container
and variable, a setting built from one is shown as the manifest writes it,
and a host from such a value is not listed. The script also took the user
name of an address such as `postgresql://user:password@host` for its host,
so it did not check that host. It now does. The four new tests fail on the
earlier script, and the script reports the same counts for the manifests as
before.
With the values gone, CodeQL still reported the line. Run locally, its
query follows the name of a Secret and of its key from the `secretKeyRef`
of a deployment into the messages. Those names are no secret. The messages
no longer hold them either, and the query then reports nothing for the
scripts in `.github/scripts`.
Not checked: the DTR and the EDC of the Kubernetes component beyond the
start that fails, and the backend against the component.
Also not checked: the
Catena-X provider, the `aas-extension` mode, which keeps the earlier paths,
and the end-to-end helper, which was not run. The backend, worker and PLC
bridge images of Docker Compose were not built: in the sandbox the image
builds cannot verify the certificate of the package index. The bridge was
built with Maven outside Docker. The rest of the PLC bridge page of the docs
was not compared with the code. `docker compose config` lists the worker
for the `dataspace` and `magic-import` profiles and not without a profile,
and gives the worker and the backend the same four values.

### Benchmarks and interoperability checks · 2026-12-20

**P3 · Supplier Studio evidence.** Earlier measurements were manual. A
receiver returning HTTP 200 on upload could still lose a reference or a
file. `backend/scripts/studio_benchmark.py` and
`frontend/tests/studio-benchmark.test.ts` now time fictional workflows,
check each result outside the timed interval and compare equivalent runs.
`backend/scripts/studio_interop.py` compares the retrieved model,
identifiers, references, semantics and attachment digests with the reviewed
product. Receiver writes require an explicitly authorized disposable target.
A pre-existing record or uncertain response stops the upload.

During review a mixed set of traced and untraced rounds still produced a
comparison. The comparator now rejects that pairing. The receiver probe
also limits decoded JSON and the size and depth of model paths before
building comparison tables. Regression tests exercise both limits, separate
checkouts and the authorization boundary before service construction.

**P1 · Receiver identifiers.** The developer probe could expand malformed
`specificAssetIds` text into one position per character. It now rejects
non-array values other than null before iterating either shell or Entity
identifiers. The comparison also reuses decoded references, identifiers
and semantic fields. It no longer retains one copy of a nested value per
ancestor. Tests cover a changed leaf, unequal JSON types and redaction.

**P2 · Benchmark interpretation.** The review workloads all invoke BaSyx.
The results identify when a buyer requires it to pass and how many files
the product contains. The optional reader's status is part of the checked
result, so a warning and a successful read of the same bytes differ.
The timer refuses an active allocation profiler, and the comparator
rejects empty result objects even when both reports contain them.
It also rejects duplicate measurements in either pool. The delivery
check now rejects repeated ZIP members, including an incorrect first
copy hidden by a correct last copy. The receiver probe refuses malformed
authorization variable names before contact and counts bytes discarded
when a response exceeds its limit.

**P2 · Repeat attempts.** Two copies of the same observations could enter
a comparison if someone changed a derived median. The command now checks
the workload names and ordered raw samples. If a receiver check fails,
including an uncertain upload, the probe reports later requested formats
as unattempted. Tests verify that it makes no further requests even when
the receiver would continue to report missing records.

**P3 · Type-sensitive checks and report output.** A reopened buyer could
return a boolean in place of schema version 1. The check now compares
canonical JSON for buyer terms, the model and batch records, and requires
boolean results for field rules and reader checks. A failed report write
now preserves the comparison summary and warns receiver operators before
they retry. Tests use altered replies and a missing output directory after
one upload to a loopback stand-in.

**P3 · Environment coverage.** Five hardware and runtime inputs in a
test could fail schema validation before exercising the comparison. Each
valid alternative is now accepted on its own before testing that changing
one field prevents a comparison or combining two rounds. Invalid reports
are checked separately.

**P2 · Receiver test redirects and JSON.** CodeQL identified a request
path copied into a redirect header in `backend/tests/test_studio_interop.py`.
The loopback stand-in now uses one fixed local destination. Two different
read paths must yield that same destination. The existing test also checks
that the client never follows the redirect. In `backend/scripts/studio_interop.py`,
the receiver reader now rejects nonstandard JSON constants in every page.
All three constants previously let an invalid page pass with matching IDs.
The new tests exercise the full probe with otherwise identical records.

The [measurement record](docs/reference/benchmarks-interoperability.md)
includes the raw samples. All 17 service and 12 browser-code workloads
returned the same checked results on both revisions. The application code
was unchanged. The ordinary suites check small examples without performance
thresholds. Local read-back preserved both AASX encodings. BaSyx Python
omitted an explicit default on one record in each format, which the
strict comparison detected. Probe tests use a loopback stand-in. This cycle
did not measure a stock, patched or live receiving system.

### Catalogue field support · 2026-12-19

**P3 · Supplier Studio catalogue.** The IDTA catalogue said whether a release
is guided, but not what a buyer request can use in it. The only way to learn
that was to open the Buyer Requirements Designer for one guide at a time,
which asks the service for that guide's field list. Doing the same for the
whole catalogue would take 77 requests.
The guide compiler now writes `frontend/src/studio/buyerFieldSupport.json`
next to `clientRelease.json`. For each of the 77 guides of the client release
it counts the positions of the compiled field list, the positions that
accept each check, and every position that cannot be required, with the
reason. The counts come from the same field lists whose digests
`clientRelease.json` pins as `buyerFields`, and each entry repeats its
digest. `clientRelease.json` and `guidePins.json` are byte for byte the same
as before, so pins, hashes and earlier client releases are unchanged.
The catalogue page reads the report from the bundle and asks the service for
nothing more. It uses an entry only when the client release, the guide
release and the field digest match its own pins and the totals are
consistent. If an entry fails these checks, the page hides that guide’s
figures, shows a warning and includes the release in the limits filter.
A second guide on the same row keeps its own figures when its entry passes.
At the pinned IDTA commit the report holds 8,095 positions, 8,094 usable. The
one exception is `TransformationMechanism.RackDrive.MovingPart` in
`02021@1.0.3`, reason `conflictingType`.
The report gives totals per check and lists unavailable positions.
The Buyer Requirements Designer shows the checks for each usable position.
They do not say that a product conforms or that a receiving system accepts a
package, and the page states that.
Tests in `backend/tests/test_studio_requirements.py`,
`backend/tests/test_studio_release_manifest.py`,
`frontend/src/studio/libraryIndex.test.ts` and
`frontend/src/studio/TemplateLibrary.test.tsx` hold the totals, the entries
for both `02001@1.0.3` templates, both `02004` patches, `02034`, `02066` and
`02021@1.0.3`, and the fallback for a report that names another client
release, guide release or digest. A consistent edit to an operator count
or reason can still pass the browser checks. The compiler's `--check` and
the backend comparison against the generated text catch such edits.
The browser also withholds figures when the presence check is missing
or covers fewer than the stated number of usable positions. Both cases
previously passed the consistency check in `libraryIndex.ts`.
A Chromium test records page requests from navigation through filtering,
saving the CSV and opening several releases. It rejects requests to
`/api/studio/requirements` throughout and, after the catalogue loads, any
request under `/api/` or with `buyerFieldSupport` in its URL. All 72 cases
in the fault list for the compiler, counts, index, page and CSV export
failed a test when applied one at a time. A separate fault that ignored
limits on the second guide exposed a gap in both the filter and page tests.
Both now catch it. The compiler builds each field list once and uses that
projection for both the release digest and the support report.
The new German filter label was cut off on desktop and mobile, and the
release tab split a word at 320 px. The layout now reserves space for both.
The keyboard test checks the tab and measures the label at five widths.

### Studio dependency boundaries · 2026-12-19

**P3 · Supplier Studio.** Supplier Studio loaded parts of the classic
editor that it does not use, in the browser and in the service.
`frontend/src/studio/http.ts` imported the classic API client from
`services/api.ts` to read the address of the service, so the Studio bundle
loaded that client. `backend/app/services/__init__.py` imported the template
fetcher, the parser and the hydrator, and Python loads a package before any
module below it. Importing any Studio module, the buyer schema included,
therefore loaded the GitHub client with `httpx`, the classic parser, the
hydrator and 26 further classic modules. A fault in the classic editor's
imports would have stopped Studio from loading, and a Studio module could
come to depend on classic code without an import that names it. The address
now lives in `frontend/src/services/apiBase.ts`, which imports nothing, and
`api.ts` still exports it. The services package still offers its three
services and loads each when it is first used. Tests in
`frontend/tests/studio-dependencies.test.ts`,
`frontend/tests/studio-import-effects.test.ts` and
`backend/tests/test_studio_dependencies.py` hold the direction of imports,
the libraries of each Studio module, the single owner of network and
storage access, the absence of import circles and the independence of the
read-back, and tie what the macOS service loads to the files its build
copies. Each rule is also run on the tree with one fault added. Of 268
single faults tried in the source tree, the macOS build script, the two
import readers and the checks themselves, all 268 fail a test. The rules
read import statements. They do not see a module named by a computed string
or a browser global reached under another name. The scan for written files
reads names: it reports `open`, the methods of a path that change, move,
link or copy a file on Python 3.11 to 3.15 (`replace` with one argument
given by position), an archive unpacked to disk or
opened for writing on a file, a log file handler, a library's `save` and
four named writers of Studio's libraries.
It passes a writer kept under another name, a library that writes through
a method it does not know, and an `open` method given one argument that is
not a text. Tests state these limits. Two tests that load the modules cover those cases while the modules
load, not afterwards, and are themselves run on modules that must be
reported. Not changed: `backend/app/routers/__init__.py` imports nine
classic routers, so the Studio routes load them. The application loads all
routers in any case.

### Exact numbers in the classic editor · 2026-12-18

**P1 · Classic editor.** An integer beyond 2^53 was changed when a template
or product went through the editor, even when nobody edited it. The UI
schema sent the value as a JSON number, the browser read it as a double, and
the export wrote the rounded value back. `9007199254740993` came back as
`9007199254740992`. The browser sent the largest `xs:unsignedLong` back as
`18446744073709552000`, which is above the limit of the type, and the export
failed. The form marked every such value as too big. The schema
now sends an integer beyond ±9007199254740991 as its digits, the form keeps
the digits the user typed when a double cannot hold them, and the server
reads, compares and writes integers and `xs:decimal` values digit for digit.
**P2 · Classic editor.** Validation did not check that an `xs:long`,
`xs:unsignedLong`, `xs:short`, `xs:byte`, `xs:unsignedShort` or
`xs:unsignedByte` value is a whole number, or a number at all, and held the
two 64-bit types to no limits. It compared the other integer types as floats
and took `NaN` for an `xs:decimal`. `9007199254740993.5` passed as
a whole number, and a Range whose ends differed only beyond 2^53 passed with
the larger end first. `SMT/AllowedRange` limits were read through a float,
so `[0, 18446744073709551615]` allowed one more than it says. Every integer
type is now checked as a whole number against its exact limits, and
`allowedRange.min` and `allowedRange.max` in the UI schema are strings of
decimal digits. This changes the API and the TypeScript type.
**P2 · Classic editor.** `1e2000000` in an integer field kept one server
worker busy for 43 seconds, because the nine characters were expanded to two
million digits. An integer or `xs:decimal` value is now read only when it is
written in the digits 0 to 9 and in at most 4302 characters, has at most 4300
digits before the decimal point, zeros in front not counted, and at most 4300
places after it, and has an exponent of at most 400 either way, written in at
most six digits. That is decided before
anything is expanded, so `1e4299` is not turned into 4300 digits either: a
list of 20,000 such values is refused in a tenth of a second. Long text that is not
a number is refused as quickly: the pattern takes a run of digits whole, so
4,301 digits and a letter are not tried again at every digit.
Review found that an integer sent as a JSON number took another path: 20,000
integers of 4300 digits took 14 seconds to check, because each was written
out as text and turned into a decimal. `main` refused them as `xs:integer`
in a tenth of a second and took more than eight seconds for them as
`xs:long` or `xs:string`. Such an integer is now held to the 4300 digits by
two comparisons, stays an integer while it is compared with a limit, and
where a pattern, allowed value or example needs it as text it is written
out only when it is short enough to equal one. The value of a Property is
read as a number only where its element has a limit. The two ends of a Range
are always read, to be put in order.
The same list now takes a tenth of a second, and 0.4 seconds when the
integers are sent as text.
A later review found one comparison that still turned such an integer into a
decimal: 20,000 Ranges with one end sent as a number and the other as text
of the same length took six seconds. Beside a long integer the decimal is
now rounded to a whole number through its digits instead. Such Ranges take
2.3 seconds, against 4.3 on `main`. Ranges of two texts of that length take
1.2 seconds, against 0.3 on `main`.
A fifth review found two more costs. A list or an object in the place of a
value was written out to learn that it is no number, with every long integer
in it, up to three times for each end of a Range: a request of 35 MB took
5.2 seconds, against 1.8 on `main`. Such a value is now refused without
being written out. And a limit was kept in a fixed number of places, which a
template with more than 128 different long limits used up: every value then
had both its limits read and rounded again, and 20,000 ordinary values took
16 seconds through the validation route, against 0.4 on `main`. A limit is
now read once while a request is checked and kept until the check returns,
however many the template declares, and it is rounded to a whole number
only beside a long integer. Checking those values now takes 0.13 seconds,
against 0.07 on `main`.
A sixth review found three more things. A schema built from a template
carries `constraints` on every Property, with nothing in them where the
value type has no limits, and those counted as a limit: every value was read
as a number after all, and 20,000 texts of 4300 digits in a text field took
0.85 seconds, against 0.10 on `main`. Limits with nothing in them no longer
count, and such a list takes 0.1 seconds. The batch export of the Smart
Mapper checks each row with a call of its own, so each row read every limit
of the template again: 1,000 rows against 140 different limits of 4300
digits took 5.6 seconds, against 0.24 on `main`. The limits are now kept for
the whole batch, which takes a third of a second. A single form checked
against such a template still reads its 140 limits once, in 2.4
milliseconds, against
0.24 on `main`. And an `xs:double` or `xs:float` value was held to an allowed
range digit for digit, and so were the two ends of a Range of such a type,
although the value is written as the double it rounds to:
`0.30000000000000001` was refused against a maximum of 0.3, and a Range from
`0.30000000000000001` to `0.3` was refused as out of order. `main` accepted
both. Only an integer type and `xs:decimal` are compared digit for digit
now. A value of any other type is compared as a double, with limits that
are rounded to doubles, as on `main`, on the server and in the browser.
A seventh review found that two kinds of limit are still not decided as on
`main` for those types, and that nothing said so. A limit that is not read
as an exact number is left out when the template is read, whatever the
value type: `1e401`, `1e-401`, an exponent written in more than six digits,
more than 4300 digits or places. `main` read such a limit through a float,
as infinity or as zero, and held values to that, so a minimum of `1e401`
refused every value. And a limit written in hexadecimal beyond 2^53 is
rounded to a double like one written in decimal, where `main` compared it
as the integer it is: a maximum of `0x20000000000003` now admits
9007199254740996. In both cases this change accepts values that `main`
refused, and refuses none that `main` accepted. Tests now hold both
decisions, and that a minimum beyond every double, such as `1e400`,
refuses every finite double as before. No template at the pinned commit
has such a limit.
The same review measured what had not been measured: ordinary values. An
integer of a type with limits, such as `xs:int`, cost twice what it costs
on `main`, because each value was measured and each limit looked up before
two small integers were compared: 20,000 values took 0.13 seconds, against
0.07 on `main`, and a request of 36 MB filled with them 21.5 seconds,
against 9.7. An integer within the limits of every integer type, sent as a
JSON number or as a few digits of text, is now taken as it stands and
compared with integer limits as they stand, and the number of a Property
is read in the same pass that finds its limits. Those 20,000 values take
0.08 seconds and that request 12.7. The description of the pull request
lists what ordinary values still cost more than on `main`; the most is a
Range of `xs:decimal` with both ends sent as text, at a little under
twice (8 microseconds for each Range, against 4.5). A text field without a
value list, a pattern or an example no longer writes its value out as text.
In the browser the pattern that read a double ran out of stack on text of
about nine million digits, in any field that is not of an integer type or
`xs:decimal`, where `main` read such text without an error. The text is
now read in one pass from left to right, and a value is not read at all
where a limit is empty. A test holds that the pass reads exactly the texts
the pattern matched, for every text of up to six characters over six
letters, and that twelve million characters are read.
An eighth review found that this last test held its reading to four
seconds and took 3.4 to 3.9 of them where the tests run with coverage, as
they do in CI, so that a slower machine would have failed it. Running out
of stack needs no clock: the test no longer measures time and reads a
tenth of the text, and the test of a million characters holds the time to
the length. The comparison with the pattern ran to seven characters and
took two seconds with coverage; it now runs to six, with longer texts
named one by one. Three tests were added that the reviewers asked for:
ordinary integers are decided alike with and without the short way for
them, over values, limits and types; a value outside both an allowed range
and the limits of its type is refused for the allowed range; and the form
takes a whole number and no fraction for each of the thirteen integer
types.
A ninth review found a check without a test. Where a template allows more
than the type of a value holds, such as an allowed range up to 1000 for an
`xs:unsignedByte`, the server holds the value to the allowed range first
and to the limits of its type after it. A fault that let the first of the
two decide alone passed every backend test, so 300 would have been
accepted there unnoticed. A test now sends values that lie within their
allowed range and outside their type, for a Property and for each end of a
Range, with the limits of the type in the schema and without them. The
same review measured every time limit in the tests against what its test
takes with coverage. One was within four times: 20,000 Ranges of long
integers against three seconds. That test now checks 5,000, and the test
of many different limits checks 10,500 values instead of 21,000. Three
more timed tests send less for the same reason: 10,000 long JSON numbers
instead of 20,000, 14,000 values for the text rules instead of 20,000, and
150 rows of a batch instead of 300. With coverage, the slowest of the
timed backend tests takes a third to a half of a second of its three.
A tenth review found that sending less had left three of these clocks
unable to tell what they were set to tell. Reading the limits again for
every end costs about two seconds for 5,000 Ranges, turning each long JSON
number into a decimal a little under three for 10,000, and writing each
one out about three for 14,000, so each of the three tests passed, or
failed by a hair, with its fault in place. Tests that count steps caught
all three faults throughout. The three timed tests now count as well: the
limits that are read, that a long integer stays the integer it is, and
what is written out. Each fails for its fault without the clock, which
remains as a coarse guard against a cost several times the present one.
The exponent of a number is now counted in its text. Asking the number for
it laid out all its digits, which was more than half the cost of reading a
long one: the figures for long text above are half what they were.
`xs:double` and `xs:float` values have no digit limit and are rounded by a
double as before. The server used to accept `1_000` and digits of other
scripts as numbers. It now refuses them, as the browser did.
**P2 · Classic editor.** The pattern that read an `SMT/AllowedRange`
qualifier took time that grew with the cube of its length: a bracket, 2,000
spaces and a digit took about eight seconds, on `main` as well. The qualifier comes from the uploaded
package. It is now split in one pass, each end is read as any other number,
and a qualifier longer than two numbers can be (8664 characters) is not read at all. The new reader and the old pattern agree on
4,043,873 generated texts.
Review found a limit that was read and then ignored without notice: `-.`
followed by 4300 places is a number, and written out as `-0.` and 4300
places it is one character longer than validation and the browser read.
Such a limit is now left out when the template is read, like any other limit
that cannot be read, and a test reads every declared limit again.
**P3 · Template audit.** `backend/scripts/audit_template_coverage.py`
compared its sample value with the allowed range as numbers and would have
failed on the new text limits. It also gave the text `Example` to a required
Property of `xs:long`, `xs:short`, `xs:byte` or one of their unsigned types,
which validation now refuses.
Both are corrected. The Studio catalogue built from the pinned IDTA commit is
the same on `main` and with this change.
**P3 · Open · Smart Mapper.** The CSV and spreadsheet mapper in
`backend/app/services/mapper/apply.py` still reads numbers through a float
and returns them as JSON numbers, so an integer beyond 2^53 in a mapped
column is rounded before it reaches the form. This change does not alter how
the mapper reads numbers.
**P3 · Open · Decimal notation.** An `xs:decimal` value such as `1e3` or
`0.0000001` is written to the package as `1E+3` or `1E-7`, which is not a
valid `xs:decimal` literal. BaSyx writes the value the way Python prints it.
The value itself is exact, and the fault predates this change.
The form does not check the order of the two ends of a Range in the browser.
The rule in the range field does not run, because the form validates through
a schema. The server refuses a swapped Range.
Evidence: a synthetic package with wide values, a repeated Range, optional
blanks, a shell, a concept description and a supplementary file was opened in
the real form in Chromium, exported untouched, with typed values and with
replaced values, and read back with the BaSyx SDK in strict mode. All 200
checks of values, the order of the repeated ranges, identifiers, references,
semantics and the file hash passed. The test suite sends the same package
through the upload, export and validation routes. Of 220 single faults tried
in the changed code, all 220 fail a test. The browser and the server decide
the 237 cases of one shared file alike: 104 numbers, 21 long numbers, 22
orderings and 90 limits. The two readers remove the same space around a
number. Firefox
and WebKit were not available for the browser run, and the two new browser
tests run in the nightly suite, not before a merge.

### Studio model modules · 2026-12-18

**P3 · Supplier Studio service.** The functions that read, write and verify
a model used the AAS 3.0 SDK for every version other than `3.1`, and wrote
or read XML for every encoding other than `json`. A version such as `3.2` or
an encoding such as `aasx-json` was processed instead of refused. The
callers in the service check both values first, and no route was found that
passes an unchecked one. The functions now select the SDK through one table
in `backend/app/services/studio/model_codecs.py` and refuse a version or
encoding that is not in it, for JSON and for XML.
The 668-line `models.py` is now four modules: plain helpers
(`model_data.py`), codecs (`model_codecs.py`), quick starts and template
matching (`model_sources.py`) and field checks (`model_checks.py`).
`models.py` still offers the same 31 public names, and each is the same
object as in its new module. Each module looks a name up in itself, so a
test that replaces a function must patch the module whose code calls it.
Replacing a name on `models` changes nothing. Three test files changed for
that reason, and the test that counts index lookups now reads the cache
statistics, which count a lookup from any module.
`reader.py`, which reopens an export with BaSyx, now imports only the plain
helpers. Importing it loads no aas-core SDK and none of the other three
modules.
Of the 36 definitions in the earlier file, 29 moved with an identical syntax
tree, apart from the rename of `_quick_start` to `quick_start`. The other
seven are the five codec functions, the engine table and one check that now
asks `model_sources` whether a semantic ID has a guide. The earlier and the
new functions gave the same result or the same error in 29,238 calls on the
five quick starts and 2,000 seeded variants, for both versions. That
comparison barely reaches the changed check. With the guide lookup made to
answer yes for every semantic ID, 6 of its 2,005 field-check results differ.
With the lookup made to answer no, none differ. Unknown versions, AASX and
released guides are outside the comparison. Tests cover all of these.
Review found that no test covered the size limit, the error branches, the
read-back comparison or the limit of 100 reported errors in the rewritten
functions, and that the test of what the codecs import followed relative
imports only. Tests now cover the first four, and the import test follows an
absolute import of a Studio module too. It reads import statements, so it
does not see a module that is imported by name while the code runs. Of
61 single faults tried in the Studio model modules, the reader, the
review entry point and one module the codecs import, all 61 fail a
test.

### Dataspace switch · 2026-12-18

**P2 · Dataspace switch.** The switch on the Dataspace Publishing card now
takes effect in every running backend process and worker without a restart.
This closes the open finding of the entry below. Two local backend processes
sharing one settings folder reproduced it first in both directions. After one
had stored the switch as off, the other still answered a dataspace request and
still reported the switch as on. Two processes that had started with
dataspace off answered 404 after the switch was stored as on, and their tool
list did not change.
Each process now checks the stored file on every read and reads it again
when it has changed or its copy is older than five seconds. The file is
replaced in one step, so another process never reads half of it. The
dataspace routes are always mounted and check the switch before anything
else in a request. The 32 checks inside the routes became one on the router,
so a new route cannot be left without it. The tool list is built on each
request, and the tool is started whether or not dataspace is on. All twelve
dataspace tasks read the switch when they start. The card reads the stored
switch and stores the value its button names. The two places that read
`DATASPACE_ENABLED` directly now ask the settings service.
A test stores the switch from a second process while a backend is running
and checks the API, the stored value and the tool list in both directions.
Further tests cover each of the 32 routes, each task in both directions, the
five-second limit and a failed write. Of these, 47 fail on the earlier code.
A browser check without mocks switched a backend that had started with
dataspace off on and off again from the card.
Not checked: a settings folder on a network volume. All runs used a local
disk. The five-second limit is there for volumes that report a change late,
and it is tested only with a simulated volume.
A task that starts while dataspace is off is skipped, including unpublishing
and ending a transfer. The request has to be repeated after switching on.
The routes for creating a connection, publishing and updating a publication
queue tasks under names that `tasks.py` does not define. The failed import is
logged as "Celery unavailable". This predates the change and is not part of
it. The code is in `backend/app/services/settings_service.py`,
`backend/app/routers/dataspace.py`, `backend/app/services/tools/registry.py`,
`backend/app/services/dataspace/tasks.py` and
`frontend/src/hooks/useDataspaceSwitch.ts`.

### Editor focus and wizard steps · 2026-12-18

**P2 · Classic editor.** When the tool list reported a tool as unavailable
while its wizard step was open, Back and Skip did nothing. Only the step
list still led away. Both buttons now lead to the nearest step that can
open, and Skip is hidden when no step follows. A browser test reproduced the
fault at two widths with a replaced tool list.
**P2 · Dataspace switch.** Resolved in the entry above. The switch on the
Dataspace Publishing card stores the setting, but a running backend applied
it only in part when this entry was written. Each
backend process reads the setting once and keeps it, so a process that read
it before the switch was stored by another goes on refusing or accepting
dataspace requests by the old value. With two local processes sharing one
settings folder, the first went on accepting dataspace requests after the
second had stored the switch as off. The Kubernetes manifests run several
backend replicas under an autoscaler. The cached tool list is not
refreshed either and the tool is not started, so the card and the step change
only after a restart. A process that started with dataspace off has no
dataspace routes, so switching on does nothing there until it restarts.
Queued dataspace tasks do not check the switch. Until every backend process
has restarted, switching dataspace off does not close its API everywhere.
This change leaves the backend as it is and corrects the guide. The code is
in `backend/app/services/settings_service.py`,
`backend/app/routers/dataspace.py`, `backend/app/services/tools/registry.py`,
`backend/app/main.py` and `backend/app/services/dataspace/tasks.py`.
**P3 · Supplier Studio.** After Fix had moved focus to a field, adding or
removing a marking moved focus back to that field. Focus now follows a
request again only when the request is repeated or its field has become a
different control. A Studio component test and a browser test fail on the
old behaviour.
The identity section, the focus rule, product addresses and wizard step
rules moved to separate modules with their own tests. Product navigation,
drafts and saved data are unchanged.
Review of that change found that the checks required for a merge did not
cover how the Studio and the classic editor use these modules. Reverting the
wizard fix, removing the guard on an edit made during Back or removing the
focus rule from the editor failed no required check. A component test now
covers the Studio, and the wizard browser test runs in the smoke suite on
every pull request. Of 42 single faults tried, 39 now fail a required check.
The three that pass are a dialog close that predates this change, a second
step check that no control can reach and a part of the focus layout name
that every change of section by the user already accompanies with a new
request.

### Product identity and local file checks · 2026-12-17

**P2 · Supplier Studio.** The product list and editor missed 14 issues in
31 shared TypeScript and Python examples. Both now flag invalid shell links,
surrounding ID spaces, inherited template paths, invalid local package paths
and file inventory conflicts. Separate modules handle tree edits, model
identifiers and supplementary files. The server still validates the full
model and package. The shared corpus covers identity and file checks plus
country codes in actual delivery reviews.
A separate failing test reproduced incorrect link retargeting on duplication.
The copy now maps the original IDs in one pass and leaves ambiguous links
for explicit repair. Tests protect semantic keys and the original draft.
Review of that change found four gaps. Removing the checks for dot segments,
backslashes, control characters or the 512 code point limit failed no test.
A second shell and a stray link of another type were equally unprotected.
The browser and the server disagreed on six characters at the edge of an ID,
and a missing shell link entry or key stopped the browser checks with an error.
The corpus now has 61 examples with these cases and a count check in both
languages. The browser uses the server's set of surrounding spaces and
reports a malformed link. It names a problem with the shell ID before the
links. A browser test duplicates a product with a repeated submodel ID,
compares the copy with the server's review and relinks it through undo and redo.

### Import cancellation · 2026-12-17

**P2 · Supplier Studio.** Replacing a spreadsheet or leaving the dialog did
not stop active spreadsheet, PDF or attachment requests. The import reader
now cancels obsolete operations and keeps the separate save transaction
intact. Regression tests exercise replacement, unmount and a refused PDF
value. Mapping bounds, attachment budgets and invalid row shapes are tested
independently. Users can cancel a pending
separator, attachment or mapping read and keep their sheet. Changing the
sheet stays disabled until the operation completes or is cancelled. Tests
check late responses and the existing draft conflict safeguards.

### Catalogue review attribution · 2026-12-17

**P2 · Supplier Studio.** Batch rows without a v2 buyer could be accepted
with an inconsistent index, label or source row. A changed selection could
also leave an earlier result visible. The client now checks row attribution
for every product and resets the batch when the selection, product order or
revision changes. The single-product view, batch dialog and shared change
list have independent modules. Regression cases cover out-of-order results,
stale operations, a spreadsheet exception and mixed buyer assignments.

### Cancellation and file saves · 2026-12-17

**P2 · Supplier Studio.** In a transport simulation, a request cancelled
before dispatch still reached the fetch adapter and a response cancelled
during JSON decoding was returned. The HTTP adapter now checks cancellation
before dispatch and across asynchronous reads. The browser download and
macOS bridge are separate from transport. Coverage includes an interrupted
click, a refused native save and a confirmed native write. Designer tests
keep unsaved-work warnings until the save is confirmed or stored.

### Buyer request boundaries · 2026-12-17

**P2 · Supplier Studio.** The Designer repeated the request size, language
and operand rules used by the server. An oversized selection or invalid
language tag could reach service validation before the user saw a problem.
The bundled release manifest now carries those bounds from the existing
versioned server schemas. Shared TypeScript and Python cases exercise all
seven operators and language forms. The API tests cover 77 release pins,
256 rules across two real guides and the exact 65,536-byte UTF-8 limit.
The backend remains authoritative for catalogue and field semantics.

### Frontend Node.js compatibility · 2026-12-17

**P2 · Development setup.** The Node.js range in `frontend/package.json`
included Node.js 23 even though strict installation of the locked tools
failed on 23.11.1. The manifest, lockfile root and README now agree on
20.19+ within 20.x, 22.13+ within 22.x, and 24+. No package version changed.
The regression in `frontend/tests/node-support.test.mjs` checks the range
against every declared Node.js requirement in the lockfile and exercises
the release boundaries. Both the range check and the 23.11.1 case failed
before the correction and passed afterwards.

### Redis transport compatibility · 2026-12-17

**P2 · Background jobs.** Installing Celery and redis-py separately in
`backend/requirements.txt` skipped Kombu’s Redis dependency constraints.
The proposed Redis 8 client could resolve alongside Kombu 5.6.0, whose
Redis transport requires redis-py below 6.5. Requesting `celery[redis]`
lets the resolver check that contract. The Redis server image stays unchanged.

Verification covers a resolver conflict with the older transport, the manifest
regression test in `backend/tests/test_dependency_version_guards.py`, and local
Redis 7 worker checks for results, expiry and delivery after worker restart.

### Frontend development dependencies · 2026-12-17

**P2 · Lint and test tools.** A clean install of `frontend/package-lock.json` reported 13 moderate findings, including transitive dependents. The updated lockfile reports zero. The production package records, supported Node versions and Vite 8.1.7 line are unchanged.

| Area | Finding | Change |
| --- | --- | --- |
| File operations | [HumanFS copy handling](https://github.com/advisories/GHSA-p498-v437-472g) | Carry the three HumanFS records from #375, including `@humanfs/node` 0.16.8. |
| Lint | The version in #362 still resolves an affected [minimatch](https://github.com/advisories/GHSA-c859-jr93-m5j4). | Align ESLint 10.17.0 and TypeScript ESLint 8.76.0 with minimatch 11.0.15 and [semver](https://github.com/advisories/GHSA-rfgr-cjwv-66j6) 6.3.2 and 7.8.6. |
| Tests | The version in #376 still resolves an affected [mocker](https://github.com/advisories/GHSA-qxg6-89mg-rqv8). | Update Vitest, its mocker and coverage adapter together to 4.1.12. |

### PLC4X bridge API documentation · 2026-12-17

**P2 · Generated API coverage.** The previous context test could pass even if the bridge failed to publish its connection and read operations. `PlcBridgeApplicationTests.java` now requests `/api-docs` and verifies the required connection string, read operation and disconnect route. Changing the route in a local test copy produced the expected 404 failure. With Spring Boot 4.1.4 and springdoc 3.2.1 the generated OpenAPI document matched the previous document across all 16 operations. The reader tests use a simulated PLC.

**P2 · Build dependency.** [Spring’s Maven plugin advisory](https://spring.io/security/cve-2026-59408/) covers the originally proposed 4.1.2 release. The bridge does not use the affected start goal. The updated parent brings in the corrected plugin. It also lets the bridge compile with the proposed Temurin 27 builder. The runtime remains Temurin 25. CI and CodeQL use the same setup-java release and continue to test with JDK 17.

### Review workflow security · 2026-12-17

**P1 · Action versions.** [The CodeQL advisory](https://github.com/github/codeql-action/security/advisories/GHSA-r4rr-x8p7-qv2x) covers the previous pins and the three single-step proposals. The workflow supplies neither affected credential input. All three steps now use the same verified 4.39.7 commit. Applying each proposal separately failed the existing consistency test.

**P1 · Untrusted content.** The on-demand action now uses [Claude Code Action 1.0.298](https://github.com/anthropics/claude-code-action/security/advisories/GHSA-3p87-cmgv-85j2). The new test in `.github/scripts/test_claude_workflow_pins.py` checks the explicit fork and untrusted-content controls. It failed before the change. The trigger, permissions and single invocation remain unchanged.

### Buyer product links · 2026-12-17

**P2 · Inconsistent feedback.** The product list and editor accepted a space or invalid port in a required product link and flagged uppercase HTTPS. The old checks failed 29 cases in `frontend/src/studio/productIndex.test.ts`. Both views now share 36 examples in `frontend/tests/contracts/product-links.json` with delivery and incoming inspection in `backend/tests/test_studio_product_links.py`. The browser test follows a saved correction through package review. Server validation is unchanged.

### Checked-in AASX and JSON examples · 2026-12-17

**P2 · Fixture drift.** The committed Nameplate AASX differed from its JSON companion. The Carbon Footprint package still used an earlier XML sample. The refresh now includes both filled instances, their stable references and the published AI Dataset template. The new check in `backend/tests/fixtures/test_generate_fixtures.py` fails on both old pairs and passes on the refreshed files. Two local regenerations gave identical digests for all seven files.

**P3 · Source data.** The Carbon Footprint package includes the same 29 IEC 61360 reference warnings as its JSON companion. The PNG matches the source in IDTA 02023 1.0.3. All seven files and both fresh export formats pass the existing conformance checks.

### Browser coverage for import, lookup and footprint calculations · 2026-12-17

**P1 · Skipped API checks.** Fourteen Chromium cases skipped when old mapper, semantic search and footprint calls returned unexpected results. The three suites now use the current typed requests and real local services. They check the first CSV row through to its form values, identifiers in the offline dictionary, and a 52.5 kg CO₂e total computed from three activities. [Run all 22 cases](docs/reference/review-playbook.md#mapper-dictionary-and-carbon-footprint-checks) with zero retries. Local negative controls produced three failures as expected for a missing route, empty lookup and rejected calculation.

**P2 · Test fixtures.** The optional semantic mock now uses the offline manufacturer identifier and preserves the total before limiting results. Dedicated unit tests distinguish forced mocks from service errors. The Dataspace policy fixture tests now fail on malformed fixtures or incorrect constraints. Those checks use synthetic policies.

### Licensing for future versions · 2026-12-17

**P1 · Distribution terms.** The project owner selected MPL 2.0 for the project's own code. `LICENSE.txt`, first-party headers, contributor terms, manifests and the current citation now agree. `LICENSES/MIT.txt` preserves the previous notice. Earlier releases, the IDTA reference materials and dependencies keep their respective terms.

**P2 · Recipient information.** The browser, macOS acknowledgements, backend and bridge carry source and licence notices. The [distribution checklist](docs/reference/licensing.md) covers exact revision tracking and independent dependency terms. `backend/tests/test_project_licensing.py` checks metadata and earlier notice integrity. The pull request records packaging and browser checks.

### Frontend dependency advisories · 2026-12-17

The existing `npm audit --audit-level=high` check on `frontend/package-lock.json` identified two critical and four high-severity dependencies. Each update has its own commit. Only Zod and Vite need new minimum versions in `frontend/package.json`. The pull request records the results from a clean install, the same audit gate and full default Chromium regression suite.

| Priority | Finding | Patch merged in #429 |
| --- | --- | --- |
| P1 | Critical advisory in cross-spawn | 7.1.2 · #429 covered #395 |
| P1 | High advisory in brace-expansion | 5.0.12 · #429 covered #389 |
| P1 | High advisory in source-map-js | 1.2.2 · #429 covered #380 |
| P1 | High advisories in undici | 7.30.1 · #429 covered #383 |
| P1 | High advisory in Zod | 4.6.7 · #429 covered #388 |
| P1 | Critical advisory in the Vite development server | 8.1.7 on the existing minor line. The 8.3.5 proposal in #381 still fails [the updated advisory](https://github.com/advisories/GHSA-p4f5-76q4-ffq7). |

### Incoming inspection · 2026-12-17

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | The enclosed order might differ from the buyer’s original under the same name and revision. | `inspection.py` compares full terms and checks the received product under the original. `test_studio_inspection.py` changes the order, verdict, product and packaging independently. |
| P1 | Parsing a fresh export could hide a broken received package. | `product_checks.py` sends the original AASX to the independent reader. The test changes ZIP layout, records the reader input and forbids export. |
| P1 | An oversized original could spool before its file limit was checked. | `routers/studio.py` bounds request, header and file bytes while reading. The streaming test rejects the first oversized chunk. |
| P2 | A late response or incomplete field results could display an unrelated decision. | `receipt.test.ts` checks both hashes, terms, reader and outcomes. `buyer-inspection.spec.ts` tests cancellation, replacement, saved revisions and visible results on a narrow screen. |
| P1 | A client could accept an asserted rule match without the requested template in the returned inventory. | `receipt.ts` checks the release, semantic ID, source hash and number of occurrences against the loaded catalogue. `receipt.test.ts` exercises missing, changed and repeated sources. |
| P2 | BaSyx diagnostics could record supplier paths. | `reader.py` filters adapter logs during the independent read. `test_studio_reader.py` checks redaction on failure and preservation of unrelated logs. |
| P3 | ZIP inspection repeated a digest and late cancellation could still start hashing in the browser. | Reuse the locally calculated product digest and check cancellation after file reads. Both cases have regression tests. |
| P2 | After 150 model warnings a passing report could hide unmet buyer advice and be rejected in the browser. | `inspection.py` ranks errors first and buyer findings within each severity. The regression test retains a real recommendation after 160 model warnings. |
| P3 | Invalid draft headers could trigger attachment decoding. | `package.py` validates headers before decoding. Transport tests prevent decoding on four invalid headers. |

### Buyer Requirements Designer · 2026-12-17

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | The choice of field depends on the exact guide, its paths, types and allowed values. | `backend/scripts/build_studio_guides.py` pins each complete field response. `frontend/src/studio/api.ts` rejects changed bytes and checks the returned terms. `designer.test.ts` and `buyer-designer.spec.ts` cover changed responses, late loads and unavailable positions. |
| P1 | A second tab could issue different terms under a saved revision. Closing an unsaved order could discard edits. | `useBuyerDesign.ts` reads current revisions even after a failed write. A failed read allows only a private recovery copy. A browser download keeps the unsaved warning. `storage.ts` checks again during writes. `buyer-designer.spec.ts` covers two tabs, discarded edits, cancellation and fresh supplier fulfillment. `desktop/macos/Studio.swift` includes the draft in its quit guard. |
| P2 | Adding or deleting a term could hide reordered guides or rules. | `designer.ts` compares the order of retained terms. `designer.test.ts` covers simultaneous changes in membership and order. |
| P3 | Repeated guide switches and rule edits repeated work. | `DesignerFields.tsx` keeps up to two verified guides during the step. The browser test switches back offline and rejects a late or altered response. `useBuyerDesign.ts` shares size and rule counts across the view. |
| P2 | Large catalogues could mount thousands of repeated issues. | `Review.tsx` renders four findings per row initially. `buyer-designer.spec.ts` opens and closes the full list and checks its last entry. |

### Supplier checklists for v2 requests · 2026-12-17

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | The legacy client could present only part of a field-level order or apply the previous selection after a failed upload. | Check guide pins and supported rules in `frontend/src/studio/buyerRequest.ts`. Preserve the existing IndexedDB stores during the v4 upgrade in `storage.ts`. `buyer-request.spec.ts` covers rejection and recovery, existing bytes, older clients and a separate recipient. |
| P1 | A product digest alone cannot identify an order. | In `api.ts`, check the buyer copy, its digest and field outcomes before delivery. Send both digests back on ZIP creation. `buyerRequest.test.ts` rejects omitted or inconsistent rules and incorrect batch assignments. |
| P2 | A short-form nameplate could lack an input for the requested language. Duplicate versions could hide changed rules. | `Editor.tsx` and `issueTarget.ts` open the missing language or guide. `BuyerDialog.tsx` checks the complete request before using an existing version. The documented bilingual example and a multi-guide case exercise these paths in the browser. |
| P2 | After a rejected file, keeping a customized request could reset unsaved languages. | `BuyerDialog.tsx` now clears only the rejection. A Chromium regression first reproduced the lost languages. It also checks the downloaded copy. A second test preserves v2 bytes after a German error. |
| P3 | Repeated guide scans added work during batch previews. | `productChecks.ts` tracks present and already reported positions in a set. An overlap test checks order and duplicate suppression. A 100-product local probe retained all 256 outcomes per product. |

### Buyer request evaluation and transfer · 2026-12-17

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | A product digest alone cannot distinguish two requests for identical product bytes. An old client could also miss a v2 constraint. | Bind delivery and the exact ZIP request bytes to the checked request hash in `backend/app/services/studio/handoff.py`. Require explicit v2 support on opening. `test_studio_buyer_transfer.py` covers changed rules, whitespace edits, older clients and a forged verdict in all supported transfer paths. |
| P1 | A missing repeated field, a second submodel or a fixed manufacturing key could give a buyer the wrong answer. | Evaluate selected branches with the existing guide bindings in `backend/app/services/studio/requirement_checks.py`. `test_studio_evaluation.py` checks missing rows, typed values, exact integers, semantic paths and independent per-submodel outcomes. |
| P2 | Repeating a large request for every product repeated guide binding work. | Keep an eight-entry cache of validated requests inside each batch in `delivery.py`. Tests exercise different pins and severities, independent results and recovery on the next batch. |

### Passport transition cleanup · 2026-12-17

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | A pending Passport timer could update a closed view or reveal a newly reopened card too soon. The [frontend job](https://github.com/hadijannat/idta-submodel-editor/actions/runs/49996326393/job/154111764010) reported a callback after teardown. | Scope the timer to the active transition in `frontend/src/components/PassportMode/index.tsx`. Two deterministic regression tests prove cleanup on unmount and a complete interval after reopening. |

### Buyer schema and field catalogue · 2026-12-17

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | A short field name or template number can identify different positions, versions or templates. | Bind each v2 requirement to a pinned release and a complete position in `backend/app/services/studio/requirement_fields.py`. The [authoring API](docs/reference/api-endpoints.md#author-a-buyer-request) rejects stale pins, unsupported fields and incompatible operators. `backend/tests/test_studio_requirements.py` enumerates 8,095 positions across 77 choices and verifies the single unavailable position. |
| P2 | Required alternatives could conflict inside a single submodel when a buyer chose any occurrence. | `backend/app/services/studio/requirements.py` now distinguishes singleton and repeating parents. Regression tests exercise all four scope pairs, 12 languages, damaged guide bytes, duplicate keys and template-specific restrictions on operands. `backend/tests/test_studio_rule_constraints.py` covers direct CAN signals versus mappings, constraint selectors, required calendar names and conflicting definitions. |

### Independent entity read-back · 2026-12-17

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | BaSyx Python wrote an absent entity identifier list as an empty array in 22 archived products. | Use an entity-specific encoder in `backend/app/services/studio/reader.py`. Preserve the source and strict comparison. [All 146 archived products passed](docs/reference/studio-reader-2026-12-17.csv) with unchanged bytes. Tests reject invalid lists and changes to real IDs or other fields. |

### Reproducible conformance fixtures · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | Generating Carbon Footprint twice produced two instance IDs for a single example. | Share one hydrated model per pair in `generate_fixtures.py`. Check the shell link and original template ID in `test_generate_fixtures.py`. |
| P2 | Normalizing only the standalone file left set ordering unstable inside the AASX. | Compare both serialized models before writing matching JSON bytes. Test disagreement, including a boolean changing to a number, and verify both SVG parts and their declared media types. |
| P2 | With no existing minimal example, the default writer generated AAS 3.1 XML that the compatibility validator rejected. | Use the AAS 3.0 writer for this example. Test validation, the shell link and the manufacturer value in a clean directory, and preserve an existing file. |
| P2 | Tests could miss a change to the order of submodel elements. | Check the original nonalphabetical sequence in both exports. Reversing or sorting elements fails this assertion. |
| P3 | A failure writing JSON could leave an AASX from a different refresh. | Stage both files, restore the package on a second rename error and test write and replacement failures with and without previous files. |

### Shared Studio browser test actions · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P3 | Four file download handlers, three successful review observers and repeated selectors in the Studio browser suites could drift apart. | Centralize the shared actions in studio-helpers.ts. Keep the dialog path for interrupted requests in studio.spec.ts. The same 102 cases in 14 files passed in Chromium, WebKit and Firefox, including report comparison and rejected requests. |
| P2 | The shared API helper treated a property named `elements` as a complete form. Loose multipart types also hid incompatible requests from TypeScript. | Distinguish structured forms from individual fields and pass typed file data to Playwright. Transformation and loopback tests preserve metadata, uploaded bytes, filenames and an explicit false OCR flag. |
| P3 | A lone collection called `elements` can resemble a complete form, and the backend accepts a null element map. | Share field conversion through `fromElementValues` for explicitly raw data. Test both representations and normalize a null form map without mutating its metadata. |
| P3 | The upload test could finish before its loopback server closed. | Wait for the close event and Playwright disposal together. Repeat the test on each supported Node version used in this review. |

### Industrial onboarding and contributor guide · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | The README and docs did not walk a supplier through a changed buyer request and a separate recipient check. | Add the bilingual pump request and workflow. studio.spec.ts verifies delivery is blocked until the named translation is supplied, checks the product digest and opens the ZIP with a fresh recipient profile. |
| P3 | A new contributor had to trace the product across the UI and backend without a guide. | Map the workflow to its modules in docs/reference/product-workflow.md. Run its focused commands, build the docs strictly and check all four task links and the sample JSON in Chromium and WebKit. |
| P2 | An unchecked buyer request also needs coverage after opening a draft. | Open the same ZIP in two separate recipient profiles in studio.spec.ts. Verify the saved report with and without consent, unchanged product hashes and empty private notes in both. |
| P3 | The new README and docs screenshot added 52,233 bytes to each first load. | Losslessly compress supplier-studio-start.png to 185,097 bytes. The decoded 1366 × 900 pixels and all non-image-data PNG chunks match the original. |

### Offline product checks and draft sizing · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | Product filtering imported the example downloader and undo imported the backup adapter. | Move shared field checks and model sizing into standalone modules. A Node test rejects network and storage imports and follows a hidden asset ID conflict through edit and undo. A browser test edits a loaded example offline, then verifies the saved change after reconnecting. |

### Classic editor submodel selection and export · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P0 | AASX serialization could lose submodels and concept descriptions outside shell links. | Write the same loaded objects as JSON. Archive tests reopen the unlinked model, description and referenced file. The editor warns that the whole package is shared. |
| P1 | Renames could leave relationship, event and reference element paths pointing to the template. | Update the root of local model references across loaded submodels. Reopen exports with automatic and explicit IDs. Keep semantic references, unrelated roots and external targets intact. |
| P1 | Reusing an occupied ID could remove the original store entry and redirect shell links before export failed. | Validate ownership and all targets first, then replace the ID through the public SDK store API. Tests cover occupied IDs, missing and malformed links, generated concept collisions, rollback and corrective JSON and AASX errors. |
| P1 | The PDF could select another model after a rename and interpret supplier text as markup. | Render the edited model and its owning shell, escape text and disable resource loading. Tests exercise automatic and explicit IDs, literal markup and the renderer policy. |
| P2 | The reader silently shortened overlong names. | Both XML and JSON now report affected names by count and limit. Tests verify that the warning omits private values and stays visible when going straight from configuration to export. |
| P2 | The parser and exporter maintained separate copies of the selection rules. | Both use the same deterministic selector. A multi-submodel AASX test confirms that the edited object is the exported one. |

### Classic editor release selection · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | A valid 2.0.3 schema could appear as Latest in the picker when the release list only offered 2.0.4. | `VersionPicker.tsx` retains a missing active version. A real Chromium case confirmed the old mismatch and checks an explicit switch to 2.0.4. |
| P1 | A malformed version list returned during retry could unmount the form and discard unsaved data. | `services/api.ts` rejects unusable picker entries before rendering. Chromium and WebKit reproduced a crash on a null entry. The recovery case checks two failures, one schema load and the original revision after retry. |
| P2 | A failed versions request removed the picker without a way to retry. | `useTemplateSelection.ts` separates schema selection from list retrieval, cancels superseded requests and offers retry after 30 seconds if a reply stalls. Tests cover late responses after retry, empty legacy lists and unchanged instance edits. |

### Supplier Studio delivery and independent read-back · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | The buyer check for artwork it could not inspect reported only `MarkingFile`. Fix could open the first marking when the second needed replacement. | Keep the exact submodel and row in each buyer issue. The API test covers the second file and two rows that share bytes on a non-first nameplate. The buyer requirement still blocks delivery. |
| P2 | A strict material review resolved the same release six times. The field and buyer checks separately identified matching submodels. | `match_guides` resolves every occurrence once per request. `buyer.py` groups by release while retaining supplier order. As before, one filled occurrence satisfies the material rule. Tests verify both positions, the first empty index, missing definitions and unchanged input. |
| P2 | With nine distinct guides and required definitions, review opened 18 plan files. | Compare definitions while validating each release. The regression checks nine reads, keeps the eight-entry shared cache and preserves report order. |
| P2 | Missing BaSyx distribution metadata interrupted review before the independent reader could report its status. | Report the read as unconfirmed. Verify that optional checks warn, mandatory checks block and no local exception detail reaches the report. |
| P3 | Resolving a shared identity rebuilt the quick-start dictionary twice per candidate. | Look up a single cached source after the initial release check. A regression test rejects a second catalogue build during source resolution. |
| P3 | A damaged guide could be decompressed once per affected row. A local 100-row export read the same bad file 100 times. | Remember failures by guide key within one batch. The regression checks that unrelated rows still deliver, and that restoring the file lets the next request succeed immediately. |
| P2 | Attachment rules, buyer policy and independent SDK comparison were embedded in the delivery workflow. | Extracted `attachments.py`, `buyer.py` and `reader.py`. Compared 304 synthetic review outcomes, package hashes and inspections against the previous code. The comparison includes strict-reader and definition failures. |

### Supplier Studio inspection and issue navigation · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | A review link for a second marking could select the first marking by field name, and tree focus could land on a hidden upload input. | `issueTarget.ts` keeps the exact submodel and row. `Fields.tsx` assigns the visible picker its element ID. The browser test uses the real template review on a two-row nameplate. It uploads a second SVG and compares the first row and attachment before and after the edit. Unit tests cover the equivalent numeric validator path and missing files. |
| P2 | Editor hints and package review disagreed about the sections for some product fields. | Both paths share the field groups. Unit checks cover language-specific fields, KPI and published paths, identity, reader and buyer actions. |

### Supplier workspace and filtered batch review · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | Home.tsx repeated template lookups while typing and offered no way to narrow a batch to the visible products. | Index product search once per catalogue or draft change. Filter the selectable rows while retaining whole-catalogue identity and revision checks. Review.test.tsx and product-workspace.spec.ts cover the distinction. |
| P2 | Product search missed the nameplate product name and link. | productIndex.ts indexes multilingual names and identifiers. The unit test covers German names and the example browser test finds both pumps by type and only P-402 by its link. |
| P3 | Rendering matching products repeated guide and date lookups on each keystroke. | ProductList.tsx reuses indexed bilingual titles, localized dates and unchanged rows. The saved-workspace test verifies a blocked download after a hidden revision changes. |
| P2 | Selecting Home while example files loaded could open the first product after the user had left. | Preserve the latest navigation and keep both examples in Products. The delayed-CSV browser test reproduces the race and checks both products after reload. |
| P3 | Five common starts and pending status were difficult to find. | Added keyboard-accessible shortcuts with exact release versions, separate guide selection, bilingual status counts and an empty-result reset. Checked narrow screens in German. |

### On-demand Claude reviews · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P3 | claude-code-review.yml ran on routine PR updates. claude.yml also allocated a runner for unrelated comments. | Removed automatic reviews and retries. The job checks the new message and its author before checkout. Workflow tests evaluate the real condition with trusted and untrusted messages, and verify events, action pins and supported inputs. |

### Workspace persistence and recovery · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | In Studio.tsx a superseded storage read could disable writes after the next startup succeeded. | useWorkspace.ts applies only the active recovery result. Hook tests cover late failure, blocked upgrades, failed deletion, conflict isolation and pending writes. The browser test backs up unsaved changes with IndexedDB disabled. |
| P2 | An empty failure message could leave the startup or save recovery path without instructions. | useWorkspace.ts supplies a fallback for blank or unknown errors. Hook tests cover retry and a rejected deletion. The browser test aborts a draft write before commit, checks the previous revision in a second tab and reloads the restored backup with its source note and both attachments. |

### Draft changes and undo history · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | Editing, undo and redo in Studio.tsx applied different checks to pending operations. | Guard both paths against stale revisions, reservations and navigation. draftHistory.test.ts checks 30 edits, 150 activity entries, citation restoration, file reuse and failed edits. The browser test changes the URL and clicks Undo before the editor catches up. The old code erased the saved postcode. Back and reload now retain it. |
| P2 | Cloning a large inline file on each edit retained a copy for every undo step. | In draftHistory.ts, copy JSON containers and share immutable strings. Check nested extensions, file replacement and repeated references. Across 73 example environments in Chromium and WebKit, edits matched the previous copies. Undo and redo preserved the content. |
| P2 | Editor.tsx scrolled after focusing an error. A quick Undo could miss the control. | Position the field before focusing it. The collision case in studio.spec.ts now verifies the field stays still and Undo restores the original ID. |

### Shared release search · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | The reference missed DPP and German terms accepted in Studio. Separate filters could disagree about exact revisions. | Both use `releaseSearch.ts`. The frontend unit suite in `frontend/tests/studio-reference.test.ts` checks the generated copy and all 75 current keys, labels and PDF filenames. |
| P2 | The two guides packaged together in IDTA 02001 could drift across clients. | Centralized the companion identity. `catalogue.spec.ts` tests an inconsistent reference separately from a consistent but incorrect PEA identity and verifies saved product recovery. |
| P2 | Cached pages loaded a module as a classic script. New pages could also reuse an outdated filter. | `mkdocs.yml` loads `studio-guide-table.js` as a module. The old `studio-guides.js` URL uses dynamic import for cached pages. Vitest checks the old entry point. |

### Supplier Studio guide registry · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | The v6 endpoint previously returned every installed plan. A staged guide could make a cached client reject the whole catalogue. | `releases.py` selects each immutable set by its reviewed source and plan hashes. `test_studio_releases.py` stages a new guide and compares six responses byte for byte, then checks missing and altered entries. |
| P1 | A direct review could skip the buyer's definition checks for an installed but unreleased source or use a substituted quick start. | `models.py` verifies the release before indexing it and blocks unrecognized staged identities. `test_studio_releases.py` checks direct review, inspection, batch, Buyer ZIP and an ordinary external extension. |
| P1 | Hiding a staged guide could make a shared reference appear unique, allowing delivery against the wrong rules. | Retain staged identities only for disambiguation. Tests block direct, batch and ZIP output, flag prior files on inspection and accept the uniquely identified released guide. |
| P2 | A staged candidate could reject a different full reference when the released guide omitted its template ID. | Use the same reference check for matching and validation. The 02029-1 test accepts a unique reference with a declared ID and blocks overlapping candidates. |
| P1 | One unavailable on-demand plan could suppress every file and the batch manifest. | Distinguish an unavailable plan from a broken registry. Tests simulate missing, damaged and substituted plan streams, verify package contents and compare the two unaffected digests with their reports. |
| P1 | A changed semantic ID could let an incomplete measurement pass as an unknown extension while the plan digest stayed valid. | `releases.py` binds source and plan digests to their validation metadata. Tests change six identity fields, remove a reserved ID and mislabel a quick-start version. The API refuses drift and the offline compiler refuses to publish the affected contract. |
| P2 | A later released guide with no template ID could hide an exact match for a previously accepted product. | Match the browser rule for multiple released candidates. Tests preserve the original AASX, batch, receipt and inspection for an exact match and reject identical, missing and contradictory claims. |
| P2 | The five quick starts lacked browser checks for a changed release or source digest. | The compiler generates `clientRelease.json` alongside the existing pins. The retry test in `catalogue.spec.ts` covers both mismatches and recovers the saved product. |
| P2 | Reading all five quick starts could block a v1 user when a later file was unavailable. | `models.py` caches each quick start independently. The release API tests exercise a missing v2 source, an unreadable plan and a valid compressed file with the wrong contents. |

### Supplier Studio client compatibility baseline · 2026-12-16

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | The v6 contract test compared keys with the current installation. A changed plan under an existing key could pass that check. | `backend/tests/test_studio_published.py` verifies the released v3–v6 client digests and complete quick starts. The retry scenario in `catalogue.spec.ts` changes one digest without changing the guide count, then checks the saved product after recovery. |

### Supplier Studio release search · 2026-12-15

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | A search for `02017 v1.2` also matched v1.1.2 and a pasted key such as `02017@1.2.2` returned no results. | `frontend/src/studio/libraryIndex.ts` compares the release line or exact patch in the guide picker, catalogue and website comparison. A ZVEI release query excludes other identifiers whose file names happen to mention ZVEI. `frontend/tests/published-search.test.ts` checks all 235 releases, 72 on-demand guide keys and 118 Hub rows. |
| P2 | The Hub number `02011-1` did not find the IEC 81346 extension in Studio. The 02001 companion key could not select the assembly. | `published-search.spec.ts` checks the extension, the distinct website and Git versions and the two choices that share an MTP file. The assembly key loads only its own plan. |
| P2 | Pasting `IDTA 02011-1-1` from the specification returned both hierarchy templates. Document revisions can differ from template patches. | Studio and the reference table match specification names separately from release keys. `published-search.test.ts` checks the 90 distinct PDF names and the two cover aliases. `published-search.spec.ts` keeps battery Parts 1 and 4 separate despite a conflicting cover. |
| P2 | The reference table treated the space in `Sensor 4.0` as a version separator and hid 02029-1. | `docs/javascripts/studio-guides.js` recognises the series title. `studio-reference.test.ts` compares the rendered rows to Studio for spaced titles, explicit versions, document revisions and battery parts. |

### Classic editor template selection · 2026-12-15

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | A delayed response could replace the active search results, including when clearing a query or switching between published and deprecated templates. A late cache refresh could also issue an outdated request. | `frontend/src/hooks/useTemplateList.ts` hides old choices during the debounce, aborts superseded list reads through `frontend/src/services/api.ts` and ignores late completions. Hook tests cover errors, refresh, manual reload and unmount. Chromium and WebKit released six held connections when the query changed. |
| P2 | The selector marked two directories as current when they shared the same name. The test helper accepted stale cards after a fixed delay. | `frontend/src/components/TemplateSelector/index.tsx` checks both name and publication status. The Playwright page object waits for a settled result or reports a load error. `template-search.spec.ts` covers late responses, keyboard selection, both status filters and recovery from a 503 without clearing the cache. |
| P2 | Long names and controls extended beyond the panel at 320 pixels. Secondary text was hard to read. | The selector rules in `frontend/src/App.css` wrap controls and metadata, improve contrast and preserve focus outlines. At 320 px the browser test requires visible results and checks both the panel bounds and internal overflow. |

### Supplier Studio release index and onboarding · 2026-12-15

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | The README suggested a shell OIDC setting that the literal in `docker-compose.yaml` overrides. | The README, configuration and API guides document the unauthenticated development ports, explicit override and gateway requirements. Compose configuration was checked with the auth profile enabled. |
| P2 | Desktop instructions still described 17 choices. The GitHub landing page did not distinguish guides from file and buyer checks. | `backend/scripts/build_studio_reference.py` joins the installed pins to their source digests offline. The test compares every release directory, specification and result totals. The local pump handoff verified the product digest and reopened a buyer ZIP in another workspace. |
| P2 | Searching for Hub identifier 02011-1 in the public index missed the IEC 81346 release. | The search test now distinguishes the two 02011 lines, checks 02099 and verifies the linked specification and version. The [release notes](docs/features/supplier-studio.md#where-the-idta-lists-differ) explain the two aliases, five deprecated lines and missing 02021 version. |
| P2 | The generated documentation table hid results on narrow screens. | `docs/javascripts/studio-guides.js` and `docs/stylesheets/studio.css` add filtering, mobile labels and keyboard access. Tested the built site in Chromium and WebKit, including 320 px, dark mode and a script-free table with all 150 links. |
| P3 | The pending link note omitted when to apply edits before adding a calendar row. | `docs/features/supplier-studio.md` distinguishes editing another field in place from changing views. Chromium, Firefox and WebKit kept the applied link on the correct row through Add, Undo, Redo and Review. |

### Supplier Studio published guides · interfaces and engineering data · 2026-12-15

The [interface and project guide](docs/features/supplier-studio.md#connect-an-asset-interface) explains how to work with device descriptions, calendars and AutomationML. The v6 client offers 77 choices across 75 published major/minor lines in the pinned catalogue. `backend/tests/test_studio_catalogue.py` matches each newest patch to a non-sample source file by SHA-256. The v5 client keeps all 58 earlier choices.

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | **All fields** treated the 02067 calendar and 02075 project as ordinary documents. | Both views use the file binding from `guideTree.ts`. `published-files.spec.ts` checks attachment, link and media handling across views. `published-engineering.spec.ts` checks all 21 relationships before confirmation and a case-only mismatch. |
| P2 | Undo could leave a pending link on the wrong file. An unusable address could be saved. | `FileField.tsx` scopes pending work to the current file. `ExternalLink.tsx` checks the original authority and a parsed URL without contacting the host. `published-files.test.tsx` covers same-name replacement, unrelated edits and malformed addresses. |
| P3 | A stored AutomationML media warning could mark a valid address invalid. | `ExternalLink.tsx` now separates the stored file description from the current input error. Browser tests check the transition to a malformed URL, correcting the address and then correcting the media. |
| P3 | A rejected save could label the URL invalid, and a successful link could leave the picker in error. | A draft rejection describes **Apply link**. The previous attachment error clears on success. Component and browser tests cover the error states, including a retry with an unchanged address. |
| P2 | An extension pointing at a foreign target whose final key matched its own name could falsely block a valid 02017 package. | `guide_bindings.py` resolves the reference type and ordered keys against the current endpoint before adding a cycle edge. Both AASX formats reopen unchanged in twelve regression cases for `oneOf` and `allOf`. A true local cycle still fails. |
| P2 | Unbounded integer inputs could count as complete with a fractional or negative value outside the datatype. | `guideIntegers.ts` and `guide_integers.py` check declared integer types for properties and both range endpoints. Tests exercise precise 64-bit limits, optional endpoints, the unsigned-short ceiling and zero. |
| P3 | Pasting 5,000 leading zeros could cause a generic model error during package review. | Both clients now count the original digits on fixed-width integers. The field stays editable. Tests verify the exact property and range paths with both engines, signs at the limit and an unaffected unbounded integer. |
| P2 | A keyboard user returning to a scheme picker or an imported AutomationML file could miss its warning. | `SchemeInput.tsx`, `FileField.tsx` and `ExternalLink.tsx` associate the visible message with each affected control. Browser tests read the accessible descriptions before and after repair, including the 1,000-definition picker. |
| P1 | An optional `referredSemanticId` could hide a second 02017 protocol or a missing endpoint from the server. It could also prevent delivery of an otherwise valid interface. | Both layers match guided field targets by reference type and a nonempty sequence of ordered keys. Imported annotations survive the round trip. Regression tests also exercise multi-key targets, reversed paths and changed key types. Server tests cover three releases, both formats, missing and conflicting URIs, a general WoT identifier with no protocol, and capability roles. |
| P3 | Closing **Open file** left the import running and could trigger a later digest calculation. | The dialog cancels the file, ZIP or draft request, and the lookup checks the abort signal before reading and hashing. Playwright observes the three abort events. Vitest checks that no digest starts after cancellation. |
| P1 | A valid HTTP interface named `InterfaceTemplateForMQTT` or `InterfaceTemplateForMQTT_01` failed delivery. Another interface could mask an incomplete protocol binding. | `guide_bindings.py` and `guideBindings.ts` use the interface semantic ID and the binding URI from 02017 Tables 2 and 3. Tests exercise both names, all three releases, both formats, conflicting URIs and a missing identifier alongside valid interfaces. |
| P2 | Selecting the same scheme again replaced the original reference and discarded its optional `referredSemanticId`. | `SchemeInput.tsx` now closes the picker without writing a change. The Chromium test compares all 40 saved references including the imported metadata. |
| P3 | Leaving the AutomationML panel left its inspection request running. | `PlantLinks.test.tsx` checks the actual fetch signal when the panel closes. The UI cancels its request and ignores later responses. |
| P1 | An imported 02017 definition named `basic_sc` could describe a different mechanism. Binding by name rejected the supplier’s valid declaration. | Bind security definitions by semantic ID, preserve the original name and require the matching mechanism. Tests cover exact and numbered collisions across all three releases in the browser model and both AASX formats. |
| P2 | A synthetic interface with 1,000 definitions and 40 references mounted 40,040 options. | Reuse the reference map and render 20 results at a time above 20 choices. Chromium and WebKit retained all five keys, committed only the selected reference and restored focus after cancellation. Playwright checks clear, Undo, Redo and a selection on the last page. |
| P3 | The AutomationML picker indexed a whole project before applying its 2,000-element limit. | Stop indexing on the first excess element after safe XML parsing. Full delivery still checks later IDs. The upload envelope and the project index stay separate so the attachment check retains no XML tree. |
| P1 | 02017 could reject a valid custom scheme on its own and then accept an empty one next to a standard scheme. An interface could also refer to the wrong definition after an endpoint was renamed. | The binding and validation modules check the mechanism, semantic context and all five keys. `test_studio_interfaces.py` and `test_studio_schemes.py` cover the three published releases, both serializations, cycles, cross-interface references and renamed targets. The browser test in `published-interfaces.spec.ts` selects a valid custom definition and preserves the incomplete one for correction. |
| P1 | Importing a CAN form with an empty offset and a supplied length could pass the pair check. Fractional numbers looked valid in fields that require whole numbers. | The editor and service check both supplied values and the integer lexical form. Regression cases cover CAN identifiers and alternatives in 02017 and energy loss and tiny negative inputs in 02076. |
| P1 | Reordered 02075 list members can leave references pointing at another property. A mismatched project declaration could go unnoticed. | `plant.py` checks the list index, actual property name, CAEX version, element and attribute owner. The project tests cover both formats, malformed XML and repeated identifiers. The browser checks that an external URL stays unvisited and an unknown media type remains absent. |
| P2 | Long project identifiers overflowed a narrow WebKit view. A large interface could produce long, repetitive help text. | `PlantLinks.tsx` shows the full ID below each bounded selector. `PublishedFields.tsx` lists each alternative once. Browser checks cover selection at 320 px and explicit confirmation before linking. |

Opening the exact 02035-6 source previously ended with an import error and no way forward. The package still fails inspection. `Inspect.tsx` now offers a separate blank guide after the browser verifies the pinned bytes. `published-guides.test.ts` covers altered files, service mismatches and unrelated errors. A local walkthrough used the upstream AASX, a renamed copy and a single-byte change.

Engineering files have separate calendar and CAEX envelope checks. They cannot satisfy an embedded artwork requirement. External files, endpoint behaviour and scheduling semantics need independent verification.

### Supplier Studio published guides · linked assets and capabilities · 2026-12-15

The [linked asset guide](docs/features/supplier-studio.md#link-assets-and-describe-capabilities) covers the 02001 template choice, self-managed assets, relationships, change events and capability constraints. The v5 client can select 58 guides across 56 current lines. Earlier clients keep their original guide sets.

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | 02036 accepted whitespace in an observed model path. The browser flagged the draft while delivery returned bytes. | `backend/app/services/studio/published.py` checks each key, including values containing only spaces and pasted byte order marks. `test_event_paths_must_have_nonblank_keys_at_every_depth` checks valid input and rejection at the root, middle and leaf in both AASX formats. |
| P1 | A blank imported 02019 probability could skip its code list. | `published.py` and `guideTree.ts` check a supplied choice before testing whether it is blank. The 02019 tests cover omission, spaces, byte order marks and valid choices. Both formats also reject missing required text in 02012, 02019, 02029-1 and 02036. A nonblank translation still counts. |
| P1 | Renaming 02021’s rack or moving part could hide the conflict between its numeric type and text choices. | `backend/scripts/build_studio_guides.py` pins both concept spellings to the reviewed source. `published.py` and `guideTree.ts` match them within the correct parent. `test_moving_part_conflict_follows_renamed_rack_members` also exercises an unrelated vendor concept. |
| P1 | The 02001 source mixes two templates and four populated examples. A repeated identifier or conflicting definition can mislead buyers. | `Inspect.tsx` requires a template choice. `studio_guide_sources.py` records omissions against exact source hashes. `test_studio_published.py` covers strict definition checks, role qualifiers and independent reader differences. |
| P2 | Large imported entities mounted two controls per specific ID and filled the preview with the entire list. | `useEntryPage.tsx` pages IDs and ordered reference keys. `LinkedFields.test.tsx` exercises 5,000 IDs and a list index crossing a page boundary. `published-imports.spec.ts` verifies focus and the saved review payload on a narrow screen. |
| P2 | Typing a multi-part template number could load an earlier matching part. | The selector waits for a unique match. The browser tests enter 02031 and pause before completing 02031-2. |

### Supplier Studio linked assets · follow-up review · 2026-12-15

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P2 | After manually paging back, **Next missing field** could focus the page selector and leave the incomplete ID or reference key hidden. | `PublishedFields.tsx` sends a fresh request to the target row. `useEntryPage.tsx` reveals its first incomplete entry before focus moves. Chromium failed on ID 41 and key 22 before the fix. Both pass after paging away, including an intervening edit and ordered readback in `published-imports.spec.ts`. |
| P2 | Required event details and inconsistent imported roles lacked machine-readable feedback. | `LinkedFields.tsx` marks direction and event state as required and conflicting roles as invalid. `published-assets.spec.ts` requires blank choices without native form constraints. `published-imports.spec.ts` checks the role explanation, correction and saved qualifier. |

### Supplier Studio published guides · battery and document handoff · 2026-12-15

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | An unconfirmed inline file could disappear during a sibling edit or move to the wrong field after history navigation. | [PR #401](https://github.com/hadijannat/idta-submodel-editor/pull/401) scopes staged bytes to their target and resets uncertain selections. `published-inline.spec.ts` exercises removal, undo, nested repetitions and cancellation. |
| P1 | Invalid source definitions and incompatible definitions across battery parts could be hidden during assembly. | The original digest and exclusions remain visible. Explicit comparison protects existing definitions. `published-battery.spec.ts` checks the combined seven-part record. The buyer’s unchanged-definition rule still blocks conflicting packages. |

### Supplier Studio published guides · batch 1 · 2026-12-15

The release index now includes 12 additional published lines and the five existing guides. Both the standard editor handoff probe and a fresh guided product are checked independently. The buyer ZIP count for unchanged classic samples moves from 46 to 43 of 75 after enforcing the additional rules. This documents three more template blockers on synthetic inputs (02031-2, 02046 and 02099-1). The 12 new guided examples passed both AASX formats with BaSyx and exact receipt checks.

| Priority | Finding | Resolution and evidence |
| --- | --- | --- |
| P1 | A mismatched service could silently drop a saved product’s rules. | `api.ts`, `guidePins.json` and `useGuide.ts` check the installed set and selected bytes. `catalogue.spec.ts` and `published.spec.ts` cover partial sets, damaged downloads, preserved drafts and retry. The original and v2 routes retain their contract. |
| P1 | A name match outside the declared group or a changed code could look complete. | `published.py` checks each parent and repetition. `test_studio_published.py` covers misplaced fields, types, declarations, list items, coded values, strict definitions and buyer ZIP reopen for each plan. |
| P2 | Reader order in default IEC 61360 value lists obscured real differences. Float and time spelling differences were difficult to diagnose. | `delivery.py` compares complete pairs as a set with duplicate counts, preserves ordered keys and reports numeric and time differences. Negative cases still block strict requests. |
| P2 | Extra guides changed keyboard focus and hid imported extensions. | `Editor.tsx` retains **All fields** for imported data. `studio.spec.ts` checks the final remaining add action from an assembled product. `published.spec.ts` exercises field recovery, supplier parameters, an anonymous list and independent runs on a narrow German screen. |
| P2 | An imported list could invert the template’s order semantics. Blank second entries in a required series could look complete. | `published.py` and `guideTree.ts` compare effective list ordering with the default of true. The guide counts every present required repetition. Tests cover inverse and omitted flags, adding, clearing and removing a second software module, and a definition conflict that preserves the draft. |
| P2 | A large imported run history mounted thousands of form rows. Typing a number could download an intermediate match, and opening an exact original loaded the same plan twice. | The editor shares one active tree, pages siblings, indexes field search on demand, defers inferred selections and keeps the verified plan on template import. Tests cover incremental typing, navigation through 82 runs and a late required value. |

Local checks include the repository generators on Python 3.11 and 3.14, both backend suites, frontend lint, types, tests and build, the default Chromium suite, targeted Firefox and WebKit workflows, production Compose, the packaged macOS service and strict docs. Checks use synthetic data. Recipient systems, certification and business constraints outside the implemented template rules remain outside this review.

### Supplier Studio catalogue review on 2026-12-15

Scope covers `feat/studio-idta-catalogue` against `f7f6445`. The [walkthrough](docs/features/supplier-studio.md) describes the two guided releases and how to reproduce both inventories.

| Severity | ID | Finding | Resolution |
|---|---|---|---|
| P1 | CAT-001 | Selecting a release could drop the patch on transition to the classic editor. A production build without a URL also tried the development service. | `frontend/src/components/TemplateSelector/index.tsx` and `hooks/useSubmodelForm.ts` require matching name, status and version. `services/api.ts` defaults to same-origin in production. A local deployment verified 233 exact schema links and disabled two unreadable releases. A mismatched response and an absent release are covered in `catalogue.spec.ts`. |
| P1 | CAT-002 | A blank optional group, an unrelated property or a different standard key could be mistaken for buyer data. | `backend/app/services/studio/models.py` and `delivery.py` check the specific template groups, cardinalities, values, names and semantic references. Empty data is advisory unless explicitly requested. `backend/tests/test_studio_catalogue.py` reopens JSON and XML packages, including zero and all six unit choices. |
| P2 | CAT-003 | Repeated process fields made a corrective action ambiguous. The upstream quantity examples leave units unspecified. | `frontend/src/studio/guided.ts` translates both model and template paths to the exact field. `Fields.tsx` adds a unit reference only after selection and preserves unfamiliar supplemental data. Chromium verified repeat focus, leading zeros, translations, 19 variables, reload and a matching buyer ZIP. |
| P2 | CAT-004 | Family names, website states, sample files and earlier patches can lead to incorrect support claims. | `backend/scripts/build_studio_catalogue.py` checks pinned file hashes and records independent inspection, classic and ZIP results. `libraryIndex.ts` and `TemplateLibrary.tsx` distinguish release lines and sources, restrict guided choices to exact matches and verify local file bytes without uploading. |
| P2 | CAT-005 | A partial rollout could supply the older three-guide API or fail to load the release list. | `frontend/src/studio/api.ts` detects a mismatched service before loading drafts. The release list loads separately with retry and a return path to the guides. Browser tests simulate both conditions. |
| P2 | CAT-006 | Opening field help for an imported property named `constructor` could throw. | `frontend/src/studio/Fields.tsx` checks guide value types. Render tests exercise inherited names and real guidance. |
| P2 | CAT-007 | The general duration checker accepted fractional seconds beyond IDTA 02066 Table 1. A measured zero written as `PT0S` changed in BaSyx. | `models.py` and `guided.ts` enforce the 12-digit limit. Field help recommends `P0D`. Strict comparison still rejects changed values. Tests cover both sides of the limit in four formats and strict read-back. |
| P2 | CAT-008 | An independent reader difference could point at a sorted submodel index. Repeating **Fix** after a search could hide the input. | `delivery.py` maps root indices back to the original order. `guided.ts` handles the environment prefix and `Editor.tsx` remounts the field search on each requested correction. Browser tests repeat the repair and preserve the original duration until the supplier changes it. |
| P3 | CAT-009 | Loading metadata after the view chunk delayed the first search. Reopening requested it again. | `LibraryDialog.tsx` requests data on first open, caches only valid public metadata for the page and mounts the search after the dialog opens. Tests cover retry, reopen and keyboard focus. |
| P1 | CAT-010 | The static CI server returned the HTML entry page for same-origin API requests. | `.github/workflows/_e2e-runner.yml` serves the production artifact with the existing Vite proxy and checks the settings response as JSON. All 11 smoke tests passed locally on the original failed run’s artifact with the proxy. No timeouts or assertions changed. |
| P2 | CAT-011 | Exact-release checks blocked manual directory selection when the repository index was disabled. | `App.tsx` and `useSubmodelForm.ts` accept absent metadata only for manual selections from unindexed listings. Browser tests distinguish this fallback from an exact handoff with missing or mismatched metadata. |
| P2 | CAT-012 | Whitespace could hide a translated material value. The field guide also rejected XML decimals ending in a point. | `Editor.tsx` skips blank display candidates without changing stored translations. `Fields.tsx` offers an explicit edit for the AAS checkers. The Chromium buyer journey exercises both paths. |
| P3 | CAT-013 | A failed catalogue script could stay unavailable even after a retry in the same tab. | `LibraryDialog.tsx` includes the view with Studio. The release data still loads on demand. The browser test checks a 503, invalid data, recovery, all five guides and the original form entries. |
| P3 | CAT-014 | Choosing **Remove trailing point** left the keyboard focus on the document. | `Fields.tsx` returns focus to the corrected decimal input after a successful edit. The buyer journey checks the value and the focus. |
| P2 | CAT-015 | Two HTTP tests checked the local copy of a submitted value. Those assertions could miss service-side edits. | `backend/tests/test_studio_catalogue.py` now calls the service with the original object and checks the full input against a deep copy after rejection. A local mutation check detected a changed key and both duration rewrites in each of two process variables. |
| P1 | CAT-016 | During a service-first rollout the earlier Studio client received two unfamiliar guides and opened a blank product chooser. | `backend/app/routers/studio.py` preserves the three original guides by default and serves five for `guides=v2`. `frontend/src/studio/api.ts` rejects missing or unexpected guides before editing. The same saved Nameplate produced an identical AASX with two attachments across upgrade, recovery and rollback in Chromium and WebKit. |
| P2 | CAT-017 | Three semantic IDs in IDTA 02034 JSON 1.0.1 differ from the printed specification. A receiver using the PDF could miss the material record, base unit or industry. | `material.py` matches the affected references. Studio shows both spellings during inspection and review and records them in the buyer ZIP. JSON and XML tests check preservation and reject a substituted field ID. |
| P3 | CAT-018 | Single-product checks could miss a comparison displayed on the wrong batch row. | A mixed Chromium, WebKit and Firefox scenario verifies the comparison stays on the material record when filtering. A backend test checks the matching file hashes and separate comparisons in the ZIP manifest. |
| P2 | CAT-019 | Selecting the first matching digest concealed other original names and could imply an unverified origin. | The release check lists all exact matches. **Find by local file** compares all releases on this device, labels samples and deprecated releases, opens the selected patch and restores the current search. Automated tests cover multiple names, changed bytes and no upload. |
| P3 | CAT-020 | A test limited to two aliases in one release could miss a discarded patch. The catalogue test file was also growing. | `release-identity.spec.ts` groups the file checks and uses the identical 02016 v2.0 and v2.0.1 originals. Both exact release links, unchanged filters, CSV bytes and keyboard focus are covered. |
| P3 | CAT-021 | The result count used the plural for one release or website entry. | `TemplateLibrary.tsx` now renders singular labels in English and German. Catalogue and keyboard checks cover the change. |
| P3 | CAT-022 | Clearing a pending file lookup tried to return keyboard focus while the picker was disabled. | `OriginalFiles.tsx` now restores focus after the picker is enabled. The browser test clears a deferred read with Enter, chooses a new file and verifies that the earlier failure cannot replace the new result. |

Verification from the isolated Compose project and the packaged Mac service used the same pinned upstream snapshot. Python 3.11 and 3.14 each passed 1,894 checks with 23 skips. Frontend lint, type check, 695 unit tests, production build and strict documentation build passed. The full default Chromium run passed 177 tests with 14 skips and no retries, including all 48 Studio cases. All 48 Studio cases also passed in WebKit and Firefox. The 12 catalogue and file identity cases passed in the mobile Chrome and mobile Safari profiles. Chromium, WebKit and the packaged service each matched every one of the 738 original files across 235 releases with no lookup requests. The workflow lint, helper tests and Java 17 bridge tests also passed. Additional browser walkthroughs covered Chromium, WebKit and Firefox. The guided samples establish local reader agreement for those cases. Customer import and certification remain separate checks.

### Supplier Studio review on 2026-12-14

The review covers `feat/supplier-studio` against `1e5d8c2`.

| Severity | ID | Finding | Resolution |
|---|---|---|---|
| P1 | ST-001 | In the dual-entry production build, `frontend/src/main.tsx` loaded the classic editor stylesheet for the Studio route. Both variants of the Review button label were visible and the editing layout collapsed. | Split the lazy entry points. Added a layout assertion to `frontend/e2e/suites/suite-11-supplier-studio/studio.spec.ts` and repeated the workflow against the nginx production image. |
| P1 | ST-002 | Downloading a package without reopening it could hide a lost attachment or a model change. An empty File can have different requirements for AAS 3.0 and 3.1. | `backend/app/services/studio` checks the selected model, reopens the bytes and compares models and attachment hashes. `backend/tests/test_studio.py` exercises both targets, mismatched files and reader failures. Studio never invents media types. |
| P1 | ST-003 | A field inside a nested collection could satisfy a product-level buyer requirement. | The paths in `backend/app/services/studio/delivery.py` and `frontend/src/studio/model.ts` distinguish product fields from contact details, marking fields and unrelated descendants. Regression tests include a nested serial number. |
| P1 | ST-004 | Another tab could change the saved catalogue after review, leaving an approval for an older revision. | `frontend/src/studio/storage.ts` compares saved product keys and revisions before review and release. Browser tests restore a conflicting product from another tab and check product, report and batch downloads. |
| P1 | ST-005 | Reusing an attachment in many products could allocate a very large request. Uploads could reach the multipart parser before a size check. | `frontend/src/studio/api.ts` bounds the UTF-8 request before assembly. `backend/app/routers/studio.py` bounds incoming streams, limits concurrent batches and checks for cancellation between products. Tests exercise large repeated files, request limits and retry headers. |
| P2 | ST-006 | A write conflict on one product could block unrelated saves. A rejected delete could hide a saved draft. | `frontend/src/studio/Studio.tsx` and `storage.ts` coalesce queued edits, preserve unrelated preferences and keep failed deletions visible. Automated checks cover stale tabs and recovery. |
| P2 | ST-007 | Ambiguous separators, stale import results and mismatched source types could mislead a supplier. | `backend/app/services/studio/sources.py` and `frontend/src/studio/ImportData.tsx` require explicit separator selection when necessary, reject mismatched inputs and lock changes during import. Tests cover ambiguous CSV, attachments and PDF handling. |
| P2 | ST-008 | Insecure remote hosting could leave the workspace unusable. Font attribution, mobile report actions and target selection needed clarification. | The entry screen explains secure origins. Production and desktop builds include the Inter licence. Browser checks cover context errors, German field search and mobile report access. The guide explains JSON target selection, local storage and private files. |
| P1 | ST-009 | Loading a PDF renderer changes Pillow's process-wide handling of incomplete images. A truncated JPEG passed when the full test suite loaded that renderer. | `backend/app/services/studio/safety.py` checks the original JPEG end marker before decoding. A regression test runs both decoder settings and confirms the setting remains unchanged. |
| P1 | ST-010 | Valid PNG checksums did not guarantee readable pixels for a required logo. | `backend/app/services/studio/safety.py` checks the compressed rows and filters in bounded blocks and decodes the image. Tests cover rejected uploads, reviews and delivery, Adam7, split chunks and wide images. |
| P1 | ST-011 | Repeated attachments were persisted in every draft before the batch request limit applied. | `frontend/src/studio/storage.ts` stores each attachment by SHA-256, with references updated in the same transaction. Chromium covers a 100-row import, smaller retry, reload, deletion, identical bytes and upgrades from both earlier schemas. |
| P2 | ST-012 | Two tabs could propose different rules for the same buyer and version. | `BuyerDialog.tsx` now waits for the profile transaction before applying a request. A two-tab test verifies unchanged rules after conflict and reload. |
| P1 | ST-013 | An extensionless attachment could skip inspection despite declaring a recognized media type. | `backend/app/services/studio/package.py` and `safety.py` use the package declaration as well as the filename. `delivery.py` preserves unknown supplementary files with a warning and blocks them for required artwork. Tests cover readable and invalid extensionless logo data, saved declarations and multiple markings. |
| P1 | ST-014 | A spreadsheet preview could disappear before a conflicting mapping and its products were saved. | `Studio.tsx` now publishes the import after the transaction succeeds. `storage.ts` distinguishes mapping conflicts from stale revisions. Two-tab tests rename the mapping, verify both products and save another edit after retry. |
| P1 | ST-015 | A large catalogue could exceed the peer ID limit even if the selected products had unique IDs. | `frontend/src/studio/api.ts` sends only distinct matching IDs outside the selected products. Tests cover 1,768 drafts, collisions across roles, batch review and buyer ZIPs. |
| P2 | ST-016 | Pending reports could outlive their review, while a failed file write could discard verified batch results. | `Review.tsx` checks the active request before saving or printing. Component tests exercise a format change during verification, write failures and retry after a stale catalogue. |
| P2 | ST-017 | Pillow could raise an uncaught metadata error and cancel other rows in a batch. | `safety.py` turns decoder size errors into input feedback. An API test exercises valid and oversized metadata in the same workflow. |
| P2 | ST-018 | Suppliers could lose an explicit separator choice and have trouble reopening a large mapping or finding a file issue. | `ImportData.tsx` offers a new parse after detection and accepts its own bounded JSON. `Fields.tsx` matches range bounds and protects in-flight file replacements. Browser tests check keyboard focus, pending links, stale downloads, mobile printing, storage upgrades and mapping recovery. |
| P2 | ST-019 | Disabled controls left a scrollable import list unreachable from the keyboard. | Mapping and preview regions now have names and keyboard focus. Chromium verifies Page Down on both and tests the controls during a delayed mapping read. |
| P2 | ST-020 | A PDF renderer can enable permissive image decoding for the process. | PNG metadata limits apply independently of decoder mode, with tests for compressed text, international text and profiles. |
| P2 | ST-021 | Product checks and update previews repeatedly scanned the entire catalogue. | Each view indexes identifiers once while preserving duplicate and cross-role checks. Oversized conflict lists return recovery advice. |
| P1 | ST-022 | Using Back during a slow spreadsheet update exposed a draft whose next edit could be overwritten by the pending import. | `Studio.tsx` reserves affected drafts through publication. Import and deletion dialogs stay open during history navigation. Chromium holds an IndexedDB write open, uses Back and Escape, then verifies the saved state after reload. |
| P2 | ST-023 | The marking removal test could pass after deleting the wrong row. | The browser test checks that the original file disappears, one marking remains and its URL field starts empty. |
| P2 | ST-024 | A deletion conflict with another tab could be invisible after Back landed on a different product. | The conflict message names the affected product independently of the visible draft’s save state. A two-tab test verifies the other tab’s saved change survives. |
| P2 | ST-025 | A late buyer save could open product creation over a newer spreadsheet after Back and Forward. | `Studio.tsx` detects navigation even when the URL returns to the original location. It keeps saved settings without replacing the current dialog. The browser test completes the import and reloads both records. |
| P2 | ST-026 | After closing a dialog in WebKit, keyboard users could lose their place. | `dialogTrigger.ts` focuses the invoking button before the dialog opens. The browser tests check focus after closing a datasheet, cancelling New product, closing History and dismissing a keyboard-opened review. |
| P2 | ST-027 | The mobile browser tests looked for desktop-only navigation and review controls. At tablet widths the save status and Products button also lost their accessible text. | `studio.spec.ts` uses the Studio home action, the visible file picker and the header review action. `studio.css` keeps compact labels in the accessibility tree. |
| P2 | ST-028 | Deleting a draft or adding the last available template removed the button needed for focus return. | `ui.tsx` puts focus on the resulting page heading when focus would otherwise return to the body. The browser tests exercise both operations and a surviving button. |
| P2 | ST-029 | Switching products cleared a deletion warning while its revision conflict persisted. | `Studio.tsx` retains dismissible deletion warnings by product, independently of dialog errors. The test switches products, dismisses the notice and checks that the affected product still reports its conflict. |

#### Verification

- Chromium on the production image confirmed the source value, recovered the draft after reload, reopened the checked AASX byte for byte, and exercised buyer rules, duplicate identifiers and batch delivery.
- The standalone Mac application and Chromium and WebKit exported identical AASX bytes for the revised example with 35 concept descriptions and two embedded images. This checks the example and the readers used here. Customer import and certification remain outside the test.

### Digital Nameplate v4.0 regression review on 2026-12-14

The review covers `fix/digital-nameplate-v4-regressions` against `5d8ca46`.

| Severity | ID | Finding | Resolution |
|---|---|---|---|
| P1 | NP-001 | The tests in `frontend/e2e/suites/suite-01-core-editing`, `suite-02-validation` and `suite-08-passport-mode` used obsolete fields or incomplete addresses. The Chromium suite reported 34 failures. | Select published Nameplate 4.0 explicitly, validate the required address, and check exported values and specific validation errors. Use Carbon Footprint 1.0.3 for required lists and value lists, and the editor's PCF activity extension for integer input. |
| P2 | NP-002 | The wrapper in `frontend/src/components/PassportMode/PassportMode.css` measured zero by zero, so a rendered passport produced a zero-byte PNG. The old browser check only verified its filename. | Give the wrapper a measurable box. Reserve padding in the image dimensions in `utils/exportImage.ts` and reject empty captures. Decode the download in Chromium and verify its dimensions and content. |

#### Verification

- The full default Chromium suite ran with one worker and retries disabled. All 34 previously failing cases passed. Of 143 cases, 129 passed and 14 skipped in CSV import, ECLASS lookup and PCF calculation.
- Frontend lint, type checking, 609 unit tests, the production build and the strict documentation build passed.
- All three core Compose services started in an isolated project. The frontend and backend health endpoint responded. Local PNG downloads succeeded for Nameplate, Carbon Footprint and generic cards.

### Review: 2026-02-28 - PR #51 Deployment/Ops Reliability

- Reviewer(s): Deployment Officer Reviewer (Codex)
- Branch/PR: `pendar/adoption-roadmap-batches` / #51
- Scope: Compose profile correctness, CI guardrails, docs-command consistency, startup ergonomics, protected-branch policy effects
- Summary: Identified one profile-level startup break and three deploy/ops reliability gaps in workflows/docs; all remediated in owned files.

#### Findings

| Severity | ID | Area | File/Path | Description | Fix | Status |
|---|---|---|---|---|---|---|
| P1 | DO-001 | Compose Profiles | `docker-compose.yaml` | `docker compose --profile plc config` failed because `plc4x-bridge` depended on `basyx-aas-server`, but BaSyx services were only in `dataspace` profile. | Added `plc` profile membership to `basyx-aas-server` and `basyx-registry` so PLC profile resolves dependencies. | Resolved |
| P2 | DO-002 | CI Guardrail | `.github/workflows/ci.yml` | Conformance fixture enforcement was hardcoded to `main`, making branch policy brittle and misaligned with non-`main` protected/default branch setups. | Made required-target branches configurable via `CONFORMANCE_REQUIRED_BRANCHES` (repo var), with default-branch fallback. | Resolved |
| P2 | DO-003 | E2E Stability | `.github/workflows/e2e-tests.yml` | Fixed sleeps (`30s`/`120s`) for profile stack startup were timing-sensitive and caused flaky E2E readiness. | Replaced sleeps with `docker compose ... up -d --wait --wait-timeout ...` and added `down --remove-orphans`. | Resolved |
| P3 | DO-004 | Docs Consistency | `docs/features/dataspace-publishing.md` | Dataspace guide still claimed GHCR login was required although compose now uses public image names. | Updated docs to remove GHCR login requirement and align startup commands. | Resolved |

#### Verification

- Backend tests: Not run (scope limited to compose/workflows/docs).
- Frontend tests: Not run (scope limited to compose/workflows/docs).
- E2E/tests: `docker compose config` sanity checks passed for default, `magic-import`, `auth`, `dataspace`, `plc`, and `dataspace+plc` profile combinations.
- Docs: `mkdocs build --strict` passed.

#### Follow-ups

- If additional protected branches are used (for example `release/*`), set repository variable `CONFORMANCE_REQUIRED_BRANCHES` to a comma-separated branch list.

### Review: 2026-11-10 - Form Generation From Template, JSON And Specification PDF

- Reviewer(s): Claude Code
- Branch/PR: `hadi/charming-curie-risrm6`
- Scope: Template discovery and version selection, AASX-to-form parsing, requirements stated in template JSON and specification PDF, validation, export of filled forms, form UX
- Summary: Measured against all 74 templates of `admin-shell-io/submodel-templates` (66 published entries including template parts, 8 deprecated). 54 of 56 published template folders loaded an outdated release, most requirements a template declares were ignored, and several defects blocked export of ordinary forms. All findings below are remediated except the listed follow-ups.

#### Findings

| Severity | ID | Area | File/Path | Description | Fix | Status |
|---|---|---|---|---|---|---|
| P0 | TR-001 | Template selection | `backend/app/services/fetcher.py` | The first version folder and the shallowest AASX were chosen, so 54 of 56 published templates loaded their oldest release (Digital Nameplate 3.0 instead of 3.0.3, Asset Interfaces Description 1.0 instead of 1.2.1). | New repository index (`template_repo.py`) resolves the newest release; the per-directory fallback searches newest folders first. | Resolved |
| P0 | TR-002 | Export | `backend/app/services/hydrator.py` | Export failed with an AAS constraint violation after adding an item to a list of collections (for example a second marking on the nameplate). | List items are cloned detached from their parent. | Resolved |
| P1 | TR-003 | Parser | `backend/app/services/parser.py` | `valueType` was emitted as a Python class name (`<class 'str'>`), so every Property was a text input, XSD bounds never applied and downstream tools saw unknown types. | XSD names (`xs:date`) are emitted; values are serialized in their lexical form. | Resolved |
| P1 | TR-004 | Requirements | `backend/app/services/parser.py` | Only cardinality was read from qualifiers. Allowed values, ranges, required languages, either/or groups, example and default values, form hints, IEC 61360 value lists and value formats were ignored. | `template_constraints.py` reads them; validation and the form apply them. | Resolved |
| P1 | TR-005 | Requirements | `backend/app/services/parser.py` | Format standards named in specification text (ISO 3166-1, ISO 639, ISO 4217, ISO 8601, IEC 61406, RFC 2046) had no effect. | `format_rules.py` recognises them; mismatches are warnings. | Resolved |
| P1 | TR-006 | Specification PDF | `backend/app/services/fetcher.py` | The PDF and JSON published with a template were never used or offered. | PDF rows are extracted (`spec_pdf.py`), matched to the form (`spec_notes.py`) and shown per field; PDF, JSON and AASX can be opened from the editor. | Resolved |
| P1 | TR-007 | Template selection | `backend/app/services/fetcher.py` | Multi-part templates exposed only their first part (1 of 7 for the Digital Battery Passport); Digital Product Passport could not be opened at all. | Every part is a template entry. | Resolved |
| P1 | TR-008 | Lists | `backend/app/services/validation.py`, `frontend/src/components/AASRenderer/ListField.tsx` | A list declared `[0..1]` or `[1]` was limited to one item, in the form and on validation. | The list's cardinality is no longer used as item bound. | Resolved |
| P1 | TR-009 | Parser | `backend/app/services/parser.py` | `SMT/SMT/Cardinality` (Control Component templates) was not recognised, making optional elements mandatory. | Qualifier types are matched by family. | Resolved |
| P1 | TR-010 | Export | `backend/app/services/hydrator.py` | `xs:duration` values could not be exported: the type was mistaken for a date. | Types are matched by XSD name; remaining XSD types are parsed from their lexical form. | Resolved |
| P1 | TR-011 | UX | `frontend/src/App.tsx` | Example values of the template were pre-filled without any indication and counted as completed required fields. | Example values are marked, counted, reported on validation and can be cleared at once. | Resolved |
| P2 | TR-012 | AASX reader | `backend/app/utils/aasx_reader.py` | Two published packages declare internal parts as external relationship targets and could not be read. | Relationships are repaired on read. | Resolved |
| P2 | TR-013 | Parser | `backend/app/services/parser.py` | List items were named `generated_submodel_list_hack_<id>` with an id that changed on every request. | Stable item names derived from the list. | Resolved |
| P2 | TR-014 | Operations | `backend/app/services/fetcher.py` | Every template fetch needed several GitHub API requests (60 per hour unauthenticated) and nothing worked without GitHub. | One tree request, downloads from raw content, index saved to disk, optional local mirror (`TEMPLATE_REPO_DIR`). | Resolved |
| P2 | TR-015 | UX | `frontend/src/components/AASRenderer` | Labels were raw idShorts, the definition of a concept was hidden whenever an element had notes, semantic controls cluttered every field, IDTA numbers and versions were not shown. | Readable labels, definition plus notes, semantic controls behind a toggle, release information in list and configuration step. | Resolved |
| P2 | TR-016 | Repeatable elements | `frontend/src/components/AASRenderer` | Collections and properties a template allows several times (`[0..*]`, `[1..*]`) outside of lists are rendered once and cannot be added. | Further occurrences can be added and removed in the form (`ElementOccurrences.tsx`). They travel in the element's `occurrences` list, are validated like the element and are exported as siblings with their own idShort (`Phone`, `Phone__01__`; `backend/app/services/occurrences.py`). | Resolved |
| P2 | TR-018 | Export | `backend/app/services/hydrator.py` | Exported AASX packages reference supplementary files by a lower-cased part name while the file is stored under its original mixed-case name (seen with Carbon Footprint 1.0.3), so `aas-test-engines` reports a relationship with a non-existing target. Present before this review. | The BaSyx `AASXWriter` (2.1.0 and 2.2.0) lower-cases the targets of supplementary file relationships. `ConformantAASXWriter` (`backend/app/utils/aasx_writer.py`) writes them with the names the parts are stored under; file names and `File` values keep their case. | Resolved |
| P3 | TR-017 | Multi-submodel packages | `backend/app/services/parser.py` | A package with several submodels (MTP) is edited one submodel at a time. | — | Open |

#### Verification

- Backend tests: `pytest backend/tests` — all pass except `test_404_returns_error_response_format`, which needs live access to the GitHub API and fails identically on the unmodified code in a sandbox without it.
- Frontend tests: `npm run lint`, `npm run type-check`, `npm run test:unit` pass.
- E2E/tests: `backend/scripts/audit_template_coverage.py` against a checkout of the template repository: 74 of 74 templates fetched, parsed, validated with generated required data, exported to AASX and JSON and re-parsed. Default Playwright profile on Chromium against that checkout: 114 passed, 29 skipped, 0 failed. Three page-object selectors and one assertion were adapted (exact template card match, label text, rows of virtualized lists, date picker input).
- Conformance: exports of Digital Nameplate 3.0.3 and Technical Data 2.0.4 filled with required data pass `aas-test-engines`. Carbon Footprint 1.0.3 failed on TR-018; since its fix an unedited export passes and its supplementary file is preserved under its original name (regression test `backend/tests/test_hydrator_supplementary_files.py`). Of the 74 templates exported with required data, 13 AASX exports failed on TR-018 before the fix and none after. Contact Information 1.0.4 is not conformant as published upstream.
- Docs: `docs/features/template-requirements.md` added; configuration, API reference, README and changelog updated.

#### Follow-ups

- TR-017: let the user choose the submodel of a multi-submodel package.
- Specification PDFs generated from Word are read less completely than the AsciiDoc-generated ones; extraction quality per template is reported by the `specification-notes` endpoint (`matched` / `total`).

## Template

### Review: <YYYY-MM-DD> - <Scope/PR>

- Reviewer(s):
- Branch/PR:
- Scope:
- Summary:

#### Findings

| Severity | ID | Area | File/Path | Description | Fix | Status |
|---|---|---|---|---|---|---|
| P1 | RPT-001 | Backend | `backend/...` | <what is wrong> | <what was changed> | Open/Resolved |

#### Verification

- Backend tests:
- Frontend tests:
- E2E/tests:
- Docs:

#### Follow-ups

- <remaining risk or deferred work>
