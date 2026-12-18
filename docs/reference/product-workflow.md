# Product workflow in the code

Follow [pump P-402 from buyer request to receipt](../features/supplier-studio.md#try-a-bilingual-buyer-request).
Use the table to find the code behind each step. Browser paths start in
`frontend/src/studio/`. Service paths start in `backend/app/services/studio/`.

## Supplier Studio

| When a user needs to… | Start here | Preserve this behaviour |
| --- | --- | --- |
| Design a buyer request | `BuyerDesigner.tsx`, `designer.ts`, `requirement_fields.py`, `requirements.py` | Verify each loaded field catalogue against the compiled client digest. Compare the checked terms with the draft before downloading it. |
| Find the requested patch or variant | `releaseSearch.ts`, `quickStarts.ts`, `CreateDialog.tsx` | Search results help the user choose. Opening a release still checks its exact identity and source digest. |
| Load the matching form | `releases.py`, `published.py`, `model_sources.py` | Resolve the requested catalogue version. Keep older client snapshots available. A missing source must stop the load before another release can be used. |
| Find products that need attention | `productIndex.ts`, `productChecks.ts` | Check identifiers across the entire workspace, including drafts hidden by a filter. A ready draft still needs a package review. |
| Correct a field and undo the change | `issueTarget.ts`, `Editor.tsx`, `draftHistory.ts`, `modelSize.ts` | Preserve the occurrence and language of the field. Undo the value and its supporting evidence together. |
| Save or reopen a draft | `useWorkspace.ts`, `storage.ts` | Check the stored revision before replacing a draft. Keep unsaved work available for recovery if the write fails. |
| Review the product | `delivery.py`, `product_checks.py`, `model_codecs.py`, `model_checks.py`, `buyer.py`, `attachments.py` | Match each submodel occurrence once per review. Check buyer rules and file references against the intended occurrence. Read, write and verify a model only as AAS 3.0 or 3.1, in JSON or XML. Refuse any other version or encoding. |
| Check the bytes for delivery | `reader.py`, `handoff.py` | Reopen the export. Report differences in the model or attachments. A buyer can require a successful independent read. Keep `reader.py` free of the aas-core SDKs that wrote the export, so the second read stays independent. |
| Inspect an incoming ZIP | `OpenDialog.tsx`, `Inspect.tsx`, `handoff.py` | Compare the product with the receipt. Applying the enclosed request requires an explicit choice. Keep the sender’s private notes out of the ZIP. |
| Inspect a delivery against the original order | `IncomingInspection.tsx`, `receipt.ts`, `inspection.py`, `product_checks.py` | [Inspect the received bytes](../features/supplier-studio.md#inspect-a-delivery-against-your-order) independently of the sender’s decision. Verify both input hashes and clear stale results on replacement. |

Once a draft is open, a supplier can search products, edit fields and use
undo or redo while offline. [Test a loaded draft](review-playbook.md#local-product-checks)
before changing those paths. The service is needed to start Studio and
to build and verify a package. A matching digest confirms the bytes match the
receipt. It leaves the sender’s identity and the buyer’s acceptance to be
verified separately. See [review and delivery endpoints](api-endpoints.md#review-and-deliver).

## Classic editor

When the [release shown on the form](../features/template-ops.md#choose-the-release-for-a-delivery)
is unexpected, start in `frontend/src/hooks/useTemplateSelection.ts`. It
coordinates version requests and discards late results. The control in
`frontend/src/components/TemplateSelector/VersionPicker.tsx` displays the
selection and lets the user retry a failed lookup.

For an export with several submodels, follow `parser.py` and `hydrator.py`
in `backend/app/services/`. Both use `submodel_identity.py` to select the
primary submodel. AASX and JSON share all loaded models and concept
descriptions. The PDF uses the edited model and its associated shell.
Check for an occupied identifier and validate shell links before renaming
a submodel. A rejected change should leave the original
store and links intact.

## Verify a change

From the repository root with the backend environment active and frontend
dependencies installed, exercise the release, identity and draft rules.

```sh
PYTHONPATH=backend python -m pytest -q backend/tests/test_studio_release*.py backend/tests/test_hydrator_metadata.py
npm --prefix frontend run test:unit -- src/studio/productIndex.test.ts src/studio/draftHistory.test.ts src/studio/useWorkspace.test.ts tests/issueTarget.test.ts
```

Check the published release table and its browser search module against their sources.

```sh
PYTHONPATH=backend python -m scripts.build_studio_reference --check
node frontend/scripts/build-release-search.mjs --check
```

With the [local services running](https://github.com/hadijannat/idta-submodel-editor/blob/main/README.md#run-locally)
and Playwright Chromium installed, follow a request through a separate recipient session.

```sh
cd frontend
npx playwright test e2e/suites/suite-11-supplier-studio/studio.spec.ts --project=chromium --grep 'documented pump' --retries=0
```

The test loads the documented request, checks that the missing German name
blocks delivery, corrects the highlighted field and compares the SHA-256
of the exported product with the receipt and the recipient’s review.

For a new release, [reproduce the catalogue](../features/supplier-studio.md#reproduce-the-catalogue)
and follow the [compatibility checks](review-playbook.md#supplier-studio-compatibility-baseline).
