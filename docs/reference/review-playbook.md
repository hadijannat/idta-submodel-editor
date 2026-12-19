# Review Playbook

This playbook standardizes security/correctness reviews for the IDTA Submodel Editor.

## Scope

- Core stack is always required: backend API, frontend app, export flow, and core docker compose startup.
- Optional modules are reviewed when touched or explicitly requested:
  - Magic Import profile
  - Dataspace profile
  - PLC profile

## Severity Model

- `P0`: exploitable security/data loss/system unusable.
- `P1`: core workflow broken or materially unreliable.
- `P2`: correctness edge cases/performance/maintainability blockers.
- `P3`: docs/polish/cleanup.

## Mandatory Rule

No fix ships without a test.

## Deployment Governance Prerequisite

Repository admins must enforce branch protection/rulesets on `main` (or an explicitly designated default branch) and any release branches, with required status checks and required pull requests. This playbook assumes those controls are active.

## Review workflow updates

Keep the CodeQL initialization, automatic build and analysis steps on the same full commit. Verify the commit against the upstream release and check the security advisories before updating it. Test all three analysis languages.

Claude runs on an explicit request from a trusted contributor. Keep fork requests disabled and the restrictions on untrusted pull requests enabled. Run the workflow tests without invoking Claude.

```bash
npm ci --prefix .github/scripts --ignore-scripts --no-audit --no-fund
VERIFY_CLAUDE_ACTION_INPUTS=1 python -m unittest discover -s .github/scripts -p 'test_*.py'
```

The input check downloads the pinned action metadata. It needs no model credentials.

## Baseline Verification

Run before review coding begins. Execute commands from repo root.

```bash
# Integration/E2E context only
docker compose up -d
# ...run integration/e2e checks...
docker compose down

# Backend-only changes
PYTHONPATH=backend pytest backend/tests

# Frontend changes
npm --prefix frontend run lint
npm --prefix frontend run type-check
npm --prefix frontend run test:unit

# Kubernetes manifest changes (needs kubectl and PyYAML)
python .github/scripts/check_kubernetes_addresses.py

# Docs/process changes
mkdocs build --strict
```

The Kubernetes check renders `kubernetes/base` and every overlay with
`kubectl kustomize`, as they are and with the optional components switched
on in a copy. It fails when an address names a Service under the name it
had before the overlay's `namePrefix`, when a `$(NAME)` reference would not
be filled in, or when a setting reads a ConfigMap or Secret key that the
render lacks. The CI job `kubernetes-manifests` runs it on every pull
request.

## Required Review Checks

1. Backend API consistency
- Standardized error envelopes and status mapping.
- Correlation ID propagation.
- Deterministic route registration and OpenAPI behavior.

2. Feature flag behavior
- Disabled features must not execute runtime calls.
- `/api/settings` and `/api/settings/features` must agree on effective runtime flags.

3. Template pipeline
- Fetcher cache + upstream error handling.
- Validation correctness for cardinality/type/reference constraints.

4. Tool registry
- Dependency ordering.
- Stable `/api/tools/manifest` ordering.
- Accurate enabled/initialized reporting.

5. Frontend tool integration
- Wizard steps derived from manifest metadata.
- Fallback behavior when backend manifest unavailable.

6. Security checks
- Upload validation constraints.
- Secret handling and production guardrails.
- External call timeouts/error handling.

## Test Matrix

- Scoped baseline:
  - Backend changed: `PYTHONPATH=backend pytest backend/tests`
  - Frontend changed: `npm --prefix frontend run lint`
  - Frontend changed: `npm --prefix frontend run type-check`
  - Frontend changed: `npm --prefix frontend run test:unit`
  - `kubernetes/` changed: `python .github/scripts/check_kubernetes_addresses.py`
  - Docs or `.github` process files changed: `mkdocs build --strict`
  - Runtime integration or contracts changed: run docker compose + E2E smoke
