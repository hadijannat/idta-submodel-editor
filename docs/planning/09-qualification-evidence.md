# Receiver and dataspace qualification

The results below cover the stated fixtures and builds. They do not award an ecosystem certificate.

| Work | State | Evidence | Outstanding |
|---|---|---|---|
| RX1 · BaSyx list order | Verified | Commit `fd0ce7c` · 15 omitted flags written correctly in JSON and XML | Other receiver versions require separate checks |
| RX2 · Verified attachment recovery | Verified | Commit `97b9245` · Loopline JSON both buyer orders 199/199 restored, raw 196/199, 43 focused tests, unprofiled negative controls refused | At this stage XML matched 193/199 and produced no output. See RX3 |
| RX3 · XML named children | Verified on Loopline | 7 aligned groups · XML 193 raw / 199 restored · JSON 196 raw / 199 restored · 4 attachments verified · buyer CLI 3 matched · 3 negatives refused | [Read-back procedure](../reference/benchmarks-interoperability.md#xml-read-back-recovery) · 2026-12-20 |
| RX3a Entity.statements named positions after XML | Pending | BaSyx changed XML statement positions in 02011, 02021 and 02037-1 | Retain named positions through the XML round trip and add a regression test |
| RX3b path budget for large packages | Pending | Packages 02017 1.1.2, 02017 1.2.2 and 02050 1.0.1 reach 4,452,856 estimated path characters at most, exceeding the 4,194,304 guard | Adjust the budget or package handling and verify all three packages complete |
| RX3c v3.1.2 AASd-002 idShort internal hyphens | Pending | Package 02062 carries internal hyphens in idShort. Unsafe paths are refused | Accept internal hyphens under v3.1.2 and keep unsafe path refusal enforced |
| RX3d P-402 expanded to 5 quick starts | Pending | Expansion receives 20 inserted ConceptQualifier defaults. Only 135/136 records restored in JSON and XML | Verify the default before restoring the original representation in both formats |
| RX4 · AASX Server JSON import | Pending | None | Not started |
| RX5 · XML values and semantics | Pending | None | Not started |
| DS0 · Operators, rights and trust boundaries | Pending | None | Not started |
| DS1 · Two-connector representative lab | Pending | None | Starts after DS0 |
| DS2 · Studio approval and policy flow | Pending | None | Starts after DS1 |
| DS3 · Independent partner interoperability | Pending | None | Starts after DS2 |
| DS4 · Platform and security integration | Pending | None | Starts after DS1 |
| DS5 · Real-order site demonstration | Pending | None | Starts after DS3 and DS4 |
| DS6 · Signed release qualification | Pending | None | Starts after DS5 |

The initial extended BaSyx run recovered 133 of 144 guide packages after the test harness learned to handle absent concept descriptions. The 11 remaining cases are tracked under RX3a through RX3c. The single-guide P-402 pump recovered all 37 records in both encodings. RX3d tracks the separate five-guide pump.

## Boundaries

- This tracker makes no TRL 7 or TRL 8 claim.
- This tracker records no external publication.
- The Evidence column holds only recorded results.

## Source

[Dataspace qualification plan](08-dataspace-qualification.md)
