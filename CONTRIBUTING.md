# Contributing to IDTA Submodel Editor

Thank you for contributing.

## Development Setup

### Option 1: Dev Container (recommended)

1. Open the repository in VS Code.
2. Select `Reopen in Container`.
3. Start services:
   - Backend: `cd backend && uvicorn app.main:app --reload --port 8000`
   - Frontend: `cd frontend && npm run dev`

### Option 2: Local environment

1. Backend:
   - `cd backend`
   - `python -m venv .venv`
   - `source .venv/bin/activate`
   - `pip install -r requirements.txt`
   - `uvicorn app.main:app --reload --port 8000`
2. Frontend:
   - `cd frontend`
   - `npm ci`
   - `npm run dev`

### Option 3: Full stack via Compose

- `docker compose up`

## Test Matrix

Run the relevant checks for the area you changed:

- Backend tests:
  - `PYTHONPATH=backend pytest backend/tests`
- Frontend checks:
  - `npm --prefix frontend run lint`
  - `npm --prefix frontend run type-check`
  - `npm --prefix frontend run test:unit`
- Frontend build:
  - `npm --prefix frontend run build`
- Docs:
  - `mkdocs build --strict`
- Optional E2E smoke:
  - `npm --prefix frontend run test:e2e:smoke`

## Pull Request Expectations

- Keep PRs small and theme-focused.
- Include:
  - Summary of behavior changes.
  - Test evidence (commands and results).
  - Screenshots for UI changes.
  - Config/env changes if any.
- Follow the Review Playbook:
  - `docs/reference/review-playbook.md`
- If you touched high-risk correctness/security flows, update:
  - `REVIEW_REPORT.md`

### Request a Claude review

Claude runs on demand. A repository owner, member, or collaborator can leave a
PR comment such as `@claude review this change for data loss on retry`. A mention
in a new issue, issue comment, inline PR comment, or submitted review also works.
Opening a PR, pushing commits, assigning an issue, and ordinary comments do
not request a review. Each request gets one attempt. Check the logs before
retrying. Claude is advisory and separate from the required checks.

To test the workflow conditions locally, install the pinned expression evaluator
with `npm ci --prefix .github/scripts --ignore-scripts`. Then run
`python -m unittest discover -s .github/scripts -p 'test_*.py'`.

For Kubernetes changes, run `python .github/scripts/check_kubernetes_addresses.py`
and `python .github/scripts/verify_kubernetes_component.py` with PyYAML and
`kubectl` installed. Both use local Kustomize renders and need no cluster access.

## Branch and Commit Guidelines

- Use clear, imperative commit messages.
- Do not mix unrelated changes in one PR.
- Rebase or merge `main` regularly to reduce conflicts.

## Attribution

Contributors are recognized via:
- Git history
- `AUTHORS.md`
- Release notes (for major changes)

## Code of Conduct

Be respectful and constructive in all interactions.

## License

By contributing to the project’s own code, you agree to license your contribution under the Mozilla Public License 2.0 ([MPL-2.0](LICENSE.txt)). Confirm you have the right to contribute it. Keep existing copyright and attribution notices. For new source files, use a short `SPDX-License-Identifier: MPL-2.0` comment where the format permits.

When adding a third-party file, record its source, licence and any changes. Preserve its own terms. See the [distribution guide](docs/reference/licensing.md) for the earlier MIT grant, bundled data and dependency notices.
