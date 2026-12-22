# Receiver, dataspace and dictionary qualification

The results below cover the stated fixtures and builds. They do not award an ecosystem certificate.

| Work | State | Evidence | Outstanding |
|---|---|---|---|
| RX1 · BaSyx list order | Verified | Commit `fd0ce7c` · 15 omitted flags written correctly in JSON and XML | Other receiver versions require separate checks |
| RX2 · Verified attachment recovery | Verified | Commit `97b9245` · Loopline JSON both buyer orders 199/199 restored, raw 196/199, 43 focused tests, unprofiled negative controls refused | At this stage XML matched 193/199 and produced no output. See RX3 |
| RX3 · XML named children | Verified on Loopline | Commit `530eec7` · 7 aligned groups · XML 193 raw / 199 restored · JSON 196 raw / 199 restored · 4 attachments verified · buyer CLI 3 matched · 3 negatives refused | [Read-back procedure](../reference/benchmarks-interoperability.md#xml-read-back-recovery) · 2026-12-20 |
| RX3a · XML entity statements | Verified | Commit `ef2b59e` · 6/6 packages, 337 focused tests on 3.11, 373 on 3.14 | Unnamed statements and duplicate idShort values remain unsupported |
| RX3b · Large guide budgets | Verified | Commit `c52b441` · 14 tests, 6 live passes | The single-record limit still applies |
| RX3c · Valid internal hyphens | Verified | Commit `545cf7c` · JSON and XML pass 02062@1.0 | BaSyx Java only. Trailing hyphens still rejected |
| RX3d · P-402 qualifier defaults | Verified | Commit `485e23b` · 136/136 expanded and 37/37 standard in JSON and XML | `restoredQualifierDefaults` reported with raw preserved |
| RX4 · AASX Server JSON import | Verified locally on Linux x64 under emulation | GET by correct ID 37/37, 136/136 and 199/199 for standard, five-guide P402 and Loopline. Tested attachments 2/2 standard and 4/4 Loopline. Raw exact 35/37, 35/136 and 14/199. | Extended attachments still return invalid media. Unchanged no-db GET always returns 500. RX5 to address model fidelity. |
| RX4a · AASX Server JSON save | Verified locally on Linux x64 under emulation | All 75 JSON models survived save and reopen with full structural equality, including 72 guide cases, both P-402 variants and Loopline. Both SVGs matched. Fresh JSON and XML media types verified | Re-export malformed legacy saves from the original reviewed input |
| RX5.0 · SQLite runtime | Verified locally | Active x64 library 3.55.0 on three launches, both native hashes pinned. All 372 returned records unchanged and 75 save tests passed | No native arm64 runtime qualification |
| RX5 · XML values and semantics | Verified locally | Fresh SQLite 3.55.0 startup of an AASX Server derivative, 295 imports of 200 distinct binaries, 17,967 records matched, exact rebuilt bytes | Fresh SQLite only. Production and external partners remain unverified. |
| RX5a · Preserve administration | Verified locally | 744/744 administration values across the two pumps and Loopline, JSON and XML. Dedicated 37-record control includes empty objects and creator-only metadata. Fully exact per format 36/37, 131/136 and 191/199 | Fresh imports only. Remaining differences within submodels |
| RX5b · List fields in SQLite | Verified | Admin regression passes. Omitted, true and false `orderRelevant` and absent `valueTypeListElement` now round-trip across 76 lists in 6 packages in JSON and XML. Four fields yield 304 of 304 exact comparisons. Before the patch one control invented True and the others invented `xs:anyURI` | Other submodel differences remain |
| RX5c · Range bounds | Verified locally | Original 02060@1.0.2 returned 400 for the submodel in both encodings. Both repaired imports returned 42/42 IDs. All 492 ranges in 34 packages matched. Eleven direct cases including open, empty and high-precision bounds passed on 3.11 and 3.14. | Whole-model output still differs from the source. |
| RX5d · Property values | Verified locally | 16 new cases pass on Python 3.11 and 3.14 and 388 properties match exactly across six JSON/XML imports | Fresh database only. Other submodel differences remain. |
| RX5e · Translations | Verified locally | 68 of 68 MultiLanguageProperty values and valueIds exact, 5 extra cases passed on Python 3.11 and 3.14 | Full model comparison remains open. |
| RX5f · File and Blob values | Verified locally | 22/22 File nodes in 6 packages exact, 12 direct combinations including binary bytes 0–255 and embedded nulls on Python 3.11 and 3.14, six malformed rows rejected by .NET harness | Separate attachment transfer and full model checks follow. |
| RX5g · Element semantic references | Verified locally | 660 elements in five classes matched and 5 extra reference cases passed on Python 3.11 and 3.14 | Top-level submodel and child ordering still under review. |
| RX5g2 · Submodel semantic references | Verified locally | 4 dedicated cases covered and 220/220 header fields exact across 28 submodels | Fresh SQLite only. Child ordering remains open. |
| RX5h · Child order | Verified locally | Regression failed before fix, passed three fresh launches on Python 3.11 and 3.14. 660 children matched their original positions. Raw record equality 37/37 standard P402, 135/136 expanded P402, 198/199 Loopline per encoding. | Fresh SQLite only. Omitted arrays still need a fix. |
| RX5i · Optional child arrays | Verified locally | 744 of 744 JSON and XML records unchanged, 18 attachment checks, six packages rebuilt byte-for-byte, focused check passed on 3.11 and 3.14 | Separate entity identifiers and omitted submodel kind still under review. |
| RX5j · Entity identifiers | Verified locally | 24 fresh receiver imports pass, 744/744 records match across six pump and battery imports | Check omitted submodel kind and repeat full run. |
| RX5k · Submodel kind | Verified locally | 220/220 header fields exact across 28 submodels, one NULL and both enum values exact in SQLite snapshot, HTTP regression on 3.11 and 3.14 | Repeat both full guide runs and buyer checks. |
| DS0 · Local operator and trust boundary | Passed for this isolated lab | `interop/dataspace/qualify.py` · 3 real Eclipse EDC 0.18.2 runtimes · DSP 2025-1 · authenticated empty catalogues from two identities · missing and foreign management keys refused · no published ports | No DCP, industrial operator, partner tenancy or certification. See DS1b for offer visibility |
| DS1 · Two-connector representative lab | In progress | DS1a through DS1f.3 passed, with signed inspection and durable workers | Replacing one revision by another is pending |
| DS1a · Storage and discovery | Verified locally | Postgres, DTR, BaSyx and Mongo by digest · Identical evidence on runs 3 and 4, raw 36 vs restored 37 of 37, 2 bare UUID matches, 3 volumes removed | Test BPN header only. No partner identity or production recovery |
| DS1b · Restricted offer | Verified in lab on EDC 0.18.2 | `qualify_offers.py` produced identical evidence on runs 2 and 3. Buyer 1, denied 0, one HttpData-PULL distribution, lost-ACK reconciliation, withdrawal and empty-policy control. 151 pytest checks passed on each of Python 3.11 and 3.14 and 18 Java checks passed | Contract agreement, byte transfer and a standard supplier public endpoint |
| DS1c · Agreement | Passed in lab | Lost ACK and direct live runs passed with one POST to initiate the approved negotiation, one agreement per side, known offer denied, changed offer refused, retired offer terminated, policy digest identical across runs, 294 checks on Python 3.11 and 3.14 | Buyer inspection and transfer, external certification, production use |
| DS1d · Buyer transfer and withdrawal | Passed locally on four synthetic fixtures | One agreement and one transfer process per side, 401/403 denial matrix, exact bytes on fresh proof, replay refused, tombstone, offer and registry withdrawal, idempotent termination with EDR absent, 4/4 matching original orders on macOS ARM64 and offline Linux amd64 with idta-smt 1.0.0 | Signed receipt pending. No standalone token revocation, recall of delivered copies or partner evidence |
| DS1e · Signed inspection | Buyer probe signs an Ed25519 receipt bound to pins, agreement, transfer and policy in a disconnected pinned container with an offline `idta-smt==1.0.0` kit | 4 P-402 EDC lab runs (one/five XML and JSON) passed with 29 true flags each. The offline re-check passed 46 assertions over 4 distinct signer keys. 564 tests passed on 3.11 and 3.14 | Same-host ephemeral pins and controls with no independent external trust |
| DS1f.1 · Durable local records | SQLite store with lock file, append-only revisions and events, content-addressed blobs | 91 tests incl 2 SIGKILL deaths before and after commit, 15 full repeats each on 3.11 and 3.14 with 4 processes and 4 threads | Domain outbox handling, worker process with real remote crash, PostgreSQL and full restore are separate gates |
| DS1f.2 · Durable operation history | Leased and fenced operations, scheduled outbox, event replay on every read, recorded connector lifetimes, withdrawal from any registered state and across connector lifetimes, v1 to v2 transactional upgrade | 194 exchange tests within 5,902 passing backend tests (23 skipped) on Python 3.11 and 3.14 | Isolated lab with trusted adapters and approved pins. No real connector uses the store yet. The epoch is supplied by the caller. SQLite only |
| DS1f.3 · Durable worker on real connectors | Verified in lab on EDC 0.18.2 | `qualify_durable.py`, three isolated labs in 260 s. SIGKILL or a lost reply at 12 points of one exchange, each remote change still sent once. Three workers raced for every step. Both connectors lost their state twice and the approved revision was exchanged again. A supplier silent for 75 s left spare items, all ended. A withdrawal completed after only the supplier had restarted. No access token was found in any stored file. 6,154 backend tests passed (23 skipped) on Python 3.11 and 3.14 | One lease expired in real time. All other waiting, including the two minutes before a withdrawal is confirmed, used a simulated clock. Synthetic orders, SQLite, one host. One offered revision at a time |
| DS2 · Studio approval and policy flow | Pending | None | Starts after DS1 |
| DS3 · Independent partner interoperability | Pending | None | Starts after DS2 |
| DS4 · Platform and security integration | Pending | None | Starts after DS1 |
| DS5 · Real-order site demonstration | Pending | None | Starts after DS3 and DS4 |
| DS6 · Signed release qualification | Pending | None | Starts after DS5 |

The initial extended BaSyx run recovered 133 of 144 guide packages after the test harness learned to handle absent concept descriptions. The 11 remaining cases are tracked under RX3a through RX3c. The single-guide P-402 pump recovered all 37 records in both encodings. RX3d tracks the separate five-guide pump.

The local BaSyx recovery check passed on 20 December 2026. We inspected all 151 synthetic order and package combinations offline on macOS and Linux against their original buyer terms, and every rebuilt file matched the reviewed bytes. [The results](../reference/studio-basyx-recovery-2026-12-20.csv) keep raw and restored counts separate. The pass covers local recovery only and is not evidence of general interoperability. The separate shared-logo check recovered four references and three files in each encoding.

Each import started the modified AASX Server with a fresh SQLite 3.55.0 database. The run made 295 imports covering 200 distinct binaries in isolated receivers. All 17,967 records matched before recovery, 22 file checks passed, and the original and rebuilt packages were byte-identical. The standalone buyer checked all 295 results on macOS and on Linux with networking disabled.

Coverage spans 72 guide releases in JSON and XML through both the default and BaSyx explicit-order writers, plus four P-402 packages and three Loopline orders. Eight releases lack some required definitions. The original checks refused those exports. For 16 cases per writer, a separate synthetic buyer required only the reader check. These local results leave AASX Package Explorer, PostgreSQL, external partners and production deployments unverified.

A separate invocation of the opt-in lab tests passed all 16 receiver checks and all 291 corpus cases without skips.

[Download all AASX Server results](../reference/studio-aasx-server-2026-12-20.csv)

## Dictionary integration

| Work | State | Evidence | Outstanding |
|---|---|---|---|
| SEM1 · FTS5 import and exact lookup | Verified locally | `02244ed` · 32 semantic tests pass on Python 3.11 and 3.14 · `backend/tests/semantic/test_dictionary_index.py` | See SEM2 for direct files and isolation |
| SEM2 · Local ECLASS and IEC CDD sources | Verified locally | 60 semantic tests on each of Python 3.11 and 3.14 · 6 API tests with demo disabled and 6 with it enabled · [operator setup](../semantic/indexing.md) | No authoritative releases or live dictionary access in this test |
| SEM3 · Project concepts | Verified locally | 109 semantic tests on each Python version, 3.11 and 3.14. P-402 JSON and XML have the same digest over 130 definitions. The two selected IDs retain distinct field and key types. [API](../semantic/indexing.md#project-dictionary-lookup) | Project data only. Authoritative release checks remain pending |
| SEM4a · Operator release store | Verified locally | 157 semantic checks on each of Python 3.11 and 3.14. A fictional CSV ran through two activations and rollback. [Operator instructions](../semantic/indexing.md#sem4a-operator-cli) | Synthetic data only. Authoritative releases and online access remain unverified |
| SEM4b · Private release lookup | Done locally | `private_semantic.py` and `private_service.py` gate private reads by OIDC claims and org scope. They serve immutable read-only SQLite. 192 semantic tests pass on Python 3.11 and 3.14 within 500 targeted tests each. Tests use locally signed RS256 tokens with a pinned JWKS | No authoritative ECLASS or IEC CDD release has been loaded. No run against an external IDP has taken place. |
| SEM5a · ECLASS adapter | Verified locally | Offline `.eclass.json` envelope import for five endpoints with digest binding, `eclass_get` provenance and loss counters, 205 semantic checks within 513 targeted checks pass on Python 3.11 and 3.14 using synthetic fixtures | Validation against licensed real responses, broader schema coverage, `propertyValueConstraints` support |
| SEM5b1 · IEC identifiers | Implemented in offline tests only | 233 semantic tests within 541 targeted, on Python 3.11 and 3.14. Separate test data for both spellings with the same code | Live licensed validation |
| SEM5b2 · IEC CDD TSTM | Done for synthetic fixture | 51 new tests, 284 semantic, 592 selected on Python 3.11 and 3.14, full local pytest 5,527 passed and 23 skipped | No authorized real CDD export validated yet |
| SEM6a · Online source config and budget | Strict private config, sqlite budget and cache, flock concurrency, no HTTP | 48 new tests, 332 semantic in 640 selected on 3.11 and 3.14 | HTTPS and authenticated API checks follow separately |
| SEM6b · Single-property HTTPS adapters | ECLASS and IEC CDD mTLS GET with pinned release, strict media and framing, deadline, budget and cache | 61 new tests incl real local mTLS end to end for both providers, 393 semantic tests in 701 selected on Python 3.11 and 3.14 | Reviewed 2026-12-20 with no live authoritative use and no route yet |
| SEM6c · Authenticated online lookup | Gated online routes with read and online permissions | 62 new tests on 3.11 and 3.14 including local mTLS, isolated organisations and cache purge with preserved quota | Authoritative releases and live rights still unverified |
| SEM6d · Per-organisation online stop control | Disable, purge-cache, enable, status and audit CLI with UID audit trail | 465 semantic tests in 773 selected pass on Python 3.11 and 3.14 incl failure controls | Local host control only. No distributed stop guarantee |
| SEM7a · Product data against its concepts | Advisory validator for data type, unit, allowed values, languages, ranges, lists and conflicting definitions. Exact identifiers only. Undecidable cases are reported as unknown | `ddb1e38` · 702 semantic tests within 6,139 passing backend tests (23 skipped) on Python 3.11 and 3.14 · 76 bundled IDTA files pinned as a regression | Synthetic and IDTA data only. Qualifiers, extensions and `specificAssetIds` are not read. No licensed release, deprecation data, reviewed mapping, route or UI yet |

## Boundaries

- This tracker makes no TRL 7 or TRL 8 claim.
- This tracker records no external publication.
- The Evidence column holds only recorded results.

## Source

[Dataspace qualification plan](08-dataspace-qualification.md)

[ECLASS and IEC CDD qualification plan](10-dictionary-qualification.md)
