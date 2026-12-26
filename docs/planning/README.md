# Planning Documents

[Track implementation and qualification evidence](09-qualification-evidence.md) for the receivers, dataspace and dictionaries.

These eleven documents define what the editor is meant to be, what "done" means for
its core, which design decisions the refactoring depends on, how correctness is
proven, in which order the work ships, and how the interface is built.

| # | Document | Settles |
|---|---|---|
| 1 | [Product scope and feature status](01-product-scope.md) | Who the tool is for, its one core job, non-goals, and the status of every feature |
| 2 | [Core requirements](02-core-requirements.md) | Measurable requirements with acceptance tests, and the test strategy |
| 3 | [Architecture decisions](03-architecture-decisions.md) | The design choices that shape the refactoring |
| 4 | [Conformance specification](04-conformance-specification.md) | What is checked per template and how CI publishes the result |
| 5 | [Roadmap and release plan](05-roadmap.md) | Milestones, release cadence and exit criteria |
| 6 | [Frontend design specification](06-frontend-design-specification.md) | Screens, field behaviour, competitor capability decisions, accessibility and the compliance matrix |
| 7 | [Implementation plan](07-implementation-plan.md) | Six phases with ordered steps, acceptance criteria and one acceptance gate each, ending in the definition of the finished tool |
| 8 | [Dataspace qualification](08-dataspace-qualification.md) | Integration boundaries, partner evidence, DS0–DS6, staffing and a bounded TRL 8 decision |
| 9 | [Qualification evidence](09-qualification-evidence.md) | Verified changes and limitations by milestone |
| 10 | [Dictionary qualification](10-dictionary-qualification.md) | ECLASS and IEC CDD integration, separate budgets and joint qualification gates |
| 11 | [Phase A web handoff](11-phase-a.md) | Proposed support matrix, responsibilities, acceptance and stop conditions |
| 12 | [First use and accessibility](12-user-trial.md) | Human observation and independent output checks |
| 13 | [Site evidence review](13-site-review.md) | Reconcile the register, supplier, buyer and operator for each site |
| 14 | [Individual file receipts](14-file-receipts.md) | Verify operator and buyer signatures, prevent double counting and trace an accepted order to the signed operating records |

## Status

On **20 December 2026**, the product owner decided to keep dataspace
integration, Policy Builder and the isolated sandbox, and to include ECLASS and IEC CDD in both editors. The design and release
gates remain proposals. No exchange qualification follows from this decision.
Document 8 supplements the core phases in documents 5 and 7. Earlier audit
figures describe their stated snapshots. Check the release record for current
results.

## Baseline

Figures quoted as "baseline" come from an audit of commit `15a9bc4` on 2026-11-10
against the IDTA template repository in its state of 2026-10-29 (66 published and
8 deprecated template entries). The audit read all 74 entries and filled each
with generated required-only data. 70 of them could be exported; 4 could not.
The 70 exports were checked with `aas-test-engines` 1.0.3.

A subsequent fix, #391, corrects the relationship targets of supplementary
files in exported AASX packages, the cause of 13 of the 17 AASX failures in the
baseline. The AASX figures have not been re-measured after #391; the first run of
the conformance job described in document 4 replaces them.

## Maintenance

- A requirement changes only together with its acceptance test.
- A feature changes status only in document 1, and the README and the tool
  manifest follow it.
- A decision record is never edited after acceptance. A new record supersedes it.