- Optional, only when affected:
  - `E2E_PROFILE=magic-import npm --prefix frontend run test:e2e`
  - `E2E_PROFILE=dataspace npm --prefix frontend run test:e2e`
  - `E2E_PROFILE=plc npm --prefix frontend run test:e2e`

### Mapper, dictionary and carbon footprint checks

Run the following command from `frontend` against the local test services.
Use the published Digital Nameplate v4.0 and Carbon Footprint v1.0.3 templates.
Use the bundled ECLASS sample with the offline provider enabled. A private
index can contain different records, so use a separate test backend with
`ECLASS_INDEX_PATH` pointing to `backend/app/services/semantic/data/eclass_sample.json`
as an absolute path if your usual server has a custom index.

```sh
npx playwright test e2e/suites/suite-03-smart-mapper e2e/suites/suite-05-semantic-lookup e2e/suites/suite-07-pcf-calculator --project=chromium --retries=0
```

All 22 cases should run. An unavailable route, an unexpected empty lookup,
or a rejected calculation must fail the run. The calculator examples use
synthetic inputs and the bundled factors. The tests make no claim about
a licensed ECLASS service or a supplier's actual emissions.

## Delivery Requirements

Each review cycle must produce:

1. `REVIEW_REPORT.md` with prioritized findings.
2. Small, theme-focused PRs.
3. Tests for each fix/enhancement.
4. Updated docs for behavior or contract changes.

## Supplier Studio compatibility baseline

A supplier may have a saved draft in an older browser tab when a service is
updated. Verify the following boundaries before changing the guide registry,
editing a draft or preparing a delivery.

| Boundary | Required behaviour | Regression coverage |
| --- | --- | --- |
| Guide negotiation | An unversioned client receives the original three quick starts. v2 has five. v3, v4, v5 and v6 add 12, 30, 53 and 72 on-demand guides respectively to the five. Preserve the plan hashes for each released client. | `backend/tests/test_studio.py`, `backend/tests/test_studio_published.py` |
| Saved work | An incompatible response blocks editing. Retrying against a compatible service reopens the same product and retains its saved values. | `catalogue.spec.ts` |
| Editing | Undo and redo retain the intended row, pending file and media type. A late save, deletion or import must respect the active draft and revision. | `published-inline.spec.ts`, `studio.spec.ts` |
| Delivery | Check the exact downloaded bytes, reopen the package and report reader or buyer requirements separately. | `backend/tests/test_studio.py`, `studio.spec.ts` |

Run browser scenarios from `frontend` with both services running. The files
above live in `e2e/suites/suite-11-supplier-studio/`. For a service upgrade,
exercise the retry scenario in Chromium, Firefox and WebKit.

```sh
npx playwright test e2e/suites/suite-11-supplier-studio/catalogue.spec.ts --grep 'preserves a saved product' --retries=0
```

Record a new contract alongside existing versions when introducing new guides.
Derive each expected hash from the released client's sorted plan map. Keep
that expectation independent of the current service index.

### Local product checks

Keep product filtering, issue destinations and undo usable while the browser
is offline. The product list, editor and import preview share the identifier
index and field checks in `frontend/src/studio/productChecks.ts`. Check the
full list for duplicate identifiers before filtering. The draft history and
backup use the same compact UTF-8 limit in `modelSize.ts`.

The following test runs in Node and fails if those calculations load the
network or storage adapter. It follows a duplicate asset ID from a filtered
list to a correction and back through undo.

```sh
npm --prefix frontend run test:unit -- src/studio/productIndex.test.ts
```

After loading the examples, the browser test disconnects from the network,
filters the product list, edits a postcode and uses undo and redo. It checks
that these actions make no API calls. Then it reconnects, reloads the draft
and requests a package review. Starting Studio and checking a delivery
still require the service.

Run the scenario from `frontend/` with the local services running.

```sh
npx playwright test e2e/suites/suite-11-supplier-studio/product-workspace.spec.ts --project=chromium --grep 'edits a loaded product offline' --retries=0
```
