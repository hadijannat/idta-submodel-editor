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

## Keep Studio and the classic editor apart

Supplier Studio and the classic editor are served by one application and
share the address of the service. They share no other code. Tests read the
imports of both code bases and fail with the module and the import that
breaks a rule.

| Rule | In the browser | In the service |
| --- | --- | --- |
| Studio imports nothing of the classic editor | Only `frontend/src/services/apiBase.ts`, which holds the service address and imports nothing | No module of `app` outside `app/services/studio/`, directly or through another module |
| The classic editor enters Studio in one place | `main.tsx` loads `studio/Studio.tsx` on demand | `app/routers/studio.py` |
| A new library is a recorded decision | `react` only | The libraries of each module are listed in `LIBRARIES` in `backend/tests/test_studio_dependencies.py` |
| The network and storage have one owner each | `http.ts` alone calls `fetch`, and no other module uses one of the listed interfaces of the browser that send a request or start a worker. `storage.ts` alone opens IndexedDB. A module that checks, indexes or converts data must not reach either through its imports. The modules that may are listed in `frontend/tests/studio-dependencies.test.ts` | No network client, database, temporary file, other program or `os`. Files are read from `resources/`, and a scan reports the calls that write, change or unpack one by name, as listed below |
| Importing a module does nothing | No request, storage access, page access, listener or timer while a module loads | No connection, no file opened for writing and no program started while a module loads |
| The second read stays independent | | `reader.py` loads only `model_data.py`, `package.py`, `safety.py` and `calendar_file.py`. Only `product_checks.py` imports it |
| No modules import each other in a circle | All of `frontend/src` | Studio, and across `app` for imports that run when a module loads |

Python loads the packages above a module before the module itself. Keep
`app/services/__init__.py` free of imports that run on load: an import
there is loaded by every Studio module. It offers `TemplateFetcherService`,
`ParserService` and `HydratorService` and loads each when it is first used.

The macOS service is built from the Studio package, its routes and three
further modules, with empty packages around them
(`desktop/macos/build-service.sh`). A test fails when the routes come to
load a module that the build does not copy.

When a rule fails, move the shared code into a module of its own or record
the new dependency in the list at the top of the test, and give the reason
in the pull request. The scan for written files goes by the name of a
method, whatever the object: a method of your own called `extract`,
`rename`, `move` or `touch` is reported like the one of a path or an
archive. Give it another name. `remove` on a list or a set is not reported.

```sh
PYTHONPATH=backend python -m pytest -q backend/tests/test_studio_dependencies.py
npm --prefix frontend run test:unit -- tests/studio-dependencies.test.ts tests/studio-import-effects.test.ts
```

Both run with the ordinary backend and frontend test suites.

The rules read import statements. In the browser they also read
`import.meta.glob`, where a pattern counts as an import of every file it
matches, and a file named by `new URL('…', import.meta.url)`. In the
service they also read `import_module`, `__import__` and
`runpy.run_module` when the name is written out. They do not see a module
whose name is computed while the code runs, code passed to `exec` or
`eval`, a browser global reached under another name, a request sent by
giving an element an address, or what a library imports for itself. A
library is recorded by its name, so a part of a recorded library that
reaches the network passes the import rules. So does a listed module that
is reached through another module and not imported, as in `import urllib`
followed by `urllib.request`, or `pathlib.os`.

The scan for written files reads names as well, from lists in the test. It
reports `open`, the methods of a path that change, move, link or copy a
file (`replace` when it is given one argument by position, as a path
takes it and text does not), an archive unpacked to disk, an archive opened for writing on
anything but the function's own `BytesIO` or `StringIO`, a log file
handler, a library's `save` and four writers of Studio's libraries that
take a file name. A test compares the methods with those of a path in the
Python that runs it, so one added by a later version fails until it is
sorted. A writer kept under another name passes the scan, and so do a
library that writes through a name that is not on the lists and an `open`
method given one argument that is not a text, which may be a mode to write
or a path to read.
No Studio module imports `os`, `shutil` or `tempfile`, which closes the
ordinary routes.

Two further tests load every Studio module, in Node with the browser
interfaces replaced by recorders and in a fresh Python interpreter with an
audit hook. They see what the statements hide, but only while the modules
load. The checks catch a dependency that arrives through an import. They
do not confine code that sets out to avoid them.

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
